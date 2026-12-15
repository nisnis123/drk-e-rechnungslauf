"""Budget warnings follow committed invoice mutations and the destination budget."""
from decimal import Decimal
from email import policy
from email.parser import BytesParser
import json
import unittest
from unittest.mock import patch

import test_api
from invoice_fixture_ids import invoice_fixture_id
import database
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.invoice import Invoice
from models.notifications import NotificationEvent
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from test_document_processing import pdf_with_xml, ubl
from test_incoming_documents import worker_response


class BudgetOverrunTests(unittest.TestCase):
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        self.enterContext(patch('core.incoming_documents.process_document', side_effect=worker_response))
        with database.SessionLocal() as db:
            db.add_all([OrganizationalUnit(id=3, name='Vorstand A'),
                        OrganizationalUnit(id=4, name='Vorstand B')])
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 3
            db.get(OrganizationalUnit, 2).parent_id = 4
            db.add_all([UserOrgUnit(user_id=3, org_unit_id=3, responsible=True),
                        UserOrgUnit(user_id=4, org_unit_id=4, responsible=True)])
            for budget_id, total, remaining in [(1, '200.00', '100.00'), (2, '150.00', '50.00')]:
                budget = db.get(Budget, budget_id)
                budget.total_amount, budget.remaining_amount = Decimal(total), Decimal(remaining)
            db.commit()

    def warnings(self):
        with database.SessionLocal() as db:
            return [(row.recipient, row.detail) for row in db.query(NotificationEvent).filter(NotificationEvent.kind.in_(['budget_warning','budget_locked'])).order_by(NotificationEvent.id)]

    def assert_warning(self, recipient, budget_name, remaining, count=1):
        warnings = self.warnings()
        self.assertEqual(len(warnings), count)
        actual_recipient, body = warnings[-1]
        self.assertEqual(actual_recipient, recipient)
        self.assertIn(f'„{budget_name}“', body)
        excess = f'{abs(Decimal(remaining)):.2f}'.replace('.', ',')
        self.assertIn(f'um {excess} € überschritten', body)

    def edit(self, changes, version=1):
        return self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}',
            headers={**self.headers('treasurer'), 'If-Match': str(version)}, json=changes)

    def assign(self, budget_id, version=1):
        return self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}/assignment',
            headers={**self.headers('treasurer'), 'If-Match': str(version)},
            json={'budget_id': budget_id, 'reason': 'Budgetzuordnung korrigiert'})

    def capture(self, xml=False):
        value = {'reviewed': True, 'review_reason': 'Angaben mit Original abgeglichen', 'invoice': {
            'invoice_number': 'SYNTHETIC', 'description': 'Prüfung des Originals',
            'amount': '50.00', 'currency': 'EUR', 'budget_id': 1, 'is_outgoing': False}}
        content, filename = (ubl(amount='50.00'), 'invoice.xml') if xml else (pdf_with_xml(), 'invoice.pdf')
        response = self.client.post('/api/v1/incoming-e-invoices/invoice', headers=self.headers('treasurer'),
            files={'datei': (filename, content)}, data={'data': json.dumps(value)})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.warnings(), [])
        return response.json()['id'], value

    def review(self, invoice_id, value, version=1):
        return self.client.put(f'/api/v1/incoming-e-invoices/invoice/{invoice_id}',
            headers={**self.headers('treasurer'), 'If-Match': str(version)}, json=value)

    def test_creation_still_warns_with_final_budget_balance(self):
        response = self.client.post('/api/v1/invoices/', headers=self.headers('treasurer'), json={
            'invoice_number': 'OVER-BUDGET', 'description': 'Synthetic invoice', 'amount': '100.01',
            'currency': 'EUR', 'budget_id': 1, 'is_outgoing': False})
        self.assertEqual(response.status_code, 201, response.text)
        self.assert_warning('admin@example.org', 'Budget 1', '-0.01')

    def test_amount_increase_warns_once_and_stale_retry_does_not_enqueue(self):
        response = self.edit({'amount': '200.01'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('admin@example.org', 'Budget 1', '-0.01')
        self.assertEqual(self.edit({'amount': '200.01'}).status_code, 409)
        self.assertEqual(len(self.warnings()), 1)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('-0.01'))
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).amount, Decimal('200.01'))

    def test_exact_plan_limit_enters_orange(self):
        response = self.edit({'amount': '200.00'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn('Warnstufe', self.warnings()[0][1])

    def test_existing_overrun_warns_only_for_additional_expense(self):
        with database.SessionLocal() as db:
            db.get(Budget, 1).remaining_amount = Decimal('-20.00')
            db.flush()
            from core.budget_monitoring import reconcile
            reconcile(db, [1])
            db.query(NotificationEvent).delete()
            db.commit()
        for version, change in enumerate([
            {'description': 'Nur Beschreibung'}, {'amount': '100.00'},
            {'currency': 'USD'}, {'amount': '90.00'},
        ], 1):
            response = self.edit(change, version)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.warnings(), [])
        response = self.edit({'amount': '110.00', 'currency': 'EUR'}, 5)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('admin@example.org', 'Budget 1', '-30.00')

    def test_generic_budget_change_warns_destination_even_when_amount_decreases(self):
        response = self.edit({'budget_id': 2, 'amount': '75.00'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('outsider@example.org', 'Budget 2', '-25.00')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('200.00'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('-25.00'))

    def test_handoff_warns_destination_and_return_to_secretary_does_not(self):
        response = self.assign(2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('outsider@example.org', 'Budget 2', '-50.00')
        self.assertEqual(self.assign(2).status_code, 409)
        response = self.assign(None, version=2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.warnings()), 1)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('200.00'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('50.00'))

    def test_handoff_reaching_plan_enters_orange(self):
        with database.SessionLocal() as db:
            db.get(Budget, 2).remaining_amount = Decimal('100.00')
            db.commit()
        response = self.assign(2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.warnings()), 1)
        self.assertIn('Warnstufe', self.warnings()[0][1])

    def test_pdf_amount_review_warns_and_reduction_does_not_repeat_warning(self):
        invoice_id, value = self.capture()
        value['invoice']['amount'] = '100.01'
        response = self.review(invoice_id, value)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('admin@example.org', 'Budget 1', '-0.01')
        value['invoice']['amount'] = '100.00'
        response = self.review(invoice_id, value, version=2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.warnings()), 1)

    def test_xml_budget_review_warns_destination(self):
        invoice_id, value = self.capture(xml=True)
        with database.SessionLocal() as db:
            db.get(Budget, 2).remaining_amount = Decimal('49.99')
            db.commit()
        value['invoice']['budget_id'] = 2
        response = self.review(invoice_id, value)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('outsider@example.org', 'Budget 2', '-0.01')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('100.00'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('-0.01'))

    def test_outgoing_invoice_update_does_not_warn(self):
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).is_outgoing = True
            db.get(Budget, 1).remaining_amount = Decimal('-20.00')
            db.get(Budget, 1).outgoing_amount = Decimal('100.00')
            db.commit()
        response = self.edit({'amount': '250.00'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.warnings(), [])

    def test_loaded_budget_relationship_is_refreshed_for_warning(self):
        from api.invoices import update_invoice, validate_invoice_access

        def load_budget(*args, **kwargs):
            invoice = validate_invoice_access(*args, **kwargs)
            self.assertEqual(invoice.budget.id, 1)
            return invoice

        with patch(f'{update_invoice.__module__}.validate_invoice_access', side_effect=load_budget):
            response = self.edit({'budget_id': 2})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_warning('outsider@example.org', 'Budget 2', '-50.00')

    def test_failed_update_rolls_back_queued_warning_and_reservation(self):
        with patch('api.invoices.record_invoice_change', side_effect=RuntimeError('synthetic failure')):
            response = self.edit({'amount': '200.01'})
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        self.assertEqual(self.warnings(), [])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).amount, Decimal('100.00'))
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('100.00'))
            self.assertEqual(db.query(BudgetEntry).count(), 0)
            self.assertEqual(db.query(AuditEvent).filter_by(action='invoice.update_invoice').count(), 0)


if __name__ == '__main__':
    unittest.main()
