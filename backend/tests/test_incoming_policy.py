"""Capture requirements apply to all write paths and immutable process versions."""
import time
from unittest import TestCase
from unittest.mock import patch
from fastapi import HTTPException
from core.ai_contract import PROMPT_VERSION
from invoice_fixture_ids import invoice_fixture_id
import database
import test_api
from core.browser_sessions import get_configuration
from models.invoice import Invoice
from models.budget import Budget
from models.identity import UserIdentity
from models.process import ProcessVersion
from processes import store

IBAN = 'DE89370400440532013000'


def publish(db, fields, editor=3):
    version = store.create_draft(db, editor)
    store.save_draft(db, version, {**version.document, 'incoming_required_fields': fields}, editor)
    identity = db.query(UserIdentity).filter_by(user_id=editor).first()
    store.activate(db, version, identity, int(time.time()))
    db.commit()
    return version.id


class IntakePolicyTests(TestCase):
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    setUp = test_api.APIRegressionTests.setUp

    def create(self, **changes):
        return self.client.post('/api/v1/invoices/', headers=self.headers(), json={
            'invoice_number': 'POLICY-1', 'description': 'Synthetic intake', 'amount': '100.00',
            'currency': 'EUR', 'budget_id': 1, 'is_outgoing': False, **changes})

    def test_required_fields_cannot_be_bypassed_by_generic_api_and_fail_atomically(self):
        with database.SessionLocal() as db:
            publish(db, ['iban', 'supplier_name', 'invoice_date', 'due_date', 'payment_amount', 'notes'])
        result = self.create()
        self.assertEqual(result.status_code, 422, result.text)
        self.assertEqual(set(result.json()['detail']['field_errors']), {'iban', 'supplier_name', 'invoice_date', 'due_date', 'payment_amount', 'notes'})
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
        saved = self.create(iban='de89 3704\n0044 0532 0130 00', supplier_name='Synthetic', invoice_date='2026-10-22', due_date='2026-11-01', payment_amount='0', notes='Checked')
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertEqual(saved.json()['iban'], IBAN)
        path = '/api/v1/invoices/' + str(saved.json()['id'])
        response = self.client.put(path, headers={**self.headers(), 'If-Match': '1'}, json={'iban': None})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn('iban', response.json()['detail']['field_errors'])

    def test_invalid_optional_iban_is_rejected_without_changing_budget(self):
        for value in [IBAN[:-1] + '1', 'DE123', 'GB82WEſT12345698765432']:
            self.assertEqual(self.create(iban=value).status_code, 422)
        saved = self.create(iban='  ')
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertIsNone(saved.json()['iban'])

    def test_draft_is_inactive_and_existing_invoice_keeps_old_policy(self):
        saved = self.create()
        self.assertEqual(saved.status_code, 201, saved.text)
        invoice_id = saved.json()['id']
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            store.save_draft(db, draft, {**draft.document, 'incoming_required_fields': ['iban']}, 3)
            db.commit()
            draft_id = draft.id
        self.assertNotIn('iban', self.client.get('/api/v1/incoming-e-invoices/requirements', headers=self.headers()).json()['required_fields'])
        with database.SessionLocal() as db:
            store.activate(db, db.get(ProcessVersion, draft_id), db.query(UserIdentity).filter_by(user_id=3).one(), int(time.time()))
            db.commit()
        current = self.client.get('/api/v1/incoming-e-invoices/requirements', headers=self.headers()).json()
        old = self.client.get(f'/api/v1/incoming-e-invoices/requirements?invoice_id={invoice_id}', headers=self.headers()).json()
        self.assertIn('iban', current['required_fields'])
        self.assertNotIn('iban', old['required_fields'])
        self.assertNotEqual(old['version_id'], current['version_id'])
        self.assertEqual(self.create(invoice_number='NEW-POLICY').status_code, 422)
        self.assertEqual(self.client.put(f'/api/v1/invoices/{invoice_id}', headers=self.headers(), json={'notes': 'Existing capture rules remain'}).status_code, 200)

    @patch('core.local_ai.document_request')
    def test_pdf_extraction_availability_requires_enabled_and_verified_local_model(self, request):
        path = '/api/v1/ocr/availability'
        digest = 'a' * 64
        self.assertEqual(self.client.get(path).status_code, 401)

        def configure(**settings):
            with database.SessionLocal() as db:
                config = get_configuration(db)
                config.organization = {**(config.organization or {}), 'local_ai': settings}
                db.commit()

        def check(expected):
            response = self.client.get(path, headers=self.headers())
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {'available': expected})

        for settings in [{}, {'assignment_enabled': True, 'digest': digest}, {'extraction_enabled': True}]:
            configure(**settings)
            check(False)
        request.assert_not_awaited()
        configure(extraction_enabled=True, digest=digest)
        model = {'model': 'qwen3.5:2b', 'digest': digest}
        status = {'llm_status': 'success', 'models': [model], 'prompt_version': PROMPT_VERSION}
        request.return_value = status
        check(True)
        self.assertEqual(request.await_args.args, ('/status',))
        self.assertEqual(request.await_args.kwargs['json'], {})
        for changes in [{'models': []}, {'models': [None]}, {'models': [{**model, 'digest': 'b' * 64}]},
                        {'llm_status': 'error'}, {'prompt_version': 'wrong'}]:
            request.return_value = {**status, **changes}
            check(False)
        request.side_effect = HTTPException(503)
        check(False)

    def test_requirements_endpoint_does_not_disclose_foreign_invoice(self):
        response = self.client.get(f'/api/v1/incoming-e-invoices/requirements?invoice_id={invoice_fixture_id(2)}', headers=self.headers())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get('/api/v1/incoming-e-invoices/requirements').status_code, 401)

    def test_previous_signature_shape_remains_verifiable(self):
        with database.SessionLocal() as db:
            old = db.query(ProcessVersion).one()
            self.assertNotIn('incoming_required_fields', old.document)
            self.assertIs(store.require_verified(db, old), old)
            original = old.attestation['document_sha256']
            publish(db, ['iban'])
            self.assertEqual(store.require_verified(db, old).attestation['document_sha256'], original)
