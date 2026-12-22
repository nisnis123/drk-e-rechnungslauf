"""The budget journal includes all sources exactly once, with cash-only totals."""
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
from invoice_fixture_ids import invoice_fixture_id
import unittest

import database
import test_api as fixture
import test_budget_bookings as bookings
from core import budget_year
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows


class BudgetJournalAPI(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    data = bookings.BudgetBookingsAPI.data
    create = bookings.BudgetBookingsAPI.create
    reverse = bookings.BudgetBookingsAPI.reverse

    def journal(self, query='', budget=1, user='treasurer'):
        response = self.client.get(f'/api/v1/budgets/{budget}/journal{query}', headers=self.headers(user))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def invoice(self, db, status=InvoiceStatus.PAID, **changes):
        values = dict(invoice_number=str(uuid4()), description='Rechnung', amount=Decimal('10.00'),
                      budget_id=1, creator_id=2, currency='EUR', is_outgoing=False, status=status,
                      invoice_date=datetime(2026, 1, 20), created_at=datetime(2026, 1, 20, 12),
                      supplier_name='Lieferant', customer_name='Kunde', file_blob=b'Not part of journal')
        row = Invoice(**(values | changes))
        db.add(row)
        db.flush()
        return row

    def test_year_picker_and_search_follow_transfers_in_both_directions(self):
        with database.SessionLocal() as db:
            prior = db.get(Budget, 1)
            current, _ = budget_year.successor(db, prior, 2027, 'carried')
            following, _ = budget_year.successor(db, current, 2028, 'released')
            following.name = 'Umbenannt'
            prior.is_archived = True
            same_name = Budget(name=prior.name, org_unit_id=1, total_amount=100, remaining_amount=100,
                               start_date=datetime(2025, 1, 1), end_date=datetime(2025, 12, 31))
            db.add(same_name)
            expected = {'2026': prior.id, '2027': current.id, '2028': following.id}
            db.commit()
        headers = self.headers('member')
        path = '/api/v1/budgets/journal-years'
        with patch.object(budget_year, 'today', return_value=datetime(2027, 1, 1).date()):
            result = self.client.get(path, headers=headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json(), {'current_year': 2027, 'years': [2028, 2027, 2026, 2025],
                                             'linked_budgets': {}})
            for key in expected.values():
                response = self.client.get(path, params={'budget_id': key}, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['linked_budgets'], expected)
            for year in ['2026', '2027']:
                response = self.client.get('/api/v1/budgets/', headers=headers,
                                           params={'fiscal_year': year, 'search': 'Budget 1', 'page_size': 25})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual([item['id'] for item in response.json()['items']], [expected[year]])
            self.assertFalse(self.journal(budget=1)['can_book'])

    def test_ambiguous_copies_do_not_select_an_arbitrary_budget(self):
        rows = [(1, None, 2025), (2, 1, 2026), (3, 1, 2027), (4, 2, 2028), (5, 3, 2028)]
        self.assertEqual(budget_year.linked_journal_budgets(rows, 1), {2025: 1, 2026: 2, 2027: 3})
        self.assertEqual(budget_year.linked_journal_budgets(rows, 2)[2028], 4)

    def test_journal_links_never_cross_an_inaccessible_organization(self):
        with database.SessionLocal() as db:
            hidden, _ = budget_year.successor(db, db.get(Budget, 1), 2027, 'released')
            hidden.org_unit_id = 2
            visible, _ = budget_year.successor(db, hidden, 2028, 'released')
            visible.org_unit_id = 1
            hidden_id, visible_id = hidden.id, visible.id
            db.commit()
        path = '/api/v1/budgets/journal-years?budget_id='
        headers = self.headers('member')
        result = self.client.get(path + '1', headers=headers).json()
        self.assertNotIn(2027, result['years'])
        self.assertEqual(result['linked_budgets'], {'2026': 1})
        self.assertEqual(self.client.get(path + str(hidden_id), headers=headers).status_code, 404)
        all_years = self.client.get(path + '1', headers=self.headers('treasurer')).json()
        self.assertEqual(all_years['linked_budgets'], {'2026': 1, '2027': hidden_id, '2028': visible_id})

    def test_combines_invoices_payments_reversals_and_archives_without_double_counting(self):
        expense = self.create().json()
        self.reverse(expense['id'])
        self.create(self.data(kind='income', amount='12.34', authorization_reference=''))
        with database.SessionLocal() as db:
            incoming = self.invoice(db, amount=Decimal('150.20'), is_archived=True)
            outgoing = self.invoice(db, InvoiceStatus.OUT_PROCESS_CLOSED, amount=Decimal('200.10'), is_outgoing=True, is_archived=True)
            sent = self.invoice(db, InvoiceStatus.OUT_APPROVED_READY_TO_SEND, amount=Decimal('60.30'), is_outgoing=True)
            for position in [1, 2]:
                db.add(Workflows(invoice_id=sent.id, step_id='SENT2CUSTOMER', step_position=position,
                                 description='Versandt', responsible='2', action='Senden', completed=True))
            draft = self.invoice(db, InvoiceStatus.OUT_DRAFT_CREATED, amount=Decimal('90'), is_outgoing=True)
            self.invoice(db, InvoiceStatus.REJECTED, amount=Decimal('70'), is_outgoing=True)
            self.invoice(db, InvoiceStatus.REJECTED, amount=Decimal('80'))
            self.invoice(db, InvoiceStatus.ARCHIVED, amount=Decimal('85'), is_archived=True)
            foreign = self.invoice(db, amount=Decimal('123'), currency='USD')
            incoming_id, outgoing_id, sent_id, draft_id, foreign_id = incoming.id, outgoing.id, sent.id, draft.id, foreign.id
            db.commit()
        result = self.journal()
        self.assertEqual(result['total'], 12) # One existing invoice, eight added, three manual entries.
        self.assertEqual(result['paid_expense_total'], 150.20)
        self.assertEqual(result['paid_income_total'], 212.44)
        self.assertEqual(result['open_expense_total'], 100)
        self.assertEqual(result['open_income_total'], 60.30)
        self.assertEqual(result['unconverted_invoice_count'], 1)
        rows = {(row['source'], row['id']): row for row in result['items']}
        self.assertEqual(len(rows), 12)
        self.assertIn(('manual', 1), rows)
        self.assertIn(('invoice', invoice_fixture_id(1)), rows)
        self.assertNotIn(('invoice', 2), rows) # Other budget.
        self.assertEqual(rows[('invoice', incoming_id)]['payment_state'], 'paid')
        self.assertTrue(rows[('invoice', outgoing_id)]['is_archived'])
        self.assertEqual(rows[('invoice', sent_id)]['payment_state'], 'open')
        self.assertEqual(rows[('invoice', draft_id)]['payment_state'], 'draft')
        self.assertEqual(rows[('invoice', foreign_id)]['currency'], 'USD')
        self.assertEqual(rows[('invoice', incoming_id)]['counterparty'], 'Lieferant')
        self.assertEqual(rows[('invoice', outgoing_id)]['counterparty'], 'Kunde')
        self.assertEqual(rows[('manual', 1)]['reversed_by_id'], 2)
        self.assertEqual(rows[('manual', 2)]['reversal_of_id'], 1)
        self.assertNotIn('file_blob', rows[('invoice', incoming_id)])
        dashboard = self.client.get('/api/v1/dashboard/summary/comprehensive?org_unit_id=1', headers=self.headers('treasurer')).json()
        self.assertEqual(result['paid_income_total'], dashboard['total_outgoing_amount'])
        self.assertEqual(result['open_income_total'], dashboard['total_outstanding_income_amount'])
        overview = self.client.get('/api/v1/dashboard/budgets/overview?fiscal_year=2026&include_archived=true', headers=self.headers('treasurer')).json()
        budget = next(row for row in overview if row['id'] == 1)
        for key in ['paid_expense_total', 'open_expense_total', 'unconverted_invoice_count']:
            self.assertEqual(budget[key], result[key], key)
        self.assertEqual(budget['outgoing_amount'], result['paid_income_total'])
        self.assertEqual(budget['outstanding_income_amount'], result['open_income_total'])

    def test_chart_totals_respect_access_years_and_empty_budgets(self):
        with database.SessionLocal() as db:
            self.invoice(db, amount=Decimal('15.50'))
            self.invoice(db, amount=Decimal('9000'), budget_id=2)
            db.add(Budget(id=3, name='Zero', org_unit_id=1, total_amount=0, remaining_amount=0,
                          start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31)))
            db.add(Budget(id=4, name='Historic', org_unit_id=1, total_amount=100, remaining_amount=100,
                          start_date=datetime(2016, 1, 1), end_date=datetime(2016, 12, 31)))
            db.commit()
        response = self.client.get('/api/v1/dashboard/budgets/overview?fiscal_year=2026&include_archived=true', headers=self.headers('member'))
        self.assertEqual(response.status_code, 200, response.text)
        rows = {row['id']: row for row in response.json()}
        self.assertEqual(set(rows), {1, 3})
        self.assertEqual(rows[1]['paid_expense_total'], 15.50)
        self.assertEqual(rows[1]['open_expense_total'], 100)
        for key in ['paid_expense_total', 'open_expense_total', 'outgoing_amount', 'outstanding_income_amount', 'unconverted_invoice_count']:
            self.assertEqual(rows[3][key], 0, key)

    def test_unknown_archived_payment_status_is_consistent_across_charts_and_journal(self):
        with database.SessionLocal() as db:
            row = self.invoice(db, InvoiceStatus.ARCHIVED, is_outgoing=True, is_archived=True)
            db.add(Workflows(invoice_id=row.id, step_id='SENT2CUSTOMER', step_position=1,
                             description='Versandt', responsible='2', action='Senden', completed=True))
            db.commit()
        journal = self.journal()
        overview = self.client.get('/api/v1/dashboard/budgets/overview?filter_specific_org_unit_id=1', headers=self.headers('treasurer')).json()[0]
        summary = self.client.get('/api/v1/dashboard/summary/comprehensive?org_unit_id=1', headers=self.headers('treasurer')).json()
        self.assertEqual(journal['paid_income_total'], 0)
        self.assertEqual(journal['open_income_total'], 0)
        self.assertEqual(overview['outgoing_amount'], 0)
        self.assertEqual(overview['outstanding_income_amount'], 0)
        self.assertEqual(overview['outstanding_income_count'], 0)
        self.assertEqual(summary['total_outstanding_income_amount'], 0)

    def test_invoice_date_is_independent_of_payment_and_edit_dates(self):
        with database.SessionLocal() as db:
            outgoing = self.invoice(db, InvoiceStatus.OUT_PROCESS_CLOSED, is_outgoing=True, is_archived=True,
                                    invoice_date=datetime(2026, 1, 15), payment_date=date(2026, 1, 24),
                                    updated_at=datetime(2026, 1, 25))
            incoming = self.invoice(db, invoice_date=datetime(2026, 1, 17), payment_date=date(2026, 1, 22))
            undated = self.invoice(db, invoice_date=None, payment_date=date(2026, 1, 21))
            ids = [outgoing.id, incoming.id, undated.id]
            db.commit()
        rows = [item for item in self.journal('?source=invoice')['items'] if item['id'] in ids]
        self.assertEqual([item['id'] for item in rows], ids)
        self.assertEqual([item['booking_date'] for item in rows], ['2026-01-24', '2026-01-22', '2026-01-21'])
        self.assertEqual([item['invoice_date'] for item in rows], ['2026-01-15', '2026-01-17', None])

    def test_combined_pagination_is_complete_stable_and_ordered_by_record_date(self):
        self.create()
        with database.SessionLocal() as db:
            for day in range(1, 31):
                self.invoice(db, invoice_date=datetime(2026, 1, day))
            db.commit()
        rows = []
        for page in range(1, 6):
            result = self.journal(f'?page_size=7&page={page}')
            self.assertEqual(result['total'], 32)
            self.assertEqual(result['paid_expense_total'], 345.67)
            rows.extend(result['items'])
        self.assertEqual(len({(row['source'], row['id']) for row in rows}), 32)
        dates = [row['booking_date'] or row['created_at'][:10] for row in rows]
        self.assertEqual(dates, sorted(dates, reverse=True))
        first = self.journal('?page_size=7')['items']
        self.assertEqual(first, rows[:7])
        self.assertEqual(self.journal('?page_size=7&page=6')['items'], [])

    def test_source_kind_and_search_filters_keep_budget_totals(self):
        self.create(self.data(description='Telefon 50%_Netz'))
        with database.SessionLocal() as db:
            self.invoice(db, invoice_number='FIND-123', customer_name='Suchkunde', is_outgoing=True)
            self.invoice(db, description='Telefon 50%_Netz', amount=Decimal('5.00'))
            db.commit()
        totals = self.journal()
        for query, count in [
            ('?source=manual', 1), ('?source=invoice', 3), ('?kind=income', 1),
            ('?kind=expense&source=invoice', 2), ('?search=FIND-123', 1),
            ('?search=Suchkunde', 1), ('?search=50%25_Netz', 2), ('?search=not-found', 0),
        ]:
            result = self.journal(query)
            self.assertEqual(result['total'], count, query)
            for name in ['paid_expense_total', 'paid_income_total', 'open_expense_total', 'open_income_total']:
                self.assertEqual(result[name], totals[name], query)

    def test_journal_enforces_budget_access_and_still_shows_archived_budgets(self):
        self.assertEqual(self.journal(user='member')['total'], 1)
        self.assertFalse(self.journal(user='member')['can_book'])
        for user, budget in [('member', 2), ('outsider', 1), ('admin', 1)]:
            response = self.client.get(f'/api/v1/budgets/{budget}/journal', headers=self.headers(user))
            self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(self.client.get('/api/v1/budgets/1/journal').status_code, 401)
        with database.SessionLocal() as db:
            db.get(Budget, 1).is_archived = True
            db.commit()
        result = self.journal()
        self.assertTrue(result['is_archived'])
        self.assertEqual(result['total'], 1)

    def test_reassignment_and_payment_status_changes_are_reflected_without_new_entries(self):
        with database.SessionLocal() as db:
            row = self.invoice(db, InvoiceStatus.OUT_SENT_AWAITING_PAYMENT, is_outgoing=True)
            row_id = row.id
            db.commit()
        self.assertEqual(self.journal()['open_income_total'], 10)
        with database.SessionLocal() as db:
            row = db.get(Invoice, row_id)
            row.status = InvoiceStatus.OUT_PROCESS_CLOSED
            row.is_archived = True
            db.commit()
        result = self.journal()
        self.assertEqual(result['paid_income_total'], 10)
        self.assertEqual(result['open_income_total'], 0)
        self.assertEqual(result['total'], 2)
        with database.SessionLocal() as db:
            db.get(Invoice, row_id).budget_id = 2
            db.commit()
        self.assertEqual(self.journal()['paid_income_total'], 0)
        self.assertEqual(self.journal()['total'], 1)
        self.assertEqual(self.journal(budget=2)['paid_income_total'], 10)

    def test_empty_journal_and_invalid_filters(self):
        with database.SessionLocal() as db:
            db.add(Budget(id=3, name='Empty', org_unit_id=1, total_amount=0, remaining_amount=0))
            db.commit()
        result = self.journal(budget=3)
        self.assertEqual(result['total'], 0)
        self.assertEqual(result['items'], [])
        self.assertEqual(result['paid_expense_total'], 0)
        for query in ['?page=0', '?page_size=101', '?source=unknown', '?kind=unknown']:
            self.assertEqual(self.client.get('/api/v1/budgets/1/journal' + query, headers=self.headers()).status_code, 422)
