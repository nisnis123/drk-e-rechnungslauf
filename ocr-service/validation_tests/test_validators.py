"""Real offline validators, using separately fetched digest-pinned test fixtures."""
from decimal import Decimal
import io
from pathlib import Path
import unittest

from lxml import etree
import pikepdf

from core.document_jobs import run_job

FIXTURES = Path("/fixtures")


class OfficialValidationTests(unittest.TestCase):
    def validate(self, name):
        return run_job((FIXTURES / name).read_bytes(), mode="validate", timeout=75)

    def test_current_official_xrechnung_ubl_and_cii(self):
        for name in ["kosit-01.01a-INVOICE_ubl.xml", "kosit-01.01a-INVOICE_uncefact.xml"]:
            with self.subTest(name=name):
                report = self.validate(name)
                self.assertEqual(report["status"], "gueltig", report["issues"])
                self.assertEqual(report["engine"], "KoSIT")
                self.assertEqual(len(report["report_sha256"]), 64)
                self.assertEqual(len(report["validator_manifest_sha256"]), 64)

    def test_wrong_payable_amount_is_rejected_by_business_rules(self):
        xml = etree.fromstring((FIXTURES / "kosit-01.01a-INVOICE_ubl.xml").read_bytes())
        amount = xml.find(".//{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}PayableAmount")
        amount.text = str(Decimal(amount.text) + 1)
        report = run_job(etree.tostring(xml), mode="validate", timeout=75)
        self.assertEqual(report["status"], "ungueltig")
        self.assertTrue(any(i["severity"] == "error" for i in report["issues"]))

    def test_older_xrechnung_is_explicitly_unsupported(self):
        self.assertEqual(self.validate("01.01a-INVOICE_ubl.xml")["status"], "nicht_unterstuetzt")

    def test_facturx_basic_does_not_fail_optional_xrechnung_notices(self):
        report = self.validate("validV2Basic.xml")
        self.assertEqual(report["status"], "gueltig", report["issues"])
        self.assertEqual(report["engine"], "Mustang")
        self.assertIsNone(report["pdfa_valid"])

    def test_full_hybrid_pdf_requires_passing_pdfa_and_xml(self):
        report = self.validate("zugferd_2p1_EXTENDED_PDFA-3A.pdf")
        self.assertEqual(report["status"], "gueltig", report["issues"])
        self.assertTrue(report["pdfa_valid"])
        self.assertTrue(report["xml_valid"])
        self.assertEqual(report["pdfa_flavour"], "3a")

    def test_broken_pdf_carrier_cannot_pass_with_unchanged_invoice_xml(self):
        source = FIXTURES / "zugferd_2p1_EXTENDED_PDFA-3A.pdf"
        with pikepdf.Pdf.open(source) as pdf:
            del pdf.Root["/Metadata"]
            output = io.BytesIO()
            pdf.save(output)
        report = run_job(output.getvalue(), mode="validate", timeout=75)
        self.assertNotEqual(report["status"], "gueltig")
        self.assertFalse(report.get("pdfa_valid"))

    def test_basicwl_is_a_partial_profile_even_when_technically_valid(self):
        report = self.validate("validAvoir_FR_type380_BASICWL.pdf")
        self.assertEqual(report["status"], "gueltig", report["issues"])
        self.assertTrue(report["partial_profile"])
