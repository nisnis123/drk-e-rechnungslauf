"""A process exit code or extracted XML must never manufacture conformance."""
import unittest
import base64
from contextlib import chdir
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from core.document_validation import kosit_report, mustang_report, validate_document
from test_document_processing import ubl


def kosit(*, accept=True, valid=True, steps=True):
    return f'''<rep:report xmlns:rep="http://www.xoev.de/de/validator/varl/1" valid="{str(valid).lower()}">
      <rep:scenarioMatched>{'<rep:validationStepResult id="val-xsd" valid="true"/><rep:validationStepResult id="val-sch.1" valid="true"/>' if steps else ''}</rep:scenarioMatched>
      <rep:assessment><rep:{'accept' if accept else 'reject'}/></rep:assessment></rep:report>'''.encode()


def mustang(*, pdf=True, pdf_valid=True, flavour="3b", rules=12, exception=False):
    failures = 0 if pdf_valid else 1
    part = f'''<pdf><report><jobs><job>
      <validationReport jobEndStatus="normal" profileName="PDF/A-{flavour} validation profile"
                        isCompliant="{str(pdf_valid).lower()}">
        <details passedRules="150" passedChecks="200" failedRules="{failures}" failedChecks="{failures}"></details>
      </validationReport></job></jobs>
      <batchSummary totalJobs="1" failedToParse="0" encrypted="0" outOfMemory="0" veraExceptions="0">
        <validationReports compliant="{1-failures}" nonCompliant="{failures}" failedJobs="0">1</validationReports>
      </batchSummary></report><summary status="{'valid' if pdf_valid else 'invalid'}"/></pdf>''' if pdf else ""
    return f'''<validation>{part}<xml><info><validator version="2.27.0"/><rules><fired>{rules}</fired></rules></info>
      <summary status="valid"/></xml>
      <messages>{'<exception>failed</exception>' if exception else ''}</messages><summary status="valid"/></validation>'''.encode()


def missing_hybrid_metadata(*, extra_exception=False):
    return f'''<validation><pdf><messages>
      <error type="17">Invalid XMP Metadata not found</error><error type="23">Not a PDF/A-3</error>
      </messages><summary status="invalid"/></pdf><messages>
      <exception type="17">XML could not be extracted</exception>
      {'<exception type="99">Internal validator failure</exception>' if extra_exception else ''}
      </messages><summary status="invalid"/></validation>'''.encode()


