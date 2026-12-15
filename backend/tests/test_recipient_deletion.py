"""Deleting a contact uses the existing maintenance scope and retains invoices."""
from invoice_fixture_ids import invoice_fixture_id
import unittest
import test_api as fixture
from tests.invoice_samples import invoice_data
from models.outgoing import Recipient


class RecipientDeletionTests(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers

    def test_scoped_revision_checked_deletion(self):
        data = {k: v for k, v in invoice_data().items() if k.startswith('kunde') or k == 'kundennummer'}
        response = self.client.post('/api/v1/outgoing/recipients', headers=self.headers('admin'), json={'budget_id': 1, 'data': data})
        self.assertEqual(response.status_code, 201, response.text)
        item = response.json()
        path = f"/api/v1/outgoing/recipients/{item['id']}?revision=1"
        self.assertEqual(self.client.delete(path, headers=self.headers()).status_code, 403)
        self.assertEqual(self.client.delete(path, headers=self.headers('outsider')).status_code, 403)
        with fixture.database.SessionLocal() as db:
            db.get(fixture.OrganizationalUnit, 2).voted = True
            db.commit()
        self.assertEqual(self.client.delete(path, headers=self.headers('outsider')).status_code, 404)
        self.assertEqual(self.client.delete(path.replace('revision=1', 'revision=2'), headers=self.headers('admin')).status_code, 409)
        with fixture.database.SessionLocal() as db:
            db.get(fixture.Invoice, invoice_fixture_id(1)).document_data = {'kunde_name': data['kunde_name']}
            db.commit()
        self.assertEqual(self.client.delete(path, headers=self.headers('treasurer')).status_code, 204)
        with fixture.database.SessionLocal() as db:
            self.assertIsNone(db.get(Recipient, item['id']))
            self.assertEqual(db.get(fixture.Invoice, invoice_fixture_id(1)).document_data['kunde_name'], data['kunde_name'])
        self.assertEqual(self.client.delete(path, headers=self.headers('admin')).status_code, 404)
