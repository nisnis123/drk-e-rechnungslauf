"""Synthetic BT-20, BT-153, BT-154 and BT-155 examples in both syntaxes."""
import unittest

from lxml import etree

from core.duplicate_lines import line_keys
from core.einvoice_extract import extract_pdf, extract_xml
from core.invoice_document import InvoiceDocument
from core.invoice_discounts import with_discounts
from core.invoice_xml import NS, cii, node, ubl
from schema.e_invoice import RechnungsMetadaten
from tests.invoice_samples import invoice_data
from test_document_processing import pdf_with_xml


class IncomingDiscountTests(unittest.TestCase):
    def test_payment_and_partial_basis_allow_padding_but_no_subcent_rounding(self):
        def tiers(amount, basis):
            return with_discounts(dict(zahlbetrag=amount, waehrung='EUR',
                zahlungsbedingung_text=f'#SKONTO#TAGE=5#PROZENT=2.00#BASISBETRAG={basis}#')).get('skontostaffeln')
        self.assertEqual(tiers('100.0000', '50.0000')[0]['zahlbetrag'], '99.00')
        self.assertNotIn('zahlbetrag', tiers('100.0001', '50.00')[0])
        self.assertIsNone(tiers('100.00', '50.0001'))

    def test_hybrid_and_ubl_keep_the_full_amount_and_show_the_product(self):
        terms = "Bitte Belegnummer angeben.\n#SKONTO#TAGE=14#PROZENT=2.00#BASISBETRAG=25.25#"
        doc = InvoiceDocument(**invoice_data(zahlungsbedingung_text=terms, vorausgezahlt="20"))
        for syntax in (cii, ubl):
            with self.subTest(syntax=syntax.__name__):
                root = etree.fromstring(syntax(doc))
                if syntax == cii:
                    product = root.find(".//ram:SpecifiedTradeProduct", NS)
                    node(product, "ram:SellerAssignedID", "00042")
                    product.find("ram:Name", NS).text = "00042"
                    node(product, "ram:Description", "Verpackung & Versand")
                    result = extract_pdf(pdf_with_xml(etree.tostring(root)))
                else:
                    product = root.find(".//cac:Item", NS)
                    node(node(product, "cac:SellersItemIdentification"), "cbc:ID", "00042")
                    product.find("cbc:Name", NS).text = "00042"
                    node(product, "cbc:Description", "Verpackung & Versand")
                    result = extract_xml(etree.tostring(root))
                meta = result["metadaten"]
                self.assertEqual(meta["zahlungsbedingung_text"], terms)
                self.assertEqual(meta["zahlbetrag"], "99.00")
                self.assertEqual(meta["faelligkeitsdatum"], "2026-11-03")
                self.assertEqual(meta["skonto_prozent"], "2.00")
                self.assertEqual(meta["skonto_tage"], 14)
                self.assertEqual(meta["skontostaffeln"], [
                    dict(tage=14, prozent="2.00", basisbetrag="25.25", frist="2026-11-03",
                         abzug="0.51", zahlbetrag="98.49")])
                line = meta["posten"][0]
                self.assertEqual(line["beschreibung"], "Verpackung & Versand")
                self.assertEqual(line["artikelnummer"], "00042")
                self.assertEqual(line["artikelname"], "00042")
                old = {**line, "beschreibung": line["artikelname"]}
                del old["artikelname"]
                self.assertEqual(line_keys(meta), line_keys({"posten": [old]}))
                parsed = RechnungsMetadaten.model_validate(meta)
                self.assertEqual(parsed.skontostaffeln[0].zahlbetrag, "98.49")
                self.assertEqual(parsed.posten[0].artikelnummer, "00042")

    def test_multiple_terms_are_alternatives_based_on_the_payable_amount(self):
        doc = InvoiceDocument(**invoice_data(skonto_prozent="3", skonto_tage=5, vorausgezahlt="19"))
        for syntax in (cii, ubl):
            with self.subTest(syntax=syntax.__name__):
                root = etree.fromstring(syntax(doc))
                if syntax == cii:
                    parent = root.find(".//ram:ApplicableHeaderTradeSettlement", NS)
                    terms = node(parent, "ram:SpecifiedTradePaymentTerms")
                    tag = "ram:Description"
                else:
                    terms = node(root, "cac:PaymentTerms")
                    tag = "cbc:Note"
                node(terms, tag, "#SKONTO#TAGE=10#PROZENT=1.50#\n")
                meta = extract_xml(etree.tostring(root))["metadaten"]
                self.assertEqual([x["zahlbetrag"] for x in meta["skontostaffeln"]], ["97.00", "98.50"])
                self.assertIsNone(meta.get("skonto_prozent"))
                self.assertIsNone(meta.get("skonto_tage"))

    def test_no_guessing_from_free_text_or_invalid_terms(self):
        for terms in ("2 % innerhalb von 10 Tagen", "#SKONTO#TAGE=7#PROZENT=102.00#",
                      "#SKONTO#TAGE=0#PROZENT=2.00#", "#SKONTO#TAGE=14#PROZENT=2.00#BASISBETRAG=oops#",
                      "Beispiel #SKONTO#TAGE=10#PROZENT=1.00#", "#SKONTO#TAGE=10#PROZENT=1.00# Rest"):
            doc = InvoiceDocument(**invoice_data(zahlungsbedingung_text=terms))
            meta = extract_xml(ubl(doc))["metadaten"]
            self.assertEqual(meta["zahlungsbedingung_text"], terms)
            self.assertFalse(meta.get("skontostaffeln"))
            self.assertIsNone(meta.get("skonto_prozent"))

    def test_no_reduced_total_for_missing_or_inconsistent_source_amounts(self):
        doc = InvoiceDocument(**invoice_data(zahlungsbedingung_text="#SKONTO#TAGE=5#PROZENT=1.00#BASISBETRAG=120.00#"))
        root = etree.fromstring(ubl(doc))
        for payable in ("119.00", "0.00", None):
            root.find(".//cbc:PayableAmount", NS).text = payable
            meta = extract_xml(etree.tostring(root))["metadaten"]
            self.assertIsNone(meta["skontostaffeln"][0].get("zahlbetrag"))
