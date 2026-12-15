"""Invoice readers can inspect exact stored e-invoice positions in the detail view."""
import unittest

import test_api
from invoice_fixture_ids import invoice_fixture_id
import database
from models.invoice import Invoice
from models.user_org_unit import UserOrgUnit


class InvoicePreviewTests(unittest.TestCase):
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    setUp = test_api.APIRegressionTests.setUp

    def store_original(self):
        metadata = {
            'rechnungsnummer': 'XML-42', 'waehrung': 'CHF',
            'posten': [{'positionsnummer': 'A-1', 'beschreibung': 'Material',
                        'menge': '2.500000', 'einheit': 'H87',
                        'einzelpreis_netto': '0.001250',
                        'positions_gesamtpreis_netto': '0.00', 'umsatzsteuersatz': '0'}],
        }
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.document_format = 'incoming'
            invoice.xml_blob = b'<synthetic-original/>'
            invoice.document_data = {'metadata': metadata, '_artifacts': {'xml_sha256': 'internal'},
                                     'review_reason': 'Internal review note'}
            db.commit()
        return metadata

    def test_budget_responsible_sees_original_positions_without_legacy_items(self):
        metadata = self.store_original()
        response = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data['has_xml'])
        self.assertFalse(data['has_pdf'])
        self.assertEqual(data['items'], [])
        self.assertEqual(data['source_metadata'], metadata)
        self.assertNotIn('document_data', data)
        self.assertNotIn('review_reason', data['source_metadata'])

    def test_original_data_remains_scoped_and_only_loads_in_detail(self):
        self.store_original()
        response = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers('outsider'))
        self.assertEqual(response.status_code, 403)
        response = self.client.get('/api/v1/invoices/', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['items'])
        for invoice in response.json()['items']:
            self.assertNotIn('source_metadata', invoice)

    def test_legacy_invoice_without_source_keeps_its_existing_details(self):
        response = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()['source_metadata'])
        self.assertEqual(response.json()['invoice_number'], 'TEST-1')
