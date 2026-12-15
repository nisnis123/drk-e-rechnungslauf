"""Budget plans allow zero expenses and income without weakening money validation."""
from decimal import Decimal
import unittest

import test_api as fixture
from invoice_fixture_ids import invoice_fixture_id
import database
from models.budget import Budget
from models.user_org_unit import UserOrgUnit


class BudgetAmountsAPI(unittest.TestCase):
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers

    def data(self, **changes):
        return dict(name='Mitgliedsbeiträge', description='Jahresplanung', org_unit_id=1,
                    start_date='2026-01-01T00:00:00Z', end_date='2026-12-31T23:59:59Z',
                    total_amount='0.00', outgoing_target='0.00') | changes

    def create(self, **changes):
        return self.client.post('/api/v1/budgets/', headers=self.headers('treasurer'),
                                json=self.data(**changes))

    def assert_amounts(self, response, total, income):
        body = response.json()
        self.assertEqual(body['total_amount'], float(total))
        self.assertEqual(body['remaining_amount'], float(total))
        self.assertEqual(body['outgoing_target'], float(income))
        self.assertEqual(body['usage_percentage'], None if Decimal(total) == 0 else 0)
        with database.SessionLocal() as db:
            budget = db.get(Budget, body['id'])
            self.assertEqual(budget.total_amount, Decimal(total))
            self.assertEqual(budget.remaining_amount, Decimal(total))
            self.assertEqual(budget.outgoing_target, Decimal(income))

    def test_create_and_read_income_only_empty_and_cent_budgets(self):
        # Include the normal notification path; the fixture disables mail delivery.
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()
        for total, income in [('0.00', '1250.50'), ('0.00', '0.00'), ('0.01', '0.00')]:
            with self.subTest(total=total, income=income):
                response = self.create(total_amount=total, outgoing_target=income)
                self.assertEqual(response.status_code, 201, response.text)
                self.assert_amounts(response, total, income)
                loaded = self.client.get(f"/api/v1/budgets/{response.json()['id']}",
                                         headers=self.headers('treasurer'))
                self.assertEqual(loaded.status_code, 200, loaded.text)
                self.assert_amounts(loaded, total, income)

    def test_update_plan_to_zero_and_keep_zero_on_later_edits(self):
        created = self.create(total_amount='100.00', outgoing_target='500.00')
        self.assertEqual(created.status_code, 201, created.text)
        path = f"/api/v1/budgets/{created.json()['id']}"
        for payload, income in [({'total_amount': '0.00'}, '500.00'),
                                ({'total_amount': '0.00', 'outgoing_target': '0.00'}, '0.00'),
                                ({'description': 'Keine Planung in diesem Jahr'}, '0.00')]:
            with self.subTest(payload=payload):
                response = self.client.put(path, headers=self.headers('treasurer'), json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                self.assert_amounts(response, '0.00', income)

    def test_create_and_update_still_reject_invalid_amounts(self):
        for field in ['total_amount', 'outgoing_target']:
            for value in ['-0.01', '0.001', 'NaN', 'Infinity', '1000000000000']:
                with self.subTest(field=field, value=value):
                    created = self.create(**{field: value})
                    self.assertEqual(created.status_code, 422, created.text)
                    updated = self.client.put('/api/v1/budgets/1', headers=self.headers('treasurer'),
                                              json={field: value})
                    self.assertEqual(updated.status_code, 422, updated.text)

    def test_overdrawn_budget_can_be_read_in_list_and_detail(self):
        response = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers('treasurer'),
                                   json={'amount': '10025.67'})
        self.assertEqual(response.status_code, 200, response.text)
        for path in ['/api/v1/budgets/', '/api/v1/budgets/1']:
            with self.subTest(path=path):
                response = self.client.get(path, headers=self.headers('treasurer'))
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                budget = next(item for item in body['items'] if item['id'] == 1) if 'items' in body else body
                self.assertEqual(budget['remaining_amount'], -25.67)
                self.assertGreater(budget['usage_percentage'], 100)

    def test_reducing_plan_below_booked_expenses_keeps_budget_editable(self):
        for total in ['99.99', '0.00']:
            with self.subTest(total=total):
                response = self.client.put('/api/v1/budgets/1', headers=self.headers('treasurer'),
                                           json={'total_amount': total})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['remaining_amount'], float(Decimal(total) - 100))
        response = self.client.put('/api/v1/budgets/1', headers=self.headers('treasurer'),
                                   json={'description': 'Ausgaben ohne Planbudget'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['remaining_amount'], -100)
        for action, archived in [('archive', True), ('reactivate', False)]:
            with self.subTest(action=action):
                response = self.client.patch(f'/api/v1/budgets/1/{action}', headers=self.headers('treasurer'))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['remaining_amount'], -100)
                self.assertEqual(response.json()['is_archived'], archived)
