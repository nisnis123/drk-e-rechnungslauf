"""Adversarial documents and financial extraction regressions (synthetic data)."""
import io
import unittest
from unittest.mock import patch

import httpx
import pikepdf
from fastapi import HTTPException

from core.document_client import process_document
from core.document_jobs import DocumentError
from core.einvoice_extract import MAX_XML, check_pdf, extract_pdf, extract_xml


def ubl(*, credit=False, extra="", namespace=None, amount="119.00"):
    tag = "CreditNote" if credit else "Invoice"
    namespace = namespace or f"urn:oasis:names:specification:ubl:schema:xsd:{tag}-2"
    return f'''<{tag} xmlns="{namespace}" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
      <cbc:ID>SYNTHETIC</cbc:ID><cbc:IssueDate>2026-10-20</cbc:IssueDate><cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
      <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">19.00</cbc:TaxAmount></cac:TaxTotal>
      <cac:TaxTotal><cbc:TaxAmount currencyID="USD">21.00</cbc:TaxAmount></cac:TaxTotal>
      <cac:LegalMonetaryTotal><cbc:TaxExclusiveAmount>100.00</cbc:TaxExclusiveAmount><cbc:TaxInclusiveAmount>{amount}</cbc:TaxInclusiveAmount><cbc:PayableAmount>69.00</cbc:PayableAmount></cac:LegalMonetaryTotal>
      {extra}</{tag}>'''.encode()


def pdf_with_xml(*documents, af_only=False, pages=1, size=(595, 842)):
    pdf = pikepdf.Pdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=size)
    specs = []
    for i, xml in enumerate(documents):
        spec = pikepdf.AttachedFileSpec(pdf, xml, filename=f"invoice-{i}.xml", mime_type="application/xml")
        specs.append(spec.obj)
        if not af_only:
            pdf.attachments[f"invoice-{i}.xml"] = spec
    pdf.Root.AF = pikepdf.Array(specs)
    output = io.BytesIO()
    pdf.save(output)
    return output.getvalue()


