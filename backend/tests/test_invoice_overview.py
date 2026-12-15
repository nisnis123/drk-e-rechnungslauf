"""Whole-list status groups and exact annual invoice volumes within financial ACLs."""
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
import unittest

import database
import test_api as fixture
from models.invoice import Invoice, InvoiceStatus, InvoiceBudgetAllocation
from models.workflows import Workflows
from workflows.workflows import Workflow


class InvoiceOverviewTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers

    def invoice(self, db, **changes):
        values = dict(invoice_number=str(uuid4()), description='Synthetic invoice overview', amount=Decimal('10.00'),
            currency='EUR', budget_id=1, creator_id=3, is_outgoing=True, is_archived=False,
            invoice_date=datetime(2026, 6, 15), status=InvoiceStatus.PENDING)
        values.update(changes)
        invoice = Invoice(**values)
        db.add(invoice)
        db.flush()
        return invoice

    def overview(self, outgoing=True, user='treasurer'):
        response = self.client.get('/api/v1/invoices/overview', headers=self.headers(user),
            params={'is_outgoing': outgoing, 'year': 2026})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_status_groups_are_filtered_before_pagination_and_include_archived_payments(self):
        with database.SessionLocal() as db:
            opened = [self.invoice(db).id for _ in range(3)]
            paid = [self.invoice(db, status=status, is_archived=True, due_date=datetime(2000, 1, 1)).id for status in
                    (InvoiceStatus.PAID, InvoiceStatus.OUT_PROCESS_CLOSED, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED)]
            rejected = self.invoice(db, status=InvoiceStatus.REJECTED, is_archived=True).id
            db.commit()
        def listing(view, page=1):
            response = self.client.get('/api/v1/invoices/', headers=self.headers('treasurer'),
                params={'is_outgoing': True, 'view': view, 'page_size': 1, 'page': page})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()
        first = listing('offen')
        self.assertEqual((first['total'], first['pages']), (3, 3))
        self.assertEqual({listing('offen', p)['items'][0]['id'] for p in range(1, 4)}, set(opened))
        paid_items = [listing('bezahlt', p)['items'][0] for p in range(1, 4)]
        self.assertEqual({item['id'] for item in paid_items}, set(paid))
        self.assertTrue(all(item['is_paid'] and not item['is_overdue'] for item in paid_items))
        self.assertEqual(listing('archiv')['total'], 4)
        self.assertEqual(listing('all')['total'], 7)
        self.assertNotIn(rejected, {listing('offen', p)['items'][0]['id'] for p in range(1, 4)})

    def test_annual_gross_volumes_follow_invoice_dates_and_exclude_all_cancelled_workflows(self):
        with database.SessionLocal() as db:
            self.invoice(db, amount=Decimal('0.10'), invoice_date=datetime(2026, 1, 1))
            self.invoice(db, amount=Decimal('0.20'), status=InvoiceStatus.PAID, is_archived=True,
                         invoice_date=datetime(2026, 12, 31, 23, 59))
            self.invoice(db, amount=Decimal('12.34'), currency='USD')
            self.invoice(db, is_outgoing=False, amount=Decimal('80.00'))
            self.invoice(db, status=InvoiceStatus.REJECTED, amount=Decimal('9999.00'))
            cancelled = self.invoice(db, status=InvoiceStatus.PAID, is_archived=True, amount=Decimal('8888.00'))
            db.add(Workflows(invoice_id=cancelled.id, step_id='CANCELLED', step_position=1, completed=True,
                responsible='Kasse', description='Synthetic paid cancellation', action=''))
            self.invoice(db, amount=Decimal('7777.00'), invoice_date=datetime(2025, 12, 31), created_at=datetime(2026, 1, 2))
            self.invoice(db, amount=Decimal('6666.00'), invoice_date=datetime(2027, 1, 1))
            self.invoice(db, amount=Decimal('5555.00'), invoice_date=None, created_at=datetime(2026, 1, 1))
            db.commit()
        outgoing, incoming = self.overview(), self.overview(False)
        for result in (outgoing, incoming):
            self.assertEqual(result['annual_income'], [{'currency': 'EUR', 'amount': '0.30'}, {'currency': 'USD', 'amount': '12.34'}])
            self.assertEqual(result['annual_expenses'], [{'currency': 'EUR', 'amount': '80.00'}])
        self.assertEqual(outgoing['total'], 6)

    def test_overview_covers_more_than_one_page_and_never_loads_originals(self):
        from test_performance import metrics
        with database.SessionLocal() as db:
            for _ in range(105):
                self.invoice(db, amount=Decimal('0.10'), file_blob=b'%PDF-' + b'x' * 1024, xml_blob=b'<private/>')
            db.commit()
        with metrics(database.engine, database.SessionLocal) as measured:
            result = self.overview()
        self.assertEqual(result['total'], 105)
        self.assertEqual(result['open_amounts'], [{'currency': 'EUR', 'amount': '10.50'}])
        self.assertEqual(result['annual_income'], [{'currency': 'EUR', 'amount': '10.50'}])
        self.assertEqual(measured['original_bytes'], 0)

    def test_allocated_invoice_is_counted_once_and_scope_is_enforced(self):
        with database.SessionLocal() as db:
            shared = self.invoice(db, amount=Decimal('100.00'))
            db.add_all([InvoiceBudgetAllocation(invoice_id=shared.id, budget_id=1, amount=Decimal('40.00')),
                        InvoiceBudgetAllocation(invoice_id=shared.id, budget_id=2, amount=Decimal('60.00'))])
            self.invoice(db, budget_id=2, amount=Decimal('9000.00'))
            db.commit()
        member = self.overview(user='member')
        self.assertEqual(member['total'], 1)
        self.assertEqual(member['annual_income'], [{'currency': 'EUR', 'amount': '100.00'}])
        self.assertEqual(self.overview()['annual_income'], [{'currency': 'EUR', 'amount': '9100.00'}])
        self.assertEqual(self.client.get('/api/v1/invoices/overview?is_outgoing=true', headers=self.headers('admin')).status_code, 403)

    def test_action_count_uses_current_workflow_permissions(self):
        with database.SessionLocal() as db:
            invoice = self.invoice(db)
            Workflow(invoice, db).init()
            db.commit()
        self.assertEqual(self.overview()['actions_required'], 1)
        self.assertEqual(self.overview(user='member')['actions_required'], 0)