class ValidationReportTests(unittest.TestCase):
    def test_kosit_needs_acceptance_schema_schematron_and_success(self):
        self.assertEqual(kosit_report(kosit(), 0)["status"], "gueltig")
        for data, returncode in [(kosit(accept=False), 0), (kosit(valid=False), 0), (kosit(steps=False), 0), (kosit(), 1)]:
            self.assertNotEqual(kosit_report(data, returncode)["status"], "gueltig")

    def test_unmatched_profile_is_not_certified(self):
        report = b'<rep:report xmlns:rep="http://www.xoev.de/de/validator/varl/1" valid="true"><rep:scenarioNotMatched/></rep:report>'
        self.assertEqual(kosit_report(report, 0)["status"], "nicht_unterstuetzt")

    def test_mustang_requires_pdf_and_xml_even_if_exit_and_summary_are_valid(self):
        self.assertEqual(mustang_report(mustang(), 0, pdf=True)["status"], "gueltig")
        for data in [mustang(pdf=False), mustang(pdf_valid=False), mustang(flavour="1b"), mustang(rules=0)]:
            self.assertNotEqual(mustang_report(data, 0, pdf=True)["status"], "gueltig")
        self.assertNotEqual(mustang_report(mustang(), 1, pdf=True)["status"], "gueltig")

    def test_runtime_exception_is_a_failed_check(self):
        self.assertEqual(mustang_report(mustang(exception=True), 0, pdf=True)["status"], "fehler")

    def test_known_pdf_packaging_exception_is_a_document_failure_only_with_corroboration(self):
        result = mustang_report(missing_hybrid_metadata(), 1, pdf=True)
        self.assertEqual(result['status'], 'ungueltig')
        self.assertFalse(result['xml_valid'])
        self.assertFalse(result['pdfa_valid'])
        self.assertTrue({'PDF_XML_EMBEDDING_INVALID', 'PDF_A_XMP_MISSING', 'PDF_A_NOT_LEVEL_3'} <=
                        {item['code'] for item in result['issues']})
        for data, code, pdf in [(missing_hybrid_metadata(extra_exception=True), 1, True),
                                 (missing_hybrid_metadata(), -9, True),
                                 (missing_hybrid_metadata(), 1, False),
                                 (missing_hybrid_metadata().replace(b'type="23"', b'type="24"').replace(b'type="17">Invalid', b'type="18">Invalid'), 1, True)]:
            self.assertEqual(mustang_report(data, code, pdf=pdf)['status'], 'fehler')

    def test_validator_reports_cannot_expand_entities(self):
        report = b'<!DOCTYPE validation [<!ENTITY x SYSTEM "file:///etc/passwd">]><validation>&x;</validation>'
        with self.assertRaises(ValueError):
            mustang_report(report, 0, pdf=True)

    def test_pdf_diagnostic_text_cannot_fake_a_passing_verapdf_result(self):
        text = b'ValidationResult [flavour=3b, totalAssertions=123, assertions=[], isCompliant=true]'
        report = mustang().replace(b'<report>', text + b'<untrusted>').replace(b'</report>', b'</untrusted>')
        self.assertFalse(mustang_report(report, 0, pdf=True)["pdfa_valid"])

    def test_verapdf_needs_consistent_summary_counts_and_a_completed_job(self):
        for before, after in [
            (b'jobEndStatus="normal"', b'jobEndStatus="failed"'),
            (b'passedChecks="200"', b'passedChecks="0"'),
            (b'passedRules="150"', b'passedRules="0"'),
            (b'failedChecks="0"', b'failedChecks="1"'),
            (b'failedRules="0"', b'failedRules="1"'),
            (b'failedJobs="0"', b'failedJobs="1"'),
            (b'totalJobs="1"', b'totalJobs="2"'),
            (b'veraExceptions="0"', b'veraExceptions="1"'),
            (b'nonCompliant="0"', b'nonCompliant="1"'),
            (b'</details>', b'<rule status="failed"/></details>'),
            (b'</jobs>', b'<job/></jobs>'),
            (b'</report>', b'</report><report/>'),
            (b'<summary status="valid"/></pdf>', b'<summary status="invalid"/></pdf>'),
        ]:
            with self.subTest(field=before):
                self.assertIn(before, mustang())
                result = mustang_report(mustang().replace(before, after), 0, pdf=True)
                self.assertFalse(result['pdfa_valid'])
                self.assertEqual(result['status'], 'ungueltig')
                self.assertEqual(result['issues'][0]['code'], 'PDF_A_NOT_CONFIRMED')

    def test_duplicate_sections_are_not_mixed_into_a_success(self):
        for extra in (b'<pdf/>', b'<xml/>', b'<summary status="invalid"/>'):
            with self.subTest(section=extra), self.assertRaises(ValueError):
                mustang_report(mustang().replace(b'</validation>', extra + b'</validation>'), 0, pdf=True)

    def test_plain_xml_does_not_invent_pdfa_status(self):
        report = mustang_report(mustang(pdf=False), 0, pdf=False)
        self.assertEqual(report["status"], "gueltig")
        self.assertIsNone(report["pdfa_valid"])

    def test_optional_other_profile_notices_are_not_errors(self):
        report = mustang(pdf=False).replace(b"<messages>", b'<messages><notice type="27">Optional XRechnung rule</notice>')
        parsed = mustang_report(report, 0, pdf=False)
        self.assertEqual(parsed["status"], "gueltig")
        self.assertEqual(parsed["issues"][0]["severity"], "information")

    def test_pdfa_failures_are_explained_even_when_mustang_overall_passes(self):
        # Even with a valid XML and exit code 0 the structured checks are decisive.
        data = mustang(pdf_valid=False).replace(b'</details>', b'''
            <rule status="failed"><check status="failed">
            <errorMessage>The font program is not embedded</errorMessage></check>
            <check status="failed"><errorMessage>A dictionary of Link annotation does not contain F key</errorMessage>
            </check></rule></details>''')
        result = mustang_report(data, 0, pdf=True)
        self.assertEqual(result['status'], 'ungueltig')
        self.assertTrue(result['xml_valid'])
        self.assertFalse(result['pdfa_valid'])
        self.assertEqual(result['pdfa_flavour'], '3b')
        self.assertEqual({i['code'] for i in result['issues']},
                         {'PDF_A_FONT_NOT_EMBEDDED', 'PDF_A_LINK_FLAGS_MISSING'})

    def test_unknown_pdfa_failures_and_missing_proof_never_pass_silently(self):
        self.assertEqual(mustang_report(mustang(pdf_valid=False), 0, pdf=True)['issues'][0]['code'],
                         'PDF_A_NONCOMPLIANT')
        for data in [mustang(pdf=False), mustang(flavour='1b'),
                     mustang().replace(b'isCompliant="true"', b'isCompliant="false"')]:
            result = mustang_report(data, 0, pdf=True)
            self.assertEqual(result['status'], 'ungueltig')
            self.assertEqual(result['issues'][0]['code'], 'PDF_A_NOT_CONFIRMED')

    def test_xml_badge_requires_executed_rules_and_no_xml_errors(self):
        for data in [mustang(rules=0), mustang().replace(b'<xml>',
                     b'<xml><messages><error>XML rule failed</error></messages>')]:
            result = mustang_report(data, 0, pdf=True)
            self.assertFalse(result['xml_valid'])
            self.assertEqual(result['status'], 'ungueltig')


class EmbeddedXMLValidationTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(chdir(folder))
        root = folder / 'validators'
        root.mkdir()
        (root / 'manifest.json').write_text(
            '{"artifacts":[{"name":"mustang-validator","version":"2.27.0","rebuild":1,'
            '"rules_version":"ZUGFeRD 2.6 / Factur-X 1.10"}]}')
        self.enterContext(patch('core.document_validation.ROOT', root))
        self.xml = b'<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"/>'
        self.pdf = b'%PDF-1.7 synthetic document'
        self.extracted = {'_xml_base64': base64.b64encode(self.xml).decode(),
                          'xml_sha256': hashlib.sha256(self.xml).hexdigest()}
        self.enterContext(patch('core.document_validation.extract_pdf', return_value=self.extracted))

    def run_validator(self, reports):
        def run(command, **options):
            raw = reports.pop(0)
            if '-s' in command:
                Path('invoice-report.xml').write_bytes(raw)
            else:
                options['stdout'].write(raw)
            return SimpleNamespace(returncode=0)
        return self.enterContext(patch('core.document_validation.subprocess.run', side_effect=run))

    def test_separate_xml_pass_keeps_pdf_invalid_and_both_reports_bound_to_their_sources(self):
        hybrid, xml_report = missing_hybrid_metadata(), mustang(pdf=False)
        runner = self.run_validator([hybrid, xml_report])
        report = validate_document(self.pdf)
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(report['status'], 'ungueltig')
        self.assertTrue(report['xml_valid'])
        self.assertFalse(report['pdfa_valid'])
        self.assertEqual(report['input_sha256'], hashlib.sha256(self.pdf).hexdigest())
        self.assertEqual(report['report_sha256'], hashlib.sha256(hybrid).hexdigest())
        embedded = report['embedded_xml_report']
        self.assertEqual(embedded['status'], 'gueltig')
        self.assertEqual(embedded['scope'], 'xml')
        self.assertEqual(embedded['input_sha256'], hashlib.sha256(self.xml).hexdigest())
        self.assertEqual(embedded['report_sha256'], hashlib.sha256(xml_report).hexdigest())
        self.assertEqual(embedded['validator_manifest_sha256'], report['validator_manifest_sha256'])
        self.assertIn('XML_VALIDATED_SEPARATELY', {item['code'] for item in report['issues']})

    def test_separate_xml_rejection_does_not_manufacture_an_xml_success(self):
        invalid = mustang(pdf=False).replace(b'<xml>', b'<xml><messages><error>XML rule failed</error></messages>')
        self.run_validator([missing_hybrid_metadata(), invalid])
        report = validate_document(self.pdf)
        self.assertEqual(report['status'], 'ungueltig')
        self.assertFalse(report['xml_valid'])
        self.assertEqual(report['embedded_xml_report']['status'], 'ungueltig')

    def test_embedded_ubl_uses_its_own_kosit_validator(self):
        self.xml = ubl()
        self.extracted.update(_xml_base64=base64.b64encode(self.xml).decode(),
                              xml_sha256=hashlib.sha256(self.xml).hexdigest())
        self.run_validator([missing_hybrid_metadata(), kosit()])
        report = validate_document(self.pdf)
        self.assertEqual(report['status'], 'ungueltig')
        self.assertTrue(report['xml_valid'])
        self.assertEqual(report['embedded_xml_report']['engine'], 'KoSIT')

    def test_independent_xml_runtime_failure_stays_a_failed_check(self):
        self.run_validator([missing_hybrid_metadata(), mustang(pdf=False, exception=True)])
        report = validate_document(self.pdf)
        self.assertEqual(report['status'], 'fehler')
        self.assertFalse(report['xml_valid'])

    def test_unknown_hybrid_exception_never_triggers_the_fallback(self):
        runner = self.run_validator([missing_hybrid_metadata(extra_exception=True)])
        report = validate_document(self.pdf)
        self.assertEqual(report['status'], 'fehler')
        self.assertEqual(runner.call_count, 1)
        self.assertNotIn('embedded_xml_report', report)

    def test_missing_or_malformed_validator_output_remains_a_service_failure(self):
        for output in [b'', b'<not-an-xml-report']:
            with self.subTest(output=output):
                runner = self.run_validator([output])
                report = validate_document(self.pdf)
                self.assertEqual(report['status'], 'fehler')
                self.assertEqual(runner.call_count, 1)

    def test_validator_version_must_match_installed_manifest(self):
        self.run_validator([mustang().replace(b'2.27.0', b'2.26.0')])
        report = validate_document(self.pdf)
        self.assertEqual(report['status'], 'fehler')
        self.assertEqual(report['issues'][0]['code'], 'VALIDATOR_UNAVAILABLE')

    def test_valid_hybrid_pdf_does_not_repeat_xml_validation(self):
        runner = self.run_validator([mustang()])
        self.assertEqual(validate_document(self.pdf)['status'], 'gueltig')
        self.assertEqual(runner.call_count, 1)

    def test_extraction_hash_mismatch_stays_a_service_failure(self):
        self.extracted['xml_sha256'] = '0' * 64
        runner = self.run_validator([missing_hybrid_metadata()])
        self.assertEqual(validate_document(self.pdf)['status'], 'fehler')
        self.assertEqual(runner.call_count, 1)
