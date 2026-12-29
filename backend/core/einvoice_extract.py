"""Bounded, namespace-aware extraction. This does NOT certify EN16931 compliance.

Used in the isolated document worker. Keep this module independent of the app's
configuration, database and network clients. Originals remain the source of truth.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import base64
import io
import math
import re

from lxml import etree

from core.document_jobs import DocumentError, MAX_INPUT
from core.invoice_discounts import with_discounts

NS = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}
ROOTS = {
    "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice": "UBL Invoice",
    "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote": "UBL CreditNote",
    "{" + NS["rsm"] + "}CrossIndustryInvoice": "UN/CEFACT CII",
}
MAX_XML = 5 * 1024 * 1024
MAX_LINES = 1000
MAX_PAGES = 50
EN16931 = 'urn:cen.eu:en16931:2017'
XRECHNUNG_3 = EN16931 + '#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0'


def xml_root(data):
    if not data or len(data) > MAX_XML:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(
            resolve_entities=False, load_dtd=False, no_network=True,
            recover=False, huge_tree=False, remove_blank_text=True))
    except etree.XMLSyntaxError:
        raise DocumentError("DOCUMENT_INVALID") from None
    if root.getroottree().docinfo.doctype or any(isinstance(x, etree._Entity) for x in root.iter()):
        raise DocumentError("DOCUMENT_INVALID")
    if sum(1 for _ in root.iter()) > 50000:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    return root


def cii_digest(data):
    """Compare entire CII invoices, never replace either immutable original."""
    root = xml_root(data)
    if root.tag != '{' + NS['rsm'] + '}CrossIndustryInvoice':
        return None
    profiles = root.findall('rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID', NS)
    if len(profiles) != 1 or profiles[0].text not in (EN16931, XRECHNUNG_3):
        return None
    profiles[0].text = EN16931
    for term in root.findall('rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement/'
                             'ram:SpecifiedTradePaymentTerms/ram:Description', NS):
        if term.text:
            term.text = term.text.rstrip(' \t\r\n')
    return hashlib.sha256(etree.tostring(root, method='c14n')).hexdigest()


def text(node, path):
    found = node.find(path, NS)
    value = (found.text or "").strip() if found is not None else ""
    if len(value) > 10000:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    return value or None


def attr(node, path, name):
    found = node.find(path, NS)
    value = found.get(name) if found is not None else None
    if value and len(value) > 200:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    return value


def invoice_notes(root, *, cii=False):
    """Read every document-level BT-22 in order, never line/payment notes.

    BT-22 does not distinguish salutations, introductions and other notes.
    Preserve their text and optional BT-21 instead of guessing their purpose.
    """
    nodes = root.findall("rsm:ExchangedDocument/ram:IncludedNote" if cii else "cbc:Note", NS)
    if len(nodes) > 100:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    notes, length = [], 0
    for entry in nodes:
        content = text(entry, "ram:Content" if cii else ".")
        code = text(entry, "ram:SubjectCode") if cii else None
        length += len(content or "") + len(code or "")
        if length > 100000:
            raise DocumentError("DOCUMENT_XML_LIMIT")
        if content:
            notes.append({"text": content, "betreff_code": code})
    return notes


def payment_terms(node, path):
    # A payment description can contain free text and multiple BT-20 lines.
    parts = []
    length = 0
    for entry in node.iterfind(path, NS):
        value = text(entry, ".")
        if value:
            length += len(value) + bool(parts)
            if length > 10000:
                raise DocumentError("DOCUMENT_XML_LIMIT")
            parts.append(value)
    return "\n".join(parts) or None


def product_fields(line, *, cii=False):
    """Keep distinct BT-153/154/155 values even when the name is just a SKU."""
    if cii:
        name = text(line, "ram:SpecifiedTradeProduct/ram:Name")
        description = text(line, "ram:SpecifiedTradeProduct/ram:Description")
        sku = text(line, "ram:SpecifiedTradeProduct/ram:SellerAssignedID")
    else:
        name = text(line, "cac:Item/cbc:Name")
        description = text(line, "cac:Item/cbc:Description")
        sku = text(line, "cac:Item/cac:SellersItemIdentification/cbc:ID")
    result = {"beschreibung": description or name}
    if name and description and name != description:
        result["artikelname"] = name
    if sku:
        result["artikelnummer"] = sku
    return result


def decimal_value(value):
    if value is None:
        return None
    try:
        if len(value) > 40 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
            raise ValueError()
        amount = Decimal(value)
        if not amount.is_finite() or abs(amount) > Decimal("9999999999999999.999999"):
            raise ValueError()
        return amount
    except (InvalidOperation, ValueError):
        raise DocumentError("DOCUMENT_INVALID") from None


def number(node, path):
    # Preserve exact XML decimals across the worker JSON boundary. The legacy
    # public preview schema can still serialize numbers for older clients.
    value = decimal_value(text(node, path))
    return str(value) if value is not None else None


def date_value(node, path, *, cii=False):
    value = text(node, path)
    if not value:
        return None
    try:
        if cii:
            if attr(node, path, "format") != "102" or len(value) != 8 or not value.isdigit():
                raise ValueError()
            return date(int(value[:4]), int(value[4:6]), int(value[6:])).isoformat()
        # xs:date permits a timezone suffix. Preserve the stated calendar day;
        # an invoice date is not a timestamp to convert to the server timezone.
        match = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(Z|[+-][0-9]{2}:[0-9]{2})?", value)
        if not match:
            raise ValueError()
        zone = match[2]
        if zone and zone != "Z":
            hours, minutes = int(zone[1:3]), int(zone[4:6])
            if hours > 14 or minutes > 59 or (hours == 14 and minutes != 0):
                raise ValueError()
        return date.fromisoformat(match[1]).isoformat()
    except ValueError:
        raise DocumentError("DOCUMENT_INVALID") from None


def parties_ubl(root, result):
    for key, path in [("lieferant", "cac:AccountingSupplierParty/cac:Party"),
                      ("kunde", "cac:AccountingCustomerParty/cac:Party")]:
        party = root.find(path, NS)
        if party is None:
            continue
        result[key + "_name"] = text(party, "cac:PartyLegalEntity/cbc:RegistrationName") or text(party, "cac:PartyName/cbc:Name")
        for field, source in {"plz": "cbc:PostalZone", "ort": "cbc:CityName", "land": "cac:Country/cbc:IdentificationCode"}.items():
            result[key + "_" + field] = text(party, "cac:PostalAddress/" + source)
        address = [text(party, "cac:PostalAddress/" + p) for p in
                   ["cbc:StreetName", "cbc:AdditionalStreetName", "cac:AddressLine/cbc:Line"]]
        result[key + "_adresse"] = ", ".join(x for x in address if x) or None
        result[key + "_email"] = text(party, "cac:Contact/cbc:ElectronicMail")
        if not result[key + "_email"] and attr(party, "cbc:EndpointID", "schemeID") == "EM":
            result[key + "_email"] = text(party, "cbc:EndpointID")
        result[key + "_endpoint"] = text(party, "cbc:EndpointID")
        result[key + "_endpoint_scheme"] = attr(party, "cbc:EndpointID", "schemeID")
        if key == "kunde":
            result["kunde_kontakt_name"] = text(party, "cac:Contact/cbc:Name")
            result["kunde_telefon"] = text(party, "cac:Contact/cbc:Telephone")
            result["kunde_kontakt_email"] = text(party, "cac:Contact/cbc:ElectronicMail")
        if key == "lieferant":
            # A bank-assigned SEPA creditor ID (BT-90) is not a seller identifier.
            result["lieferant_id"] = next((text(node, ".") for node in
                party.findall("cac:PartyIdentification/cbc:ID", NS) if node.get("schemeID") != "SEPA"), None)
            result["lieferant_kontakt_name"] = text(party, "cac:Contact/cbc:Name")
            result["lieferant_telefon"] = text(party, "cac:Contact/cbc:Telephone")
            for tax in party.findall("cac:PartyTaxScheme", NS):
                field = "ust_idnr" if text(tax, "cac:TaxScheme/cbc:ID") == "VAT" else "steuernummer"
                result[field] = text(tax, "cbc:CompanyID")


def extract_ubl(root, credit):
    fields = {
        "rechnungsnummer": "cbc:ID", "waehrung": "cbc:DocumentCurrencyCode",
        "betreff": "cbc:Note", "kundennummer": "cbc:BuyerReference", "bestellnummer": "cac:OrderReference/cbc:ID",
        "iban": "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID",
        "bic": "cac:PaymentMeans/cac:PayeeFinancialAccount/cac:FinancialInstitutionBranch/cbc:ID",
        "kontoname": "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:Name",
        "profil_id": "cbc:CustomizationID",
        "prozess_id": "cbc:ProfileID",
    }
    result = {key: text(root, path) for key, path in fields.items()}
    result["zahlungsbedingung_text"] = payment_terms(root, "cac:PaymentTerms/cbc:Note")
    result['zahlungsart_codes'] = [text(node, 'cbc:PaymentMeansCode') for node in root.findall('cac:PaymentMeans', NS)]
    result["rechnungstexte"] = invoice_notes(root)
    result["dokumenttyp"] = "381" if credit else (text(root, "cbc:InvoiceTypeCode") or "380")
    references = root.findall('cac:BillingReference/cac:InvoiceDocumentReference', NS)
    result['bezugsrechnungen'] = [{'nummer':text(ref,'cbc:ID'), 'datum':date_value(ref,'cbc:IssueDate')} for ref in references]
    if len(references) == 1:
        result['bezugsrechnung'], result['bezugsrechnungsdatum'] = result['bezugsrechnungen'][0].values()
    for key, path in {"rechnungsdatum": "cbc:IssueDate", "faelligkeitsdatum": "cbc:DueDate",
                      "leistung_beginn": "cac:InvoicePeriod/cbc:StartDate", "leistung_ende": "cac:InvoicePeriod/cbc:EndDate"}.items():
        result[key] = date_value(root, path)
    if result["faelligkeitsdatum"] is None:
        result["faelligkeitsdatum"] = date_value(root, "cac:PaymentMeans/cbc:PaymentDueDate")
    for key, path in {"gesamtbetrag_netto": "cbc:TaxExclusiveAmount", "gesamtbetrag_brutto": "cbc:TaxInclusiveAmount",
                      "zahlbetrag": "cbc:PayableAmount"}.items():
        result[key] = number(root, "cac:LegalMonetaryTotal/" + path)
    # BT-110 is in invoice currency. BT-111 in accounting currency is not added.
    taxes = [tax for tax in root.findall("cac:TaxTotal/cbc:TaxAmount", NS)
             if tax.get("currencyID") == result["waehrung"]]
    if len(taxes) > 1:
        raise DocumentError("DOCUMENT_INVALID")
    result["gesamt_umsatzsteuerbetrag"] = str(decimal_value(taxes[0].text)) if taxes else None
    parties_ubl(root, result)
    lines = root.findall("cac:CreditNoteLine" if credit else "cac:InvoiceLine", NS)
    if len(lines) > MAX_LINES:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    result["posten"] = []
    for line in lines:
        quantity = "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity"
        result["posten"].append({
            "positionsnummer": text(line, "cbc:ID"),
            **product_fields(line),
            "menge": number(line, quantity), "einheit": attr(line, quantity, "unitCode"),
            "einzelpreis_netto": number(line, "cac:Price/cbc:PriceAmount"),
            "positions_gesamtpreis_netto": number(line, "cbc:LineExtensionAmount"),
            "umsatzsteuersatz": number(line, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent"),
            "steuerkategorie": text(line, "cac:Item/cac:ClassifiedTaxCategory/cbc:ID"),
        })
    return result


def extract_cii(root):
    transaction = root.find("rsm:SupplyChainTradeTransaction", NS)
    if transaction is None:
        raise DocumentError("DOCUMENT_INVALID")
    agreement = "ram:ApplicableHeaderTradeAgreement/"
    settlement = "ram:ApplicableHeaderTradeSettlement/"
    result = {
        "rechnungsnummer": text(root, "rsm:ExchangedDocument/ram:ID"),
        "dokumenttyp": text(root, "rsm:ExchangedDocument/ram:TypeCode"),
        "rechnungsdatum": date_value(root, "rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString", cii=True),
        "betreff": text(root, "rsm:ExchangedDocument/ram:IncludedNote/ram:Content"),
        "profil_id": text(root, "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID"),
        "prozess_id": text(root, "rsm:ExchangedDocumentContext/ram:BusinessProcessSpecifiedDocumentContextParameter/ram:ID"),
        "waehrung": text(transaction, settlement + "ram:InvoiceCurrencyCode"),
        "kundennummer": text(transaction, agreement + "ram:BuyerReference"),
        "bestellnummer": text(transaction, agreement + "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"),
        "zahlungsbedingung_text": payment_terms(transaction, settlement + "ram:SpecifiedTradePaymentTerms/ram:Description"),
    }
    result["rechnungstexte"] = invoice_notes(root, cii=True)
    result['zahlungsart_codes'] = [text(node, 'ram:TypeCode') for node in transaction.findall(
        settlement + 'ram:SpecifiedTradeSettlementPaymentMeans', NS)]
    for key, path in {"gesamtbetrag_netto": "ram:TaxBasisTotalAmount", "gesamtbetrag_brutto": "ram:GrandTotalAmount",
                      "zahlbetrag": "ram:DuePayableAmount"}.items():
        result[key] = number(transaction, settlement + "ram:SpecifiedTradeSettlementHeaderMonetarySummation/" + path)
    taxes = transaction.findall(settlement + "ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount", NS)
    taxes = [n for n in taxes if n.get("currencyID") == result["waehrung"]]
    if len(taxes) > 1:
        raise DocumentError("DOCUMENT_INVALID")
    result["gesamt_umsatzsteuerbetrag"] = str(decimal_value(taxes[0].text)) if taxes else None
    for key, path in {
        "faelligkeitsdatum": "ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString",
        "leistung_beginn": "ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString",
        "leistung_ende": "ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString",
    }.items():
        result[key] = date_value(transaction, settlement + path, cii=True)
    for key, path in {"iban": "ram:PayeePartyCreditorFinancialAccount/ram:IBANID",
                      "bic": "ram:PayeeSpecifiedCreditorFinancialInstitution/ram:BICID",
                      "bankname": "ram:PayeeSpecifiedCreditorFinancialInstitution/ram:Name",
                      "kontoname": "ram:PayeePartyCreditorFinancialAccount/ram:AccountName"}.items():
        result[key] = text(transaction, settlement + "ram:SpecifiedTradeSettlementPaymentMeans/" + path)
    for key, party_name in [("lieferant", "ram:SellerTradeParty"), ("kunde", "ram:BuyerTradeParty")]:
        party = transaction.find(agreement + party_name, NS)
        if party is None:
            continue
        result[key + "_name"] = text(party, "ram:Name")
        for field, tag in {"plz": "ram:PostcodeCode", "ort": "ram:CityName", "land": "ram:CountryID"}.items():
            result[key + "_" + field] = text(party, "ram:PostalTradeAddress/" + tag)
        result[key + "_adresse"] = ", ".join(filter(None, [text(party, "ram:PostalTradeAddress/ram:" + line)
                                                                     for line in ["LineOne", "LineTwo", "LineThree"]])) or None
        result[key + "_email"] = text(party, "ram:DefinedTradeContact/ram:EmailURIUniversalCommunication/ram:URIID")
        endpoint = "ram:URIUniversalCommunication/ram:URIID"
        result[key + "_endpoint"] = text(party, endpoint)
        result[key + "_endpoint_scheme"] = attr(party, endpoint, "schemeID")
        if not result[key + "_email"] and result[key + "_endpoint_scheme"] == "EM":
            result[key + "_email"] = result[key + "_endpoint"]
        if key == "kunde":
            result["kunde_kontakt_name"] = text(party, "ram:DefinedTradeContact/ram:PersonName")
            result["kunde_telefon"] = text(party, "ram:DefinedTradeContact/ram:TelephoneUniversalCommunication/ram:CompleteNumber")
            result["kunde_kontakt_email"] = text(party, "ram:DefinedTradeContact/ram:EmailURIUniversalCommunication/ram:URIID")
        if key == "lieferant":
            result["lieferant_id"] = text(party, "ram:ID") or text(party, "ram:GlobalID")
            result["lieferant_kontakt_name"] = text(party, "ram:DefinedTradeContact/ram:PersonName")
            result["lieferant_telefon"] = text(party, "ram:DefinedTradeContact/ram:TelephoneUniversalCommunication/ram:CompleteNumber")
            for tax in party.findall("ram:SpecifiedTaxRegistration/ram:ID", NS):
                if tax.get("schemeID") in {"VA", "FC"}:
                    result["ust_idnr" if tax.get("schemeID") == "VA" else "steuernummer"] = (tax.text or "").strip()[:200]
    references = transaction.findall(settlement + 'ram:InvoiceReferencedDocument', NS)
    result['bezugsrechnungen'] = [{'nummer':text(ref,'ram:IssuerAssignedID'),
        'datum':date_value(ref,'ram:FormattedIssueDateTime/qdt:DateTimeString',cii=True)} for ref in references]
    if len(references) == 1:
        result['bezugsrechnung'], result['bezugsrechnungsdatum'] = result['bezugsrechnungen'][0].values()
    lines = transaction.findall("ram:IncludedSupplyChainTradeLineItem", NS)
    if len(lines) > MAX_LINES:
        raise DocumentError("DOCUMENT_XML_LIMIT")
    result["posten"] = []
    for line in lines:
        result["posten"].append({
            "positionsnummer": text(line, "ram:AssociatedDocumentLineDocument/ram:LineID"),
            **product_fields(line, cii=True),
            "menge": number(line, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity"),
            "einheit": attr(line, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", "unitCode"),
            "einzelpreis_netto": number(line, "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount"),
            "positions_gesamtpreis_netto": number(line, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount"),
            "umsatzsteuersatz": number(line, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent"),
            "steuerkategorie": text(line, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:CategoryCode"),
        })
    return result


def extract_xml(data):
    root = xml_root(data)
    syntax = ROOTS.get(root.tag)
    if syntax is None:
        return {"verarbeitungs_status": "keine_e_rechnung_erkannt", "nachricht": "Keine unterstützte Rechnungs-XML erkannt.",
                "metadaten": None, "erkannter_typ": None, "validierungs_status": "nicht_geprueft"}
    metadata = extract_cii(root) if syntax == "UN/CEFACT CII" else extract_ubl(root, syntax == "UBL CreditNote")
    metadata["extraktions_quelle"] = syntax
    return {"verarbeitungs_status": "erfolgreich_extrahiert", "nachricht": "Rechnungsdaten ausgelesen. Eine Konformitätsprüfung steht noch aus.",
            "metadaten": with_discounts(metadata), "erkannter_typ": syntax, "validierungs_status": "nicht_geprueft",
            "xml_sha256": hashlib.sha256(data).hexdigest(),
            "_xml_base64": base64.b64encode(data).decode("ascii")}


def check_pdf(pdf):
    if pdf.is_encrypted:
        raise DocumentError("DOCUMENT_ENCRYPTED")
    if not 1 <= len(pdf.pages) <= MAX_PAGES:
        raise DocumentError("DOCUMENT_PAGES")
    metadata = pdf.Root.get("/Metadata")
    if metadata is not None:
        import pikepdf
        if not isinstance(metadata, pikepdf.Stream):
            raise DocumentError("DOCUMENT_INVALID")
        xmp = metadata.read_bytes()
        if len(xmp) > 1024 * 1024:
            raise DocumentError("DOCUMENT_XML_LIMIT")
        xml_root(xmp)  # XMP may also contain hostile DTD/entities.
    for page in pdf.pages:
        try:
            x1, y1, x2, y2 = (float(x) for x in page.mediabox)
            unit = float(page.obj.get("/UserUnit", 1))
            width, height = abs(x2 - x1) * unit, abs(y2 - y1) * unit
            if not all(math.isfinite(x) for x in (width, height, unit)) or unit <= 0 or min(width, height) <= 0 or max(width, height) > 2000 or width * height > 1500000:
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            raise DocumentError("DOCUMENT_DIMENSIONS") from None


def extract_pdf(data):
    import pikepdf
    if len(data) > MAX_INPUT or not data.startswith(b"%PDF-"):
        raise DocumentError("DOCUMENT_INVALID")
    try:
        with pikepdf.Pdf.open(io.BytesIO(data), attempt_recovery=False) as pdf:
            check_pdf(pdf)
            # Inspect both the standard name tree and Associated Files. AF-only
            # attachments occur in real invoices; conflicting XML is ambiguous.
            specs = [spec.obj for spec in pdf.attachments.values()]
            af = pdf.Root.get("/AF", [])
            if not isinstance(af, (list, pikepdf.Array)):
                raise DocumentError("DOCUMENT_INVALID")
            specs.extend(af)
            if len(specs) > 40:
                raise DocumentError("DOCUMENT_ATTACHMENTS")
            seen, candidates, decoded = set(), {}, 0
            for spec in specs:
                filename = str(spec.get("/UF", spec.get("/F", "")))
                if not filename.lower().endswith(".xml"):
                    continue
                ef = spec.get("/EF", {})
                for key in ("/UF", "/F"):
                    stream = ef.get(key)
                    if stream is None or not isinstance(stream, pikepdf.Stream):
                        continue
                    identity = stream.objgen
                    if identity in seen:
                        continue
                    seen.add(identity)
                    # The stream's /Size is untrusted. Decompression happens only
                    # inside the worker's memory/CPU limit, then check real bytes.
                    xml = stream.read_bytes()
                    decoded += len(xml)
                    if len(xml) > MAX_XML or decoded > 2 * MAX_XML:
                        raise DocumentError("DOCUMENT_XML_LIMIT")
                    result = extract_xml(xml)
                    if result["metadaten"] is not None:
                        candidates[result["xml_sha256"]] = result
            if len(candidates) > 1:
                raise DocumentError("DOCUMENT_AMBIGUOUS_XML")
            if candidates:
                result = next(iter(candidates.values()))
                result["erkannter_typ"] += " (in PDF eingebettet)"
                return result
            return {"verarbeitungs_status": "keine_e_rechnung_erkannt", "nachricht": "Keine eingebettete Rechnungs-XML gefunden. Texterkennung ist möglich.",
                    "metadaten": None, "erkannter_typ": "PDF", "validierungs_status": "nicht_geprueft"}
    except pikepdf.PasswordError:
        raise DocumentError("DOCUMENT_ENCRYPTED") from None
    except (pikepdf.PdfError, ValueError, TypeError, AttributeError):
        raise DocumentError("DOCUMENT_INVALID") from None
