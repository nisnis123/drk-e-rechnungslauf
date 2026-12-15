"""Provider replies are untrusted even inside the private inference network."""
import json
from unittest import TestCase
from unittest.mock import patch
from core.ai_contract import AIRequest, Candidate
from ocrmypdf import llm


class ReplyTests(TestCase):
    def config(self):
        value = AIRequest(task='route', model='qwen3.5:2b', digest='a' * 64,
            text='Lieferung Verbandkästen für den Sanitätsdienst',
            candidates=[Candidate(id=1, name='Sanitätsdienst', description='Verbandkästen', organization='DRK')])
        return {**value.model_dump(), 'host': 'ollama', 'port': '11434'}

    def reply(self, **changes):
        data = {'budget_id': 1, 'certainty': 'clear', 'evidence': 'Verbandkästen für den Sanitätsdienst', 'reason': 'Passendes Material'}
        return {'done': True, 'done_reason': 'stop', 'message': {'content': json.dumps(data)}, **changes}

    def test_truncated_non_json_unknown_fields_and_target_are_rejected(self):
        tag = {'models': [{'name': 'qwen3.5:2b', 'digest': 'a' * 64, 'size': 1}]}
        for reply in [self.reply(done_reason='length'), self.reply(message={'content': 'Here is JSON: {}'}),
                      self.reply(message={'content': '{"budget_id":999,"certainty":"clear","evidence":"Verbandkästen für den Sanitätsdienst","reason":"Passend"}'}),
                      self.reply(message={'content': '{"execute":"pay"}'})]:
            with self.subTest(reply=reply), patch('ocrmypdf.llm.bounded', side_effect=[tag, reply]):
                self.assertEqual(llm.analyze_in_worker(self.config())['llm_status'], 'error')

    def test_digest_mismatch_before_or_after_inference_abstains(self):
        tag = {'models': [{'name': 'qwen3.5:2b', 'digest': 'a' * 64, 'size': 1}]}
        changed = {'models': [{'name': 'qwen3.5:2b', 'digest': 'b' * 64, 'size': 1}]}
        for replies in [[changed], [tag, self.reply(), changed]]:
            with patch('ocrmypdf.llm.bounded', side_effect=replies):
                self.assertEqual(llm.analyze_in_worker(self.config())['llm_status'], 'error')
        with patch('ocrmypdf.llm.bounded', side_effect=[tag, self.reply(), tag]):
            self.assertEqual(llm.analyze_in_worker(self.config())['llm_status'], 'success')

    def test_legacy_environment_cannot_bypass_admin_configuration(self):
        with patch.dict('os.environ', {'LLM_ENABLED': 'true'}), patch('ocrmypdf.llm.run_job') as job:
            self.assertEqual(llm.analyze('Invoice text')['llm_status'], 'disabled')
            job.assert_not_called()

    def test_extraction_reports_checksum_failure_without_releasing_bank_value(self):
        from core.ai_contract import Extraction
        candidate = 'DE89370400440532013001'
        raw = {field: None for field in Extraction.model_fields}
        raw.update(absender=[], empfaenger=[], posten=[], iban=candidate)
        config = {**self.config(), 'task': 'extract', 'candidates': [], 'text': 'IBAN: ' + candidate}
        tag = {'models': [{'name': 'qwen3.5:2b', 'digest': 'a' * 64, 'size': 1}]}
        response = self.reply(message={'content': json.dumps(raw)})
        with patch('ocrmypdf.llm.bounded', side_effect=[tag, response, tag]):
            result = llm.analyze_in_worker(config)
        self.assertEqual(result['llm_status'], 'success')
        self.assertIsNone(result['structured_data']['iban'])
        self.assertEqual(result['iban_check']['issues'][0]['code'], 'IBAN_CHECKSUM')
        self.assertTrue(result['iban_check']['document_match'])
