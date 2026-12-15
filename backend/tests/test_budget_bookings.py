"""Manual cash movements must be scoped, atomic, immutable and never double-counted."""
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4
import unittest
from unittest.mock import patch
import test_api as fixture
import database
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.budget_booking import BudgetBooking
from models.invoice import Invoice, InvoiceStatus
from models.user_org_unit import UserOrgUnit
from models.organizational_unit import OrganizationalUnit
from models.workflows import Workflows


class BudgetBookingsAPI(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers

    def data(self, **changes):
        return dict(request_id=str(uuid4()), kind='expense', amount='45.67', booking_date='2026-01-15',
                    payment_method='direct_debit', description='Telefon Januar', counterparty='Telefonanbieter',
                    reference='Kontoauszug 01/2026, Zeile 3', authorization_reference='Vertrag vom 01.01.2025, durch Vorstand genehmigt',
                    confirmed=True) | changes

    def create(self, data=None, budget=1, user='treasurer', roles=None):
        return self.client.post(f'/api/v1/budgets/{budget}/bookings', headers=self.headers(user, roles), json=data or self.data())

    def reverse(self, booking_id, budget=1, user='treasurer', data=None):
        return self.client.post(f'/api/v1/budgets/{budget}/bookings/{booking_id}/reverse', headers=self.headers(user),
                                json=data or {'request_id': str(uuid4()), 'reason': 'Falsches Budget ausgewählt'})

    def journal(self, user='treasurer', budget=1, query=''):
        return self.client.get(f'/api/v1/budgets/{budget}/bookings{query}', headers=self.headers(user))

    def responsible(self):
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()

    def test_only_treasurer_and_responsible_can_book(self):
        for user, roles in [('member', []), ('outsider', []), ('admin', ['admin']), ('admin', ['secretary'])]:
            response = self.create(user=user, roles=roles)
            self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(self.journal('member').status_code, 200)
        self.assertFalse(self.journal('member').json()['can_book'])
        self.assertEqual(self.journal('outsider').status_code, 403)
        self.responsible()
        self.assertTrue(self.journal('member').json()['can_book'])
        self.assertIn('budget.book', self.client.get('/api/v1/users/me/access', headers=self.headers()).json()['permissions'])
        self.assertEqual(self.create(user='member').status_code, 201)
        self.assertEqual(self.create(user='member', budget=2).status_code, 403)
        self.assertEqual(self.create(budget=2).status_code, 201)
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 2).parent_id = 1
            db.commit()
        self.assertEqual(self.create(user='member', budget=2).status_code, 201)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = False
            db.commit()
        self.assertEqual(self.create(user='member').status_code, 403)

    def test_expense_income_and_reversals_update_ledger_and_dashboard_exactly(self):
        expense = self.create().json()
        income = self.create(self.data(kind='income', amount='500.30', payment_method='transfer', authorization_reference='')).json()
        with database.SessionLocal() as db:
            budget = db.get(Budget, 1)
            self.assertEqual(budget.remaining_amount, Decimal('9854.33'))
            self.assertEqual(budget.outgoing_amount, Decimal('500.30'))
            self.assertEqual(budget.total_amount, 10000)
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.query(AuditEvent).filter_by(entity_type='budget_booking').count(), 2)
            rows = db.query(BudgetEntry).order_by(BudgetEntry.id).all()
            self.assertEqual([(row.incoming_delta, row.outgoing_delta) for row in rows], [(Decimal('45.67'), 0), (0, Decimal('500.30'))])
        totals = self.client.get('/api/v1/dashboard/summary/comprehensive', headers=self.headers('treasurer')).json()
        self.assertEqual(totals['total_used_amount'], 245.67)
        self.assertEqual(totals['total_outgoing_amount'], 500.3)
        self.assertEqual(self.journal().json()['expense_total'], 45.67)
        for entry in [expense, income]:
            result = self.reverse(entry['id'])
            self.assertEqual(result.status_code, 201, result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertEqual(db.get(Budget, 1).outgoing_amount, 0)
        result = self.journal().json()
        self.assertEqual((result['total'], result['expense_total'], result['income_total']), (4, 0, 0))
        self.assertEqual(sum(row['reversed_by_id'] is not None for row in result['items']), 2)

    def test_idempotent_retries_and_conflicting_payload(self):
        data = self.data()
        first = self.create(data)
        second = self.create(data)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.create(data | {'amount': '50.00'}).status_code, 409)
        self.assertEqual(self.create(data, budget=2).status_code, 409)
        self.assertEqual(self.journal().json()['total'], 1)
        reverse_data = {'request_id': str(uuid4()), 'reason': 'Doppelte Erfassung korrigieren'}
        first_reverse = self.reverse(first.json()['id'], data=reverse_data)
        self.assertEqual(first_reverse.status_code, 201, first_reverse.text)
        self.assertEqual(self.reverse(first.json()['id'], data=reverse_data).json(), first_reverse.json())
        self.assertEqual(self.reverse(first.json()['id']).status_code, 409)
        self.assertEqual(self.reverse(first_reverse.json()['id']).status_code, 409)
        self.assertEqual(self.create(data | {'request_id': reverse_data['request_id']}).status_code, 409)

    def dashboard(self, user='treasurer', query=''):
        response = self.client.get('/api/v1/dashboard/summary/comprehensive' + query, headers=self.headers(user))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def overview(self, user='treasurer', query=''):
        response = self.client.get('/api/v1/dashboard/budgets/overview' + query, headers=self.headers(user))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def add_outgoing(self, db, status, amount='100.10', **changes):
        invoice = Invoice(invoice_number=str(uuid4()), description='Ausgang', amount=Decimal(amount),
                          budget_id=1, creator_id=2, currency='EUR', is_outgoing=True, status=status)
        for key, value in changes.items():
            setattr(invoice, key, value)
        db.add(invoice)
        db.flush()
        return invoice

    def test_dashboard_only_counts_confirmed_payments_and_sent_receivables(self):
        with database.SessionLocal() as db:
            # The reserved ledger amount must never be used as received cash.
            db.get(Budget, 1).outgoing_amount = Decimal('99999.99')
            for status in [InvoiceStatus.PAID, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED, InvoiceStatus.OUT_PROCESS_CLOSED]:
                self.add_outgoing(db, status, is_archived=True)
            for status in [InvoiceStatus.OUT_SENT_AWAITING_PAYMENT, InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT,
                           InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT, InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE]:
                self.add_outgoing(db, status)
            for status in [InvoiceStatus.OUT_DRAFT_CREATED, InvoiceStatus.OUT_AWAITING_APPROVAL,
                           InvoiceStatus.OUT_APPROVED_READY_TO_SEND, InvoiceStatus.REJECTED,
                           InvoiceStatus.ARCHIVED, InvoiceStatus.PENDING]:
                self.add_outgoing(db, status, is_archived=True)
            # Current workflow records dispatch separately from the invoice status.
            sent = self.add_outgoing(db, InvoiceStatus.OUT_APPROVED_READY_TO_SEND)
            rejected = self.add_outgoing(db, InvoiceStatus.REJECTED)
            for invoice in [sent, rejected]:
                for position in [1, 2]:
                    db.add(Workflows(invoice_id=invoice.id, step_id='SENT2CUSTOMER', step_position=position,
                                     description='Versandt', responsible='2', action='Senden', completed=True))
            db.commit()
        income = self.create(self.data(kind='income', amount='0.30', authorization_reference='')).json()
        summary = self.dashboard()
        self.assertEqual(summary['total_outgoing_amount'], 300.60)
        self.assertEqual(summary['total_outstanding_income_amount'], 500.50)
        self.assertEqual(summary['outstanding_income_count'], 5)
        row = self.overview()[0]
        self.assertEqual(row['outgoing_amount'], 300.60)
        self.assertEqual(row['outstanding_income_amount'], 500.50)
        self.assertEqual(row['outgoing_percentage'], 60.12)
        self.reverse(income['id'])
        self.assertEqual(self.dashboard()['total_outgoing_amount'], 300.30)

    def test_dashboard_payment_confirmation_moves_receivable_to_income_once(self):
        with database.SessionLocal() as db:
            invoice_id = self.add_outgoing(db, InvoiceStatus.OUT_SENT_AWAITING_PAYMENT).id
            db.commit()
        self.assertEqual(self.dashboard()['total_outgoing_amount'], 0)
        self.assertEqual(self.dashboard()['total_outstanding_income_amount'], 100.10)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            invoice.status = InvoiceStatus.OUT_PROCESS_CLOSED
            invoice.is_archived = True
            db.commit()
        for _ in range(2):
            summary = self.dashboard()
            self.assertEqual(summary['total_outgoing_amount'], 100.10)
            self.assertEqual(summary['total_outstanding_income_amount'], 0)
            self.assertEqual(summary['outstanding_income_count'], 0)

    def test_dashboard_income_respects_year_unit_archive_and_access_filters(self):
        with database.SessionLocal() as db:
            self.add_outgoing(db, InvoiceStatus.PAID, '10.00')
            self.add_outgoing(db, InvoiceStatus.PAID, '20.00', budget_id=2)
            db.add(Budget(id=3, name='Previous year', org_unit_id=1, total_amount=1000,
                          remaining_amount=1000, outgoing_amount=999, start_date=datetime(2025, 1, 1),
                          end_date=datetime(2025, 12, 31), is_archived=True))
            db.flush()
            self.add_outgoing(db, InvoiceStatus.PAID, '30.00', budget_id=3)
            db.commit()
        for query, expected, ids in [
            ('?fiscal_year=2026&include_archived=true', 30, {1, 2}),
            ('?fiscal_year=2025&include_archived=true', 30, {3}),
            ('?fiscal_year=2025', 0, set()),
            ('?fiscal_year=2027&include_archived=true', 0, set()),
        ]:
            self.assertEqual(self.dashboard(query=query)['total_outgoing_amount'], expected)
            self.assertEqual({row['id'] for row in self.overview(query=query)}, ids)
        self.assertEqual(self.dashboard('member')['total_outgoing_amount'], 10)
        self.assertEqual(self.dashboard('member', '?org_unit_id=2')['total_outgoing_amount'], 0)
        self.assertEqual(self.overview('member', '?filter_specific_org_unit_id=2'), [])
        self.assertEqual(self.dashboard(query='?org_unit_id=2')['total_outgoing_amount'], 20)

    def test_dashboard_does_not_label_foreign_currency_as_euros(self):
        with database.SessionLocal() as db:
            self.add_outgoing(db, InvoiceStatus.PAID, '10.00', currency='USD')
            self.add_outgoing(db, InvoiceStatus.OUT_SENT_AWAITING_PAYMENT, '20.00', currency='CHF')
            self.add_outgoing(db, InvoiceStatus.PAID, '0.10', currency=None)
            db.commit()
        summary = self.dashboard()
        self.assertEqual(summary['total_outgoing_amount'], 0.10)
        self.assertEqual(summary['total_outstanding_income_amount'], 0)
        self.assertEqual(summary['unconverted_income_count'], 2)
        self.assertEqual(self.overview()[0]['unconverted_income_count'], 2)

    def test_cannot_reverse_in_another_budget_or_as_member(self):
        booking_id = self.create().json()['id']
        self.assertEqual(self.reverse(booking_id, budget=2).status_code, 404)
        self.assertEqual(self.reverse(booking_id, user='member').status_code, 403)
        self.responsible()
        self.assertEqual(self.reverse(booking_id, user='member').status_code, 201)

    def test_archived_blocks_new_bookings_but_allows_correction_and_retry(self):
        data = self.data()
        entry = self.create(data).json()
        with database.SessionLocal() as db:
            db.get(Budget, 1).is_archived = True
            db.commit()
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual(self.create(data).status_code, 201)
        self.assertEqual(self.reverse(entry['id']).status_code, 201)

    def test_input_validation_requires_basis_reference_positive_cent_amount_and_past_date(self):
        for changes in [{'amount': '0'}, {'amount': '-2'}, {'amount': '1.001'}, {'amount': 'NaN'},
                        {'amount': '1000000000000'}, {'authorization_reference': ' '}, {'confirmed': False},
                        {'reference': ' '}, {'counterparty': ' '}, {'description': ' '}, {'booking_date': '2025-12-31'},
                        {'booking_date': '2100-01-01'}, {'actor_id': 2}, {'reversal_of_id': 1}, {'currency': 'USD'}]:
            with self.subTest(changes=changes):
                response = self.create(self.data(**changes))
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.journal().json()['total'], 0)

    def test_income_can_also_record_collected_direct_debit(self):
        response = self.create(self.data(kind='income', authorization_reference=''))
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.journal().json()['income_total'], 45.67)

    def test_zero_budget_changes_preserve_booked_expenses_and_overruns(self):
        with database.SessionLocal() as db:
            budget = db.get(Budget, 1)
            budget.remaining_amount = budget.total_amount = 0
            db.commit()
        self.assertEqual(self.create().status_code, 201)
        result = self.client.put('/api/v1/budgets/1', headers=self.headers('treasurer'), json={'total_amount': 100})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['remaining_amount'], 54.33)

    def test_append_only_and_budget_deletion_protected(self):
        entry = self.create().json()
        for method in ['put', 'patch', 'delete']:
            self.assertIn(self.client.request(method, f"/api/v1/budgets/1/bookings/{entry['id']}", headers=self.headers('treasurer'), json={}).status_code, [404, 405])
        with database.SessionLocal() as db:
            db.get(BudgetBooking, entry['id']).description = 'changed'
            with self.assertRaises(ValueError): db.commit()
            db.rollback()
            db.delete(db.get(BudgetBooking, entry['id']))
            with self.assertRaises(ValueError): db.commit()
        self.assertEqual(self.client.delete('/api/v1/budgets/1', headers=self.headers('treasurer')).status_code, 409)

    def test_failure_rolls_back_totals_ledger_and_journal(self):
        with patch('api.budget_bookings.AuditEvent', side_effect=RuntimeError('synthetic')):
            response = self.create()
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertEqual(db.query(BudgetBooking).count(), 0)
            self.assertEqual(db.query(BudgetEntry).count(), 0)

    def test_pagination_filter_and_search_keep_reversal_visibility(self):
        expense = self.create(self.data(description='Tele%fon')).json()
        self.reverse(expense['id'])
        self.create(self.data(kind='income', payment_method='transfer'))
        result = self.journal(query='?kind=expense&page_size=1').json()
        self.assertEqual(result['total'], 2)
        self.assertEqual(len(result['items']), 1)
        second = self.journal(query='?kind=expense&page_size=1&page=2').json()['items'][0]
        self.assertEqual(second['id'], expense['id'])
        self.assertIsNotNone(second['reversed_by_id'])
        self.assertEqual(self.journal(query='?search=%25').json()['total'], 2)
        self.assertEqual(self.journal(query='?search=not-found').json()['total'], 0)