class DocumentExtractionTests(unittest.TestCase):
    def test_references_and_buyer_contact_stay_separate_in_ubl_and_cii(self):
        order = ubl(extra="""
        <cbc:BuyerReference>BT10</cbc:BuyerReference>
        <cac:OrderReference><cbc:ID>BT13</cbc:ID></cac:OrderReference>
        <cac:AccountingSupplierParty><cac:Party>
          <cac:PartyIdentification><cbc:ID schemeID="SEPA">BT90</cbc:ID></cac:PartyIdentification>
          <cac:PartyIdentification><cbc:ID>BT29</cbc:ID></cac:PartyIdentification>
        </cac:Party></cac:AccountingSupplierParty>
        <cac:AccountingCustomerParty><cac:Party><cac:Contact>
          <cbc:Name>Office</cbc:Name><cbc:Telephone>123</cbc:Telephone>
          <cbc:ElectronicMail>office@example.org</cbc:ElectronicMail>
        </cac:Contact></cac:Party></cac:AccountingCustomerParty>""")
        cii = b"""<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
                    xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100">
          <rsm:SupplyChainTradeTransaction><ram:ApplicableHeaderTradeAgreement>
            <ram:BuyerReference>BT10</ram:BuyerReference>
            <ram:SellerTradeParty><ram:ID>BT29</ram:ID></ram:SellerTradeParty>
            <ram:BuyerTradeParty><ram:DefinedTradeContact>
              <ram:PersonName>Office</ram:PersonName>
              <ram:TelephoneUniversalCommunication><ram:CompleteNumber>123</ram:CompleteNumber></ram:TelephoneUniversalCommunication>
              <ram:EmailURIUniversalCommunication><ram:URIID>office@example.org</ram:URIID></ram:EmailURIUniversalCommunication>
            </ram:DefinedTradeContact></ram:BuyerTradeParty>
            <ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>BT13</ram:IssuerAssignedID></ram:BuyerOrderReferencedDocument>
          </ram:ApplicableHeaderTradeAgreement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>"""
        for result in (extract_xml(order), extract_pdf(pdf_with_xml(cii))):
            meta = result["metadaten"]
            self.assertEqual((meta["kundennummer"], meta["bestellnummer"], meta["lieferant_id"]), ("BT10", "BT13", "BT29"))
            self.assertEqual((meta["kunde_kontakt_name"], meta["kunde_telefon"], meta["kunde_kontakt_email"]),
                             ("Office", "123", "office@example.org"))

    def test_extraction_is_not_validation_or_tax_currency_addition(self):
        result = extract_xml(ubl())
        self.assertEqual(result["validierungs_status"], "nicht_geprueft")
        meta = result["metadaten"]
        self.assertEqual(meta["gesamtbetrag_brutto"], "119.00")
        self.assertEqual(meta["zahlbetrag"], "69.00")
        self.assertEqual(meta["gesamt_umsatzsteuerbetrag"], "19.00")
        self.assertEqual(result["erkannter_typ"], "UBL Invoice")

    def test_credit_note_has_distinct_type_and_credited_quantity(self):
        extra = '<cac:CreditNoteLine><cbc:ID>1</cbc:ID><cbc:CreditedQuantity unitCode="H87">2</cbc:CreditedQuantity><cbc:LineExtensionAmount>100</cbc:LineExtensionAmount></cac:CreditNoteLine>'
        meta = extract_xml(ubl(credit=True, extra=extra))["metadaten"]
        self.assertEqual(meta["dokumenttyp"], "381")
        self.assertEqual(meta["posten"][0]["menge"], "2")
        self.assertEqual(meta["posten"][0]["einheit"], "H87")

    def test_ubl_calendar_date_with_xml_schema_timezone(self):
        for suffix in ["Z", "+01:00", "-14:00"]:
            data = ubl().replace(b"2026-10-20</", ("2026-10-20" + suffix + "</").encode())
            self.assertEqual(extract_xml(data)["metadaten"]["rechnungsdatum"], "2026-10-20")
        for value in ["2026-10-20+14:01", "2026-10-20+01:60", "2026-02-30Z", "2026-10-20T00:00:00"]:
            with self.subTest(value=value), self.assertRaises(DocumentError):
                extract_xml(ubl().replace(b"2026-10-20</", (value + "</").encode()))

    def test_lookalike_namespace_is_not_an_invoice(self):
        self.assertIsNone(extract_xml(ubl(namespace="urn:oasis:names:specification:ubl:schema:xsd:Invoice-malicious"))["metadaten"])

    def test_dtd_entities_and_nonfinite_amounts_are_rejected(self):
        for data in [b'<!DOCTYPE Invoice [<!ENTITY x SYSTEM "file:///etc/passwd">]><Invoice>&x;</Invoice>',
                     ubl(amount="NaN"), ubl(amount="Infinity"), ubl(amount="9" * 80), ubl(amount="1e3")]:
            with self.subTest(data=data[:40]), self.assertRaises(DocumentError):
                extract_xml(data)

    def test_cii_scoped_parties_header_totals_dates_and_credit_note(self):
        xml = b'''<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
        <rsm:ExchangedDocument><ram:ID>CII-TEST</ram:ID><ram:TypeCode>381</ram:TypeCode><ram:IssueDateTime><udt:DateTimeString format="102">20261020</udt:DateTimeString></ram:IssueDateTime></rsm:ExchangedDocument>
        <rsm:SupplyChainTradeTransaction>
          <ram:IncludedSupplyChainTradeLineItem><ram:SpecifiedLineTradeSettlement><ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:GrandTotalAmount>999999</ram:GrandTotalAmount></ram:SpecifiedTradeSettlementHeaderMonetarySummation></ram:SpecifiedLineTradeSettlement></ram:IncludedSupplyChainTradeLineItem>
          <ram:ApplicableHeaderTradeAgreement><ram:SellerTradeParty><ram:Name>Seller</ram:Name><ram:URIUniversalCommunication><ram:URIID schemeID="0088">1234567</ram:URIID></ram:URIUniversalCommunication></ram:SellerTradeParty></ram:ApplicableHeaderTradeAgreement>
          <ram:ApplicableHeaderTradeSettlement><ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode><ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:TaxBasisTotalAmount>100</ram:TaxBasisTotalAmount><ram:TaxTotalAmount currencyID="EUR">19</ram:TaxTotalAmount><ram:TaxTotalAmount currencyID="USD">21</ram:TaxTotalAmount><ram:GrandTotalAmount>119</ram:GrandTotalAmount><ram:DuePayableAmount>69</ram:DuePayableAmount></ram:SpecifiedTradeSettlementHeaderMonetarySummation></ram:ApplicableHeaderTradeSettlement>
        </rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>'''
        meta = extract_xml(xml)["metadaten"]
        self.assertEqual(meta["dokumenttyp"], "381")
        self.assertEqual(meta["rechnungsdatum"], "2026-10-20")
        self.assertEqual(meta["gesamtbetrag_brutto"], "119")
        self.assertEqual(meta["gesamt_umsatzsteuerbetrag"], "19")
        self.assertEqual(meta["lieferant_name"], "Seller")
        self.assertIsNone(meta["lieferant_email"])

    def test_line_item_note_cannot_supply_header_fields(self):
        extra = '<cac:InvoiceLine><cac:InvoicePeriod><cbc:StartDate>2000-01-01</cbc:StartDate></cac:InvoicePeriod></cac:InvoiceLine>'
        self.assertIsNone(extract_xml(ubl(extra=extra))["metadaten"]["leistung_beginn"])

    def test_pdf_associated_files_only_and_duplicate_references(self):
        for af_only in [True, False]:
            result = extract_pdf(pdf_with_xml(ubl(), af_only=af_only))
            self.assertEqual(result["metadaten"]["rechnungsnummer"], "SYNTHETIC")
            self.assertEqual(result["validierungs_status"], "nicht_geprueft")
        self.assertIsNotNone(extract_pdf(pdf_with_xml(ubl(), ubl()))["metadaten"])

    def test_pdf_conflicting_xml_is_never_first_wins(self):
        with self.assertRaises(DocumentError) as exc:
            extract_pdf(pdf_with_xml(ubl(), ubl(amount="238")))
        self.assertEqual(exc.exception.code, "DOCUMENT_AMBIGUOUS_XML")

    def test_limits_apply_to_decompressed_attachment_not_declared_size(self):
        compressed = pdf_with_xml(b"<data>" + b"a" * MAX_XML + b"</data>")
        self.assertLess(len(compressed), 20000)
        with self.assertRaises(DocumentError) as exc:
            extract_pdf(compressed)
        self.assertEqual(exc.exception.code, "DOCUMENT_XML_LIMIT")

    def test_page_count_dimensions_and_invalid_pdf(self):
        for data, code in [(pdf_with_xml(pages=51), "DOCUMENT_PAGES"),
                           (pdf_with_xml(size=(5000, 5000)), "DOCUMENT_DIMENSIONS"),
                           (b"%PDF-1.7\ninvalid", "DOCUMENT_INVALID")]:
            with self.subTest(code=code), self.assertRaises(DocumentError) as exc:
                extract_pdf(data)
            self.assertEqual(exc.exception.code, code)

    def test_plain_pdf_has_no_conformance_claim(self):
        result = extract_pdf(pdf_with_xml())
        self.assertEqual(result["verarbeitungs_status"], "keine_e_rechnung_erkannt")
        self.assertEqual(result["validierungs_status"], "nicht_geprueft")

    def test_pdf_metadata_cannot_hide_external_entities(self):
        pdf = pikepdf.Pdf.new()
        pdf.add_blank_page()
        pdf.Root.Metadata = pdf.make_stream(b'<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///etc/passwd">]><x>&secret;</x>')
        with self.assertRaises(DocumentError):
            check_pdf(pdf)


class DocumentClientTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, response):
        real = httpx.AsyncClient
        streamed = httpx.Response(response.status_code, headers=response.headers,
                                  stream=httpx.ByteStream(response.content))
        with patch("core.document_client.httpx.AsyncClient", side_effect=lambda **kw: real(
                **kw, transport=httpx.MockTransport(lambda request: streamed))):
            return await process_document(b"%PDF-test", suffix=".pdf")

    async def test_extraction_response_has_no_added_validity(self):
        result = await self.request(httpx.Response(200, json={"validierungs_status": "nicht_geprueft"}))
        self.assertEqual(result, {"validierungs_status": "nicht_geprueft"})

    async def test_transport_failure_never_reports_validity(self):
        for status in [302, 500, 503, 504]:
            with self.subTest(status=status), self.assertRaises(HTTPException) as exc:
                await self.request(httpx.Response(status, json={"detail": {"code": "DOCUMENT_TIMEOUT"}}))
            self.assertIn(exc.exception.status_code, {502, 503, 504})

    async def test_service_errors_do_not_reflect_internal_details(self):
        with self.assertRaises(HTTPException) as exc:
            await self.request(httpx.Response(422, json={"detail": {"code": "unknown", "message": "SECRET"}}))
        self.assertNotIn("SECRET", exc.exception.detail)

    async def test_oversized_or_non_json_service_response_is_bounded(self):
        for content in [b"x" * (5 * 1024 * 1024 + 1), b"not JSON", b"[]"]:
            with self.subTest(size=len(content)), self.assertRaises(HTTPException) as exc:
                await self.request(httpx.Response(200, content=content))
            self.assertEqual(exc.exception.status_code, 502)
