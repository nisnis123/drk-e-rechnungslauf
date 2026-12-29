"""Real offline validators, using separately fetched digest-pinned test fixtures."""
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import unittest
import zipfile

from lxml import etree
import pikepdf

from core.document_jobs import run_job

FIXTURES = Path("/fixtures")


class OfficialValidationTests(unittest.TestCase):
    def validate(self, name):
        return run_job((FIXTURES / name).read_bytes(), mode="validate", timeout=75)

    def test_installed_mustang_matches_pinned_upstream_and_rebuild(self):
        root = Path("/opt/validation")
        manifest = json.loads((root / "manifest.json").read_bytes())
        vendor, = (a for a in manifest["artifacts"] if a["name"] == "mustang-validator")
        rebuild = json.loads((root / "mustang/dependency-rebuild.json").read_bytes())
        jar = root / vendor['path']
        self.assertEqual(rebuild['vendor_sha256'], vendor['sha256'])
        self.assertEqual(rebuild['installed_sha256'], hashlib.sha256(jar.read_bytes()).hexdigest())
        self.assertEqual({a["name"] for a in rebuild["replacements"]}, {"assertj-core", "byte-buddy"})
        with zipfile.ZipFile(jar) as archive:
            for name in ('Mustang-CLI', 'validator', 'library'):
                self.assertIn(b'version=2.27.0', archive.read(
                    f"META-INF/maven/org.mustangproject/{name}/pom.properties").splitlines())
            for name in ("jackson-core", "jackson-databind"):
                self.assertIn(b'version=2.23.0', archive.read(
                    f"META-INF/maven/com.fasterxml.jackson.core/{name}/pom.properties").splitlines())
            for item in rebuild["replacements"]:
                self.assertIn(f"version={item['version']}".encode(), archive.read(
                    item['metadata'] + "pom.properties").splitlines())
            self.assertIn("xslt/ZF_260/FACTUR-X_EN16931.xslt", archive.namelist())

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

    def test_mustang_rejects_incorrect_facturx_amount_despite_optional_notices(self):
        xml = etree.fromstring((FIXTURES / "validV2Basic.xml").read_bytes())
        amount = xml.find(".//{*}DuePayableAmount")
        amount.text = str(Decimal(amount.text) + Decimal("0.01"))
        report = run_job(etree.tostring(xml), mode="validate", timeout=75)
        self.assertEqual(report["engine"], "Mustang")
        self.assertEqual(report["status"], "ungueltig")
        self.assertFalse(report["xml_valid"])
        self.assertIsNone(report["pdfa_valid"])
        self.assertIn("BR-CO-16", {i["code"] for i in report["issues"] if i["severity"] == "error"})

    def test_older_xrechnung_is_explicitly_unsupported(self):
        self.assertEqual(self.validate("01.01a-INVOICE_ubl.xml")["status"], "nicht_unterstuetzt")

    def test_facturx_basic_does_not_fail_optional_xrechnung_notices(self):
        report = self.validate("validV2Basic.xml")
        self.assertEqual(report["status"], "gueltig", report["issues"])
        self.assertEqual(report["engine"], "Mustang")
        self.assertEqual(report["engine_version"], "2.27.0 + dependency rebuild 1")
        self.assertEqual(report["rules_version"], "ZUGFeRD 2.6 / Factur-X 1.10")
        self.assertEqual(report["validator_manifest_sha256"],
                         hashlib.sha256(Path("/opt/validation/manifest.json").read_bytes()).hexdigest())
        self.assertIsNone(report["pdfa_valid"])

    def test_full_hybrid_pdf_requires_passing_pdfa_and_xml(self):
        report = self.validate("zugferd_2p1_EXTENDED_PDFA-3A.pdf")
        self.assertEqual(report["status"], "gueltig", report["issues"])
        self.assertTrue(report["pdfa_valid"])
        self.assertTrue(report["xml_valid"])
        self.assertEqual(report["pdfa_flavour"], "3a")

    def test_font_and_link_defects_keep_the_xml_result_but_fail_pdfa(self):
        source = FIXTURES / "zugferd_2p1_EXTENDED_PDFA-3A.pdf"
        for defect in ("PDF_A_FONT_NOT_EMBEDDED", "PDF_A_LINK_FLAGS_MISSING"):
            with self.subTest(defect=defect), pikepdf.Pdf.open(source) as pdf:
                if defect == "PDF_A_FONT_NOT_EMBEDDED":
                    for obj in pdf.objects:
                        if isinstance(obj, pikepdf.Dictionary):
                            for stream in ("/FontFile", "/FontFile2", "/FontFile3"):
                                if stream in obj:
                                    del obj[stream]
                else:
                    pdf.pages[0].Annots = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
                        Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link,
                        Rect=[0, 0, 1, 1], Border=[0, 0, 0]))])
                output = io.BytesIO()
                pdf.save(output)
                report = run_job(output.getvalue(), mode="validate", timeout=75)
                self.assertEqual(report["status"], "ungueltig")
                self.assertTrue(report["xml_valid"])
                self.assertFalse(report["pdfa_valid"])
                self.assertEqual(report["pdfa_flavour"], "3a")
                self.assertEqual([i['code'] for i in report['issues'] if i['severity'] == 'error'], [defect])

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
