"""Preview reuse must preserve validated files and every financial boundary."""

import base64
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_api as fixture
from core.invoice_document import InvoiceDocument
from core.invoice_preview_cache import InvoicePreviewCache, preview_key
from tests.invoice_samples import invoice_data, mock_generated


class InvoiceCreationPerformanceTests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def setUp(self):
        fixture.APIRegressionTests.setUp(self)
        self.cache = InvoicePreviewCache()
        self.enterContext(patch('api.e_invoices_outgoing.invoice_previews', self.cache))

    def preview(self, payload):
        response = self.client.post(
            '/api/v1/outgoing-e-invoices/generate', headers=self.headers(),
            params={'budget_id': payload['budget_id'], 'format': payload['format']},
            json=payload['document'],
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save(self, payload, expected=201):
        response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
        self.assertEqual(response.status_code, expected, response.text)
        return response

    def test_preview_and_save_use_one_worker_job_and_identical_files_in_both_formats(self):
        payload = self.prepare_generated_invoice()

        for format_ in ['xrechnung', 'zugferd']:
            with self.subTest(format=format_), patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated) as worker:
                payload['format'] = format_
                if format_ == 'zugferd':
                    payload['document']['rechnungsnummer'] = self.reserve_number()
                preview = self.preview(payload)
                response = self.save(payload)
                self.assertEqual(worker.call_count, 1)
                with fixture.database.SessionLocal() as db:
                    invoice = db.get(fixture.Invoice, response.json()['id'])
                    self.assertEqual(bytes(invoice.file_blob), base64.b64decode(preview['pdf_base64']))
                    self.assertEqual(bytes(invoice.xml_blob), base64.b64decode(preview['xml_base64']))
                    self.assertEqual(invoice.validation_report['input_sha256'], preview['pruefbericht']['input_sha256'])
                self.save(payload, 409)  # cached files cannot consume a number twice
                self.assertEqual(worker.call_count, 1)

    def test_changed_document_runs_generation_again(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated) as worker:
            self.preview(payload)
            payload['document']['einleitung'] = 'Neue persönliche Anrede'
            self.save(payload)
            self.assertEqual(worker.call_count, 2)

    def test_expired_preview_runs_generation_again(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated) as worker:
            with patch('core.invoice_preview_cache.monotonic', return_value=100):
                self.preview(payload)
            with patch('core.invoice_preview_cache.monotonic', return_value=401):
                self.save(payload)
            self.assertEqual(worker.call_count, 2)

    def test_cached_preview_does_not_bypass_revoked_access_or_changed_issuer(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated) as worker:
            self.preview(payload)
            changed = deepcopy(payload)
            changed['issuer_revision'] += 1
            self.save(changed, 409)
            with fixture.database.SessionLocal() as db:
                db.get(fixture.User, 1).is_active = False
                db.commit()
            self.save(payload, 403)
            self.assertEqual(worker.call_count, 1)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.query(fixture.Invoice).count(), 2)
            self.assertEqual(db.get(fixture.Budget, 1).outgoing_amount, 0)

    def test_cached_files_still_require_matching_hashes_and_report(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated) as worker:
            result = self.preview(payload)
            result['pdf_base64'] = base64.b64encode(b'%PDF-tampered').decode()
            key = preview_key(InvoiceDocument(**payload['document']), payload['format'], None)
            self.cache.put(key, result)
            self.save(payload, 502)
            self.assertEqual(worker.call_count, 1)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.query(fixture.Invoice).count(), 2)


class InvoicePreviewCacheTests(unittest.TestCase):
    def test_format_and_letterhead_payload_and_revision_are_part_of_identity(self):
        doc = InvoiceDocument(**invoice_data())
        letterhead = {'payload': {'layout': 'first'}, 'provenance': {'revision': 1}}
        original = preview_key(doc, 'xrechnung', letterhead)
        self.assertNotEqual(original, preview_key(doc, 'zugferd', letterhead))
        self.assertNotEqual(original, preview_key(doc, 'xrechnung', None))
        self.assertNotEqual(original, preview_key(doc, 'xrechnung', {**letterhead, 'payload': {'layout': 'second'}}))
        self.assertNotEqual(original, preview_key(doc, 'xrechnung', {**letterhead, 'provenance': {'revision': 2}}))

    def test_eviction_expiry_size_limits_and_response_mutations(self):
        cache = InvoicePreviewCache(max_entries=2, max_bytes=100)
        with patch('core.invoice_preview_cache.monotonic', return_value=100):
            result = {'report': {'valid': True}}
            cache.put('a', result)
            result['report']['valid'] = False
            fetched = cache.get('a')
            self.assertTrue(fetched['report']['valid'])
            fetched['report']['valid'] = False
            self.assertTrue(cache.get('a')['report']['valid'])
            cache.put('b', result)
            cache.get('a')
            cache.put('c', result)
            self.assertIsNone(cache.get('b'))
            cache.put('oversized', {'pdf': 'x' * 101})
            self.assertIsNone(cache.get('oversized'))
            cache.put('large', {'pdf': 'x' * 70})
            self.assertIsNone(cache.get('a'))
            self.assertIsNone(cache.get('c'))
            self.assertIsNotNone(cache.get('large'))
        with patch('core.invoice_preview_cache.monotonic', return_value=400):
            self.assertIsNone(cache.get('large'))
