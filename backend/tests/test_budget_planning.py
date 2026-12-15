"""Cross-year journal reconciliation and treasury planning on the authenticated API."""
from datetime import date
from decimal import Decimal
import unittest

import database
import test_budget_rollover_review as review
from core.budget_journal import budget_payment_totals, read_budget_journal
from models.budget import Budget
from models.invoice import Invoice, InvoiceYearShare


class BudgetPlanningTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(review.BudgetRolloverReview.setUpClass.__func__)
    tearDownClass = classmethod(review.BudgetRolloverReview.tearDownClass.__func__)
    setUp = review.BudgetRolloverReview.setUp
    headers = review.BudgetRolloverReview.headers
    make_invoice = review.BudgetRolloverReview.make_invoice
    outgoing = review.BudgetRolloverReview.outgoing
    version = review.BudgetRolloverReview.version
    settle = review.BudgetRolloverReview.settle
    step = review.BudgetRolloverReview.step
    planning = review.BudgetRolloverReview.planning
    save = review.BudgetRolloverReview.save

    enable_before_new_year = review.BudgetRolloverReview.enable_before_new_year
    configure = review.BudgetRolloverReview.configure
    incoming = review.BudgetRolloverReview.incoming

    def test_board_approval_remains_visible_after_the_next_years_payment(self):
        old = self.enable_before_new_year()
        response = self.incoming(old)
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        self.assertEqual(self.step(key).status_code, 200)
        path = f'/api/v1/invoices/{key}/budget-control'
        approved = self.client.post(path + '/approve', headers=self.headers('admin'), json={
            'expected_invoice_version': self.version(key), 'reason': 'Vorläufiger Haushalt'})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.day.return_value = date(2028, 1, 1)
        result = self.step(key, 'treasurer')
        self.assertEqual(result.status_code, 200, result.text)
        history = self.client.get(path, headers=self.headers('treasurer')).json()['history']
        self.assertEqual([(h['budget_id'], h['reason']) for h in history], [(old, 'Vorläufiger Haushalt')])

    def test_partial_december_payments_stay_in_december_after_january_closure(self):
        self.day.return_value = review.OLD
        self.assertEqual(self.step().status_code, 200)
        outgoing = self.outgoing()
        for key in (review.INCOMING, outgoing):
            response = self.settle(key, review.OLD, '33.33')
            self.assertEqual(response.status_code, 200, response.text)
        self.day.return_value = review.NEW
        for key, amount in [(review.INCOMING, '66.67'), (outgoing, '85.67')]:
            response = self.settle(key, review.NEW, amount)
            self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            old = db.get(Budget, 1)
            current = db.get(Budget, db.get(Invoice, outgoing).budget_id)
            self.assertEqual(db.query(InvoiceYearShare).count(), 2)
            totals = budget_payment_totals(db, [old.id,current.id])
            for budget, expense, income, day in [(old, '33.33', '33.33', review.OLD), (current, '66.67', '85.67', review.NEW)]:
                self.assertEqual(budget.outgoing_amount, Decimal(income))
                self.assertEqual(budget.total_amount - budget.remaining_amount, Decimal(expense))
                self.assertEqual(totals[budget.id]['paid_income_total'], Decimal(income))
                self.assertEqual(totals[budget.id]['paid_expense_total'], Decimal(expense))
                journal = read_budget_journal(db, budget.id, page=1, page_size=20)
                self.assertEqual({row.booking_date for row in journal['items']}, {day})

    def test_year_options_and_no_pagination_in_plan(self):
        result = self.client.get('/api/v1/budget-plans/years', headers=self.headers('treasurer'))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['current_year'], 2027)
        self.assertIn(2026, result.json()['years'])
        data = self.planning()
        data['rows'] = [dict(name=f'Budget {index:03}', org_unit_id=1, total_amount='1.23',
                             outgoing_target='2.34') for index in reversed(range(105))]
        saved = self.save(data)
        self.assertEqual(saved.status_code, 200, saved.text[:300])
        self.assertEqual(len(saved.json()['draft']['rows']), 105)
        self.assertFalse(saved.json()['rows'])
        result = self.save(self.planning(draft=True), release=True)
        self.assertEqual(result.status_code, 200, result.text[:300])
        self.assertEqual([r['name'] for r in result.json()['rows']], [f'Budget {i:03}' for i in range(105)])
