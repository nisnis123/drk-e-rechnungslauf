"""Only synthetic/public example bank data; no network or financial actions."""
import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from core.bank_validation import check_extracted_iban, iban_error, iban_in_document, optional_iban
from core.ai_contract import Extraction, PROMPT_VERSION, checked_extraction

IBAN = 'DE89370400440532013000'
BAD = 'DE89370400440532013001'


def extracted(**changes):
    value = {field: None for field in Extraction.model_fields}
    return {**value, 'absender': [], 'empfaenger': [], 'posten': [], **changes}


class BankTests(TestCase):
    def test_checksum_international_letters_and_german_length(self):
        for value in [IBAN, 'GB82WEST12345698765432', 'FR1420041010050500013M02606', 'NL91ABNA0417164300']:
            self.assertIsNone(iban_error(value))
        for value in [BAD, 'DE00' + IBAN[4:], 'DE01' + IBAN[4:], 'DE99' + IBAN[4:], 'DE8937040044053201300', 'ＤＥ89370400440532013000', IBAN.replace('0', 'O'), 'DE89!3704!0044!0532!0130!00']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                optional_iban(value)
        self.assertIsNone(optional_iban(' \n'))

    def test_document_search_accepts_layout_without_repairing_content(self):
        for source in [IBAN, IBAN.lower(), 'IBAN: DE89 3704\n0044\r\n0532\t0130 00.',
                       'DE89\u00a03704\u202f0044\u200b0532\u00ad0130\u200900', ' '.join(IBAN)]:
            with self.subTest(source=source):
                checked = check_extracted_iban(IBAN, source)
                self.assertEqual(checked['status'], 'valid')
                self.assertTrue(checked['document_match'])
        for source in ['', ' ', BAD, 'X' + IBAN, IBAN + '9', 'ä' + IBAN,
                       'DE89 3704 fremder Text 0044 0532 0130 00', IBAN.replace('0', 'O'),
                       'DE89,3704,0044,0532,0130,00']:
            with self.subTest(source=source):
                self.assertFalse(iban_in_document(IBAN, source))

    def test_checks_report_both_failure_reasons_and_withhold_only_bad_proposal(self):
        result = checked_extraction(extracted(iban=BAD, rechnungsnummer='ABC-1'), 'ABC-1 IBAN ' + BAD)
        self.assertEqual(result['structured_data']['rechnungsnummer'], 'ABC-1')
        self.assertIsNone(result['structured_data']['iban'])
        self.assertEqual(result['iban_check']['candidate'], BAD)
        self.assertTrue(result['iban_check']['document_match'])
        self.assertEqual(result['iban_check']['issues'][0]['code'], 'IBAN_CHECKSUM')
        missing = checked_extraction(extracted(iban=BAD), 'Keine Bankdaten')
        self.assertEqual({i['code'] for i in missing['iban_check']['issues']}, {'IBAN_CHECKSUM', 'IBAN_NOT_IN_DOCUMENT'})
        absent = checked_extraction(extracted(iban=IBAN), 'Keine Bankdaten')
        self.assertIsNone(absent['structured_data']['iban'])
        self.assertTrue(absent['iban_check']['checksum_valid'])
        self.assertFalse(absent['iban_check']['document_match'])

    def test_other_hallucinated_fields_do_not_hide_bank_error(self):
        result = checked_extraction(extracted(iban=BAD, gesamtbetrag='999.00'), '100 EUR ' + BAD)
        self.assertIsNone(result['structured_data']['gesamtbetrag'])
        self.assertEqual(result['iban_check']['issues'][0]['code'], 'IBAN_CHECKSUM')

    def test_visible_partial_iban_reports_format_instead_of_a_false_source_error(self):
        result = checked_extraction(extracted(iban='DE89 3704'), 'IBAN: DE89 3704\n0044 0532 0130 00')
        self.assertIsNone(result['structured_data']['iban'])
        self.assertTrue(result['iban_check']['document_match'])
        self.assertEqual([i['code'] for i in result['iban_check']['issues']], ['IBAN_FORMAT'])

    def test_backend_rechecks_worker_claims_against_original_text(self):
        from core.local_ai import extract
        config = SimpleNamespace(organization={'local_ai': {'extraction_enabled': True, 'digest': 'a' * 64}})
        for candidate, source in [(BAD, BAD), (IBAN, 'No IBAN here')]:
            worker = {'llm_status': 'success', 'model': 'qwen3.5:2b', 'digest': 'a' * 64,
                'prompt_version': PROMPT_VERSION, 'structured_data': extracted(iban=candidate),
                'iban_check': {'candidate': candidate, 'status': 'valid', 'issues': []}}
            with patch('core.local_ai.request', new=AsyncMock(return_value=worker)):
                result = asyncio.run(extract(source, config))
            self.assertEqual(result['iban_check']['status'], 'invalid')
            self.assertIsNone(result['structured_data']['iban'])
        with patch('core.local_ai.request', new=AsyncMock(return_value={**worker, 'iban_check': None})):
            self.assertEqual(asyncio.run(extract(source, config))['llm_status'], 'error')

    def test_server_normalization_does_not_convert_unicode_lookalikes(self):
        self.assertEqual(optional_iban('de89 3704\n0044\u00a00532\u202f0130 00'), IBAN)
        for value in ['GB82WEſT12345698765432', 'FR1420041010050500013M0260ß']:
            self.assertIsNotNone(iban_error(value))
