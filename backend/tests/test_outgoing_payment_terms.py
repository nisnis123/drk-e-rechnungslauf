"""Minimum outgoing payment deadline at every write/generation boundary."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from pydantic import ValidationError

import test_api as fixture
from core.browser_sessions import get_configuration
from core.invoice_document import InvoiceDocument, cancellation_document
from core.outgoing import OutgoingInvoiceDocument, OutgoingSettingsInput, TemplateData
from tests.invoice_samples import invoice_data, mock_generated


class PaymentTermsTests(unittest.TestCase):
    def test_calendar_days_and_short_discount_deadline(self):
        for issued in [date(2026, 10, 20), date(2026, 12, 28), date(2028, 2, 20), date(2026, 3, 22)]:
            for days in [-1, 0, 7, 13, 14, 30]:
                data = invoice_data(rechnungsdatum=issued, faelligkeitsdatum=issued + timedelta(days=days),
                                    skonto_prozent='2', skonto_tage=7)
                with self.subTest(issued=issued, days=days):
                    if days < 14:
                        with self.assertRaises(ValidationError):
                            OutgoingInvoiceDocument(**data)
                    else:
                        self.assertEqual(OutgoingInvoiceDocument(**data).faelligkeitsdatum, data['faelligkeitsdatum'])

    def test_days_bounds_have_german_minimum_error(self):
        for model, extra in [(OutgoingSettingsInput, {}), (TemplateData, {
            'posten': invoice_data()['posten'], 'zahlungsbedingung_text': 'Zahlbar in 14 Tagen'})]:
            for days in [-1, 0, 1, 13, '13']:
                with self.subTest(model=model, days=days), self.assertRaisesRegex(ValidationError, 'mindestens 14 Tage'):
                    model(payment_days=days, **extra)
            for days in [14, 30, 365]:
                self.assertEqual(model(payment_days=days, **extra).payment_days, days)
            for days in [14.5, 366, None, '']:
                with self.subTest(model=model, days=days), self.assertRaises(ValidationError):
                    model(payment_days=days, **extra)
            self.assertEqual(model.model_json_schema()['properties']['payment_days']['minimum'], 14)

    def test_historical_and_incoming_documents_still_allow_short_deadlines_and_cancellation(self):
        original = InvoiceDocument(**invoice_data(faelligkeitsdatum='2026-10-27'))
        reversal = cancellation_document(original, 'STORNO-TEST', date(2026, 11, 7))
        self.assertIsNone(reversal.faelligkeitsdatum)
        self.assertEqual(reversal.payable, -original.payable)


class PaymentTermsAPITests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def test_preview_download_create_and_edit_reject_short_or_missing_deadline_before_generation(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            created = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']
        for deadline in ['2026-10-20', '2026-11-02', None]:
            payload['document'].update(faelligkeitsdatum=deadline, zahlungsbedingung_text='Sofort zahlbar')
            with self.subTest(deadline=deadline), patch('api.e_invoices_outgoing.generate_invoice_document') as worker:
                for endpoint in ['generate', 'generate-xrechnung-xml', 'generate-einvoice-pdf']:
                    response = self.client.post('/api/v1/outgoing-e-invoices/' + endpoint,
                        params={'budget_id': 1}, headers=self.headers(), json=payload['document'])
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertIn('mindestens 14 Tage', response.text)
                    self.assertIn('03.11.2026', response.text)
                for method, path in [('POST', '/invoice'), ('PUT', f'/invoice/{invoice_id}')]:
                    response = self.client.request(method, '/api/v1/outgoing-e-invoices' + path,
                        headers=self.headers(), json=payload)
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertIn('mindestens 14 Tage', response.text)
                worker.assert_not_called()
        stored = self.client.get(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}', headers=self.headers()).json()
        self.assertEqual(stored['document']['faelligkeitsdatum'], '2026-11-03')

    def test_exactly_fourteen_days_can_be_previewed_created_and_edited(self):
        payload = self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/generate',
                params={'budget_id': 1, 'format': 'xrechnung'}, headers=self.headers(), json=payload['document'])
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 201, response.text)
            path = f"/api/v1/outgoing-e-invoices/invoice/{response.json()['id']}"
            response = self.client.put(path, headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 200, response.text)

    def test_legacy_settings_remain_readable_but_require_fourteen_days_to_save(self):
        with fixture.database.SessionLocal() as db:
            config = get_configuration(db)
            config.organization = {**config.organization, 'outgoing': {'payment_days': 7}}
            db.commit()
        response = self.client.get('/api/v1/outgoing/settings', headers=self.headers('admin'))
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload['settings']['payment_days'], 7)
        for days in [0, 7, 13]:
            payload['settings']['payment_days'] = days
            response = self.client.put('/api/v1/outgoing/settings', headers=self.headers('admin'), json=payload)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIn('mindestens 14 Tage', response.text)
        payload['settings']['payment_days'] = 14
        response = self.client.put('/api/v1/outgoing/settings', headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['settings']['payment_days'], 14)

    def test_template_create_and_edit_enforce_fourteen_days(self):
        payload = {'name': 'Zahlungsziel', 'data': {'posten': invoice_data()['posten'],
                   'payment_days': 13, 'zahlungsbedingung_text': 'Zahlbar in 14 Tagen'}}
        url = '/api/v1/outgoing/templates'
        response = self.client.post(url, headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn('mindestens 14 Tage', response.text)
        payload['data']['payment_days'] = 14
        response = self.client.post(url, headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        path = f"{url}/{response.json()['id']}"
        payload['revision'] = response.json()['revision']
        payload['data']['payment_days'] = 13
        response = self.client.put(path, headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn('mindestens 14 Tage', response.text)
        payload['data']['payment_days'] = 14
        response = self.client.put(path, headers=self.headers('admin'), json=payload)
        self.assertEqual(response.status_code, 200, response.text)
