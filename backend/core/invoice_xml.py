"""UBL XRechnung and CII EN16931 serializers; all totals come from one model."""

from lxml import etree as ET
from core.invoice_document import InvoiceDocument, decimal_text, tax_reason_text

NS = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}
XR = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"


def line_note(item, shared_tax_reason):
    section = 'Abschnitt: ' + item.abschnitt if item.abschnitt else None
    tax = None if shared_tax_reason else tax_reason_text(item.steuerkategorie, item.steuerbefreiungsgrund)
    return '\n'.join(filter(None, (section, tax))) or None


def node(parent, tag, value=None, **attrs):
    prefix, name = tag.split(":")
    result = ET.SubElement(parent, "{" + NS[prefix] + "}" + name, attrs)
    if value is not None:
        result.text = str(value)
    return result


def optional(parent, tag, value, **attrs):
    return node(parent, tag, value, **attrs) if value not in (None, "") else None


def xml_bytes(root):
    return ET.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def ubl(doc: InvoiceDocument):
    doc.require_xrechnung()
    credit = doc.dokumenttyp == "381"
    kind = "CreditNote" if credit else "Invoice"
    root = ET.Element(
        "{urn:oasis:names:specification:ubl:schema:xsd:" + kind + "-2}" + kind,
        nsmap={
            None: "urn:oasis:names:specification:ubl:schema:xsd:" + kind + "-2",
            "cbc": NS["cbc"],
            "cac": NS["cac"],
        },
    )

    def amount(parent, tag, value):
        return node(parent, "cbc:" + tag, f"{value:.2f}", currencyID=doc.waehrung)

    node(root, "cbc:CustomizationID", XR)
    node(root, "cbc:ProfileID", PROCESS)
    node(root, "cbc:ID", doc.rechnungsnummer)
    node(root, "cbc:IssueDate", doc.rechnungsdatum.isoformat())
    if not credit and doc.faelligkeitsdatum:
        node(root, "cbc:DueDate", doc.faelligkeitsdatum.isoformat())
    node(root, "cbc:" + kind + "TypeCode", doc.dokumenttyp)
    optional(root, "cbc:Note", doc.invoice_note)
    node(root, "cbc:DocumentCurrencyCode", doc.waehrung)
    node(root, "cbc:BuyerReference", doc.kundennummer)
    if doc.leistung_beginn:
        period = node(root, "cac:InvoicePeriod")
        node(period, "cbc:StartDate", doc.leistung_beginn.isoformat())
        node(period, "cbc:EndDate", doc.leistung_ende.isoformat())
    if doc.bestellnummer:
        node(node(root, "cac:OrderReference"), "cbc:ID", doc.bestellnummer)
    if doc.bezugsrechnung:
        reference = node(
            node(root, "cac:BillingReference"), "cac:InvoiceDocumentReference"
        )
        node(reference, "cbc:ID", doc.bezugsrechnung)
        if doc.bezugsrechnungsdatum:
            node(reference, "cbc:IssueDate", doc.bezugsrechnungsdatum.isoformat())
    for prefix, part in [
        ("lieferant", "AccountingSupplierParty"),
        ("kunde", "AccountingCustomerParty"),
    ]:
        party = node(node(root, "cac:" + part), "cac:Party")
        endpoint, scheme = doc.endpoint(prefix)
        node(party, "cbc:EndpointID", endpoint, schemeID=scheme)
        if prefix == "lieferant" and doc.lieferant_id:
            node(node(party, "cac:PartyIdentification"), "cbc:ID", doc.lieferant_id)
        address = node(party, "cac:PostalAddress")
        node(address, "cbc:StreetName", getattr(doc, prefix + "_adresse"))
        optional(address, "cbc:AdditionalStreetName", getattr(doc, prefix + "_adresszusatz"))
        node(address, "cbc:CityName", getattr(doc, prefix + "_ort"))
        node(address, "cbc:PostalZone", getattr(doc, prefix + "_plz"))
        node(
            node(address, "cac:Country"),
            "cbc:IdentificationCode",
            getattr(doc, prefix + "_land"),
        )
        ids = (
            [(doc.ust_idnr, "VAT"), (doc.steuernummer, "FC")]
            if prefix == "lieferant"
            else [(doc.kunde_ust_idnr, "VAT")]
        )
        for identifier, scheme in ids:
            if identifier:
                tax = node(party, "cac:PartyTaxScheme")
                node(tax, "cbc:CompanyID", identifier)
                node(node(tax, "cac:TaxScheme"), "cbc:ID", scheme)
        node(
            node(party, "cac:PartyLegalEntity"),
            "cbc:RegistrationName",
            getattr(doc, prefix + "_name"),
        )
        if prefix == "lieferant":
            contact = node(party, "cac:Contact")
            node(contact, "cbc:Name", doc.lieferant_kontakt_name)
            node(contact, "cbc:Telephone", doc.lieferant_telefon)
            node(contact, "cbc:ElectronicMail", doc.lieferant_email)
    if doc.lieferland or doc.lieferdatum:
        delivery = node(root, "cac:Delivery")
        if doc.lieferdatum:
            node(delivery, "cbc:ActualDeliveryDate", doc.lieferdatum.isoformat())
        if doc.lieferland:
            address = node(node(delivery, "cac:DeliveryLocation"), "cac:Address")
            node(address, "cbc:StreetName", doc.lieferadresse)
            node(address, "cbc:CityName", doc.lieferort)
            node(address, "cbc:PostalZone", doc.lieferplz)
            node(node(address, "cac:Country"), "cbc:IdentificationCode", doc.lieferland)
    payment = node(root, "cac:PaymentMeans")
    node(payment, "cbc:PaymentMeansCode", doc.zahlungsart)
    if credit and doc.faelligkeitsdatum:
        node(payment, "cbc:PaymentDueDate", doc.faelligkeitsdatum.isoformat())
    node(payment, "cbc:PaymentID", doc.rechnungsnummer)
    if doc.iban:
        account = node(payment, "cac:PayeeFinancialAccount")
        node(account, "cbc:ID", doc.iban)
        optional(account, "cbc:Name", doc.kontoname)
        if doc.bic:
            node(node(account, "cac:FinancialInstitutionBranch"), "cbc:ID", doc.bic)
    if doc.terms:
        node(node(root, "cac:PaymentTerms"), "cbc:Note", doc.terms)
    tax = node(root, "cac:TaxTotal")
    amount(tax, "TaxAmount", doc.tax)
    for group in doc.tax_groups:
        subtotal = node(tax, "cac:TaxSubtotal")
        amount(subtotal, "TaxableAmount", group["base"])
        amount(subtotal, "TaxAmount", group["tax"])
        category = node(subtotal, "cac:TaxCategory")
        node(category, "cbc:ID", group["category"])
        node(category, "cbc:Percent", decimal_text(group["rate"]))
        optional(category, "cbc:TaxExemptionReason", group["reason"])
        node(node(category, "cac:TaxScheme"), "cbc:ID", "VAT")
    total = node(root, "cac:LegalMonetaryTotal")
    for field, value in [
        ("LineExtensionAmount", doc.net),
        ("TaxExclusiveAmount", doc.net),
        ("TaxInclusiveAmount", doc.gross),
        ("PrepaidAmount", doc.vorausgezahlt),
        ("PayableRoundingAmount", doc.rundungsbetrag),
        ("PayableAmount", doc.payable),
    ]:
        amount(total, field, value)
    shared_tax_reason = doc.shared_tax_reason
    for item in doc.posten:
        line = node(root, "cac:" + kind + "Line")
        node(line, "cbc:ID", item.positionsnummer)
        optional(line, 'cbc:Note', line_note(item, shared_tax_reason))
        node(
            line,
            "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity",
            decimal_text(item.menge),
            unitCode=item.einheit,
        )
        amount(line, "LineExtensionAmount", item.net)
        if item.allowance:
            allowance = node(line, "cac:AllowanceCharge")
            node(allowance, "cbc:ChargeIndicator", "false")
            node(allowance, "cbc:AllowanceChargeReason", "Positionsrabatt")
            if not item.rabatt_betrag:
                node(allowance, "cbc:MultiplierFactorNumeric", decimal_text(item.rabatt_prozent))
            amount(allowance, "Amount", item.allowance)
            if not item.rabatt_betrag:
                amount(allowance, "BaseAmount", item.base)
        product = node(line, "cac:Item")
        node(product, "cbc:Name", item.beschreibung)
        category = node(product, "cac:ClassifiedTaxCategory")
        node(category, "cbc:ID", item.steuerkategorie)
        if item.steuerkategorie != "O":
            node(category, "cbc:Percent", decimal_text(item.umsatzsteuersatz))
        node(node(category, "cac:TaxScheme"), "cbc:ID", "VAT")
        price = node(line, "cac:Price")
        node(
            price,
            "cbc:PriceAmount",
            decimal_text(item.einzelpreis_netto),
            currencyID=doc.waehrung,
        )
        node(price, "cbc:BaseQuantity", "1", unitCode=item.einheit)
    return xml_bytes(root)


