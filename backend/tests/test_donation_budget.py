"""Default donation budget, statement evidence and the January transition."""
from datetime import date
import unittest
from unittest.mock import patch
from uuid import uuid4

import database
from app.bank_examples import sample_csv, sample_xml
from core import budget_year
from models.audit import AuditEvent
from models.budget import Budget
from models.budget_booking import BudgetBooking
import test_api
from test_bank_import import DAY, ImportRequests, statement

BASE = '/api/v1/budgets/'


class DonationTests(ImportRequests, unittest.TestCase):
    fixture = test_api.APIRegressionTests
    setUpClass = classmethod(fixture.setUpClass.__func__)
    tearDownClass = classmethod(fixture.tearDownClass.__func__)
    headers = fixture.headers
    setUp = fixture.setUp

    def change(self, key, *, expected=None, enabled=True, user='treasurer', status=200, **extra):
        value = dict(is_donation_default=enabled, expected_donation_budget_id=expected, **extra)
        result = self.client.put(BASE+str(key), headers=self.headers(user), json=value)
        self.assertEqual(result.status_code, status, result.text)
        if status == 200:
            self.assertEqual(result.json()['is_donation_default'], enabled)

    def defaults(self):
        result = self.client.get(BASE, headers=self.headers('treasurer'))
        self.assertEqual(result.status_code, 200, result.text)
        return [b for b in result.json()['items'] if b['is_donation_default']]

    def test_create_replace_stale_form_clear_and_archive(self):
        self.change(1, user='member', status=403)
        response = self.client.post(BASE, headers=self.headers('treasurer'), json=dict(
            name='Spenden', start_date='2026-01-01', end_date='2026-12-31', org_unit_id=1,
            total_amount='0', is_donation_default=True))
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        self.assertEqual([b['id'] for b in self.defaults()], [key])
        self.assertEqual(self.client.patch(f'{BASE}{key}/archive',headers=self.headers('treasurer')).status_code,409)
        self.change(1, expected=key, name='Spenden 2026')
        self.change(2, expected=key, name='Veraltet', status=409)
        self.change(key, expected=key, enabled=False, status=409)
        self.assertEqual([b['id'] for b in self.defaults()], [1])
        self.change(1, expected=1, enabled=False)
        self.assertEqual(self.defaults(), [])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget,2).name,'Budget 2')
            self.assertEqual(db.query(AuditEvent).filter_by(action='budget.donation_default').count(),3)

    def test_csv_and_xml_override_and_reject_stale_proposal(self):
        content = sample_csv(DAY).encode()
        self.assertNotIn('donation_budget_id', self.preview(content)['rows'][3])
        self.change(1)
        row = self.preview(content)['rows'][3]
        self.assertEqual(row['donation_budget_id'], 1)
        self.assertEqual(self.preview(sample_xml(DAY).encode())['rows'][0]['donation_budget_id'], 1)
        self.change(2, expected=1)
        self.assertIn('error',self.confirm([self.manual(row)])[0])
        updated = self.preview(content)['rows'][3]
        self.assertEqual(updated['donation_budget_id'], 2)
        result = self.confirm([self.manual(updated)])
        self.assertEqual(result[0]['targets']['budget_id'],1)
        self.assertNotIn('donation_budget_id', self.preview(content)['rows'][3])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(BudgetBooking).one().budget_id,1)
            self.assertEqual(budget_year.year_policy(db).donation_budget_id,2)

    def test_purpose_and_direction_do_not_override_invoice_uncertainty_or_duplicates(self):
        self.change(1)
        cases = ['SPENDE für die Jugend', 'Weihnachtsspende', 'Freiwillige Zuwendung', 'Donation',
                 'keine Spende', 'Spendenbescheinigung', 'Erstattung Spende', 'Mitgliedsbeitrag und Spende',
                 'Zahlung TEST-1 Spende', 'Spende für Rechnung 11', 'Danke', 'Spende', 'Spende', 'Spende']
        raw = statement(*[(str(i+1) if i<11 else '-9' if i==11 else '49','Spender',purpose)
                          for i,purpose in enumerate(cases)])
        rows = self.preview(raw)['rows']
        self.assertEqual([r['position'] for r in rows if r.get('donation_budget_id')],[0,1,2,3])
        debit = statement(('95', 'Privat', 'Spende')).replace(b'Status',b'Status;Buchungstext').replace(
            b'gebucht',b'gebucht;SEPA-Lastschrift')
        self.assertNotIn('donation_budget_id',self.preview(debit)['rows'][0])
        self.assertNotIn('donation_budget_id',self.preview(debit.replace(b'SEPA-Lastschrift',b'Bargeldeinzahlung'))['rows'][0])

    def test_toggling_year_setting_preserves_donation_budget_but_not_others(self):
        self.change(1)
        path = '/api/v1/admin/budget-year'
        headers = self.headers('treasurer')
        first = self.client.put(path,headers=headers,json=dict(enabled=True,revision=1))
        self.assertEqual(first.status_code,200,first.text)
        with patch.object(budget_year, 'today', return_value=date(2027,1,1)):
            selected, = self.defaults()
            res = self.client.put(path,headers=headers,json=dict(enabled=False,revision=first.json()['revision']))
            self.assertEqual(res.status_code,200,res.text)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Budget,selected['id']).plan_status,'provisional')
                self.assertEqual(db.query(Budget).filter_by(previous_budget_id=2).one().plan_status,'carried')

    def test_rollover_even_when_disabled_and_only_statement_donations_are_allowed(self):
        self.change(1)
        with patch.object(budget_year, 'today', return_value=date(2027,1,2)):
            row = self.preview(statement(('87', 'Privat', 'Spende')).replace(b'03.11.26',b'01.01.27'))['rows'][0]
            key = row['donation_budget_id']
            self.assertNotEqual(key, 1)
            self.assertEqual([(b['id'],b['plan_status'],b['previous_budget_id']) for b in self.defaults()],
                             [(key,'provisional',1)])
            with database.SessionLocal() as db:
                self.assertFalse(budget_year.ensure_year(db))
                self.assertEqual(db.query(Budget).filter(budget_year.in_year(2027)).count(), 1)
                self.assertEqual(db.get(Budget,key).total_amount, 0)
            item = self.manual(row)
            item['manual']['budget_id'] = key
            direct = dict(item['manual'], request_id=str(uuid4()), kind='income', amount='87',
                          booking_date='2027-01-01', confirmed=True)
            del direct['budget_id']
            res = self.client.post(f'{BASE}{key}/bookings',headers=self.headers('treasurer'),json=direct)
            self.assertEqual(res.status_code,409,res.text)
            other = self.preview(statement(('18','Privat','Beitrag')).replace(b'03.11.26',b'01.01.27'))['rows'][0]
            self.assertIn('error',self.confirm([dict(item, token=other['token'])])[0])
            self.assertIn('targets',self.confirm([item])[0])
            self.change(key, enabled=False, expected=key)
            self.assertEqual(self.defaults(), [])
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Budget,key).outgoing_amount,87)
                self.assertNotEqual(db.get(Budget,key).plan_status,'released')

    def test_already_planned_following_year_keeps_its_amounts_and_becomes_default_once(self):
        self.change(1)
        with database.SessionLocal() as db:
            target, _ = budget_year.successor(db, db.get(Budget,1),2027,'released')
            target.name = 'Neue Bezeichnung'
            target.total_amount = target.remaining_amount = 321
            db.commit()
        with patch.object(budget_year, 'today', return_value=date(2027,1,1)):
            for _ in range(2):
                selected, = self.defaults()
                self.assertEqual((selected['name'],selected['total_amount'],selected['plan_status']),
                                 ('Neue Bezeichnung',321,'released'))