def cii(doc: InvoiceDocument, *, xrechnung=False):
    if xrechnung:
        doc.require_xrechnung()
    root = ET.Element(
        "{" + NS["rsm"] + "}CrossIndustryInvoice",
        nsmap={p: NS[p] for p in ["rsm", "ram", "udt", "qdt"]},
    )

    def date_node(parent, tag, value, qualified=False):
        if value:
            node(
                node(parent, "ram:" + tag),
                ("qdt" if qualified else "udt") + ":DateTimeString",
                value.strftime("%Y%m%d"),
                format="102",
            )

    def amount(parent, tag, value, **attrs):
        return node(parent, "ram:" + tag, f"{value:.2f}", **attrs)

    context = node(root, "rsm:ExchangedDocumentContext")
    node(
        node(context, "ram:BusinessProcessSpecifiedDocumentContextParameter"),
        "ram:ID",
        PROCESS,
    )
    node(
        node(context, "ram:GuidelineSpecifiedDocumentContextParameter"),
        "ram:ID",
        XR if xrechnung else "urn:cen.eu:en16931:2017",
    )
    header = node(root, "rsm:ExchangedDocument")
    node(header, "ram:ID", doc.rechnungsnummer)
    node(header, "ram:TypeCode", doc.dokumenttyp)
    date_node(header, "IssueDateTime", doc.rechnungsdatum)
    if doc.invoice_note:
        node(node(header, "ram:IncludedNote"), "ram:Content", doc.invoice_note)
    transaction = node(root, "rsm:SupplyChainTradeTransaction")
    shared_tax_reason = doc.shared_tax_reason
    for item in doc.posten:
        line = node(transaction, "ram:IncludedSupplyChainTradeLineItem")
        line_document = node(line, "ram:AssociatedDocumentLineDocument")
        node(
            line_document,
            "ram:LineID",
            item.positionsnummer,
        )
        if note := line_note(item, shared_tax_reason):
            node(node(line_document, 'ram:IncludedNote'), 'ram:Content', note)
        node(node(line, "ram:SpecifiedTradeProduct"), "ram:Name", item.beschreibung)
        agreement = node(line, "ram:SpecifiedLineTradeAgreement")
        price = node(agreement, "ram:NetPriceProductTradePrice")
        node(price, "ram:ChargeAmount", decimal_text(item.einzelpreis_netto))
        node(price, "ram:BasisQuantity", "1", unitCode=item.einheit)
        node(
            node(line, "ram:SpecifiedLineTradeDelivery"),
            "ram:BilledQuantity",
            decimal_text(item.menge),
            unitCode=item.einheit,
        )
        settlement = node(line, "ram:SpecifiedLineTradeSettlement")
        tax = node(settlement, "ram:ApplicableTradeTax")
        node(tax, "ram:TypeCode", "VAT")
        node(tax, "ram:CategoryCode", item.steuerkategorie)
        if item.steuerkategorie != "O":
            node(tax, "ram:RateApplicablePercent", decimal_text(item.umsatzsteuersatz))
        if item.allowance:
            allowance = node(settlement, "ram:SpecifiedTradeAllowanceCharge")
            node(node(allowance, "ram:ChargeIndicator"), "udt:Indicator", "false")
            if not item.rabatt_betrag:
                node(allowance, "ram:CalculationPercent", decimal_text(item.rabatt_prozent))
                amount(allowance, "BasisAmount", item.base)
            amount(allowance, "ActualAmount", item.allowance)
            node(allowance, "ram:Reason", "Positionsrabatt")
        amount(
            node(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation"),
            "LineTotalAmount",
            item.net,
        )
    agreement = node(transaction, "ram:ApplicableHeaderTradeAgreement")
    optional(agreement, "ram:BuyerReference", doc.kundennummer)
    for prefix, part in [
        ("lieferant", "SellerTradeParty"),
        ("kunde", "BuyerTradeParty"),
    ]:
        party = node(agreement, "ram:" + part)
        if prefix == "lieferant":
            optional(party, "ram:ID", doc.lieferant_id)
        node(party, "ram:Name", getattr(doc, prefix + "_name"))
        if prefix == "lieferant" and any(
            [doc.lieferant_kontakt_name, doc.lieferant_telefon, doc.lieferant_email]
        ):
            contact = node(party, "ram:DefinedTradeContact")
            optional(contact, "ram:PersonName", doc.lieferant_kontakt_name)
            if doc.lieferant_telefon:
                node(
                    node(contact, "ram:TelephoneUniversalCommunication"),
                    "ram:CompleteNumber",
                    doc.lieferant_telefon,
                )
            if doc.lieferant_email:
                node(
                    node(contact, "ram:EmailURIUniversalCommunication"),
                    "ram:URIID",
                    doc.lieferant_email,
                )
        address = node(party, "ram:PostalTradeAddress")
        for field, tag in [
            ("plz", "PostcodeCode"),
            ("adresse", "LineOne"),
            ("ort", "CityName"),
            ("land", "CountryID"),
        ]:
            node(address, "ram:" + tag, getattr(doc, prefix + "_" + field))
            if field == "adresse":
                optional(address, "ram:LineTwo", getattr(doc, prefix + "_adresszusatz"))
        endpoint, scheme = doc.endpoint(prefix)
        if endpoint:
            node(
                node(party, "ram:URIUniversalCommunication"),
                "ram:URIID",
                endpoint,
                schemeID=scheme,
            )
        ids = (
            [(doc.ust_idnr, "VA"), (doc.steuernummer, "FC")]
            if prefix == "lieferant"
            else [(doc.kunde_ust_idnr, "VA")]
        )
        for identifier, scheme in ids:
            if identifier:
                node(
                    node(party, "ram:SpecifiedTaxRegistration"),
                    "ram:ID",
                    identifier,
                    schemeID=scheme,
                )
    if doc.bestellnummer:
        node(
            node(agreement, "ram:BuyerOrderReferencedDocument"),
            "ram:IssuerAssignedID",
            doc.bestellnummer,
        )
    delivery = node(transaction, "ram:ApplicableHeaderTradeDelivery")
    if doc.lieferland:
        address = node(node(delivery, "ram:ShipToTradeParty"), "ram:PostalTradeAddress")
        node(address, "ram:PostcodeCode", doc.lieferplz)
        node(address, "ram:LineOne", doc.lieferadresse)
        node(address, "ram:CityName", doc.lieferort)
        node(address, "ram:CountryID", doc.lieferland)
    if doc.lieferdatum:
        date_node(
            node(delivery, "ram:ActualDeliverySupplyChainEvent"),
            "OccurrenceDateTime",
            doc.lieferdatum,
        )
    settlement = node(transaction, "ram:ApplicableHeaderTradeSettlement")
    node(settlement, "ram:PaymentReference", doc.rechnungsnummer)
    node(settlement, "ram:InvoiceCurrencyCode", doc.waehrung)
    payment = node(settlement, "ram:SpecifiedTradeSettlementPaymentMeans")
    node(payment, "ram:TypeCode", doc.zahlungsart)
    if doc.iban:
        account = node(payment, "ram:PayeePartyCreditorFinancialAccount")
        node(account, "ram:IBANID", doc.iban)
        optional(account, "ram:AccountName", doc.kontoname)
        if doc.bic:
            node(
                node(payment, "ram:PayeeSpecifiedCreditorFinancialInstitution"),
                "ram:BICID",
                doc.bic,
            )
    for group in doc.tax_groups:
        tax = node(settlement, "ram:ApplicableTradeTax")
        amount(tax, "CalculatedAmount", group["tax"])
        node(tax, "ram:TypeCode", "VAT")
        optional(tax, "ram:ExemptionReason", group["reason"])
        amount(tax, "BasisAmount", group["base"])
        node(tax, "ram:CategoryCode", group["category"])
        node(tax, "ram:RateApplicablePercent", decimal_text(group["rate"]))
    if doc.leistung_beginn:
        period = node(settlement, "ram:BillingSpecifiedPeriod")
        date_node(period, "StartDateTime", doc.leistung_beginn)
        date_node(period, "EndDateTime", doc.leistung_ende)
    if doc.terms or doc.faelligkeitsdatum:
        terms = node(settlement, "ram:SpecifiedTradePaymentTerms")
        optional(terms, "ram:Description", doc.terms)
        date_node(terms, "DueDateDateTime", doc.faelligkeitsdatum)
    total = node(settlement, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    for field, value in [
        ("LineTotalAmount", doc.net),
        ("TaxBasisTotalAmount", doc.net),
    ]:
        amount(total, field, value)
    amount(total, "TaxTotalAmount", doc.tax, currencyID=doc.waehrung)
    amount(total, "RoundingAmount", doc.rundungsbetrag)
    amount(total, "GrandTotalAmount", doc.gross)
    amount(total, "TotalPrepaidAmount", doc.vorausgezahlt)
    amount(total, "DuePayableAmount", doc.payable)
    if doc.bezugsrechnung:
        reference = node(settlement, "ram:InvoiceReferencedDocument")
        node(reference, "ram:IssuerAssignedID", doc.bezugsrechnung)
        date_node(
            reference,
            "FormattedIssueDateTime",
            doc.bezugsrechnungsdatum,
            qualified=True,
        )
    return xml_bytes(root)
