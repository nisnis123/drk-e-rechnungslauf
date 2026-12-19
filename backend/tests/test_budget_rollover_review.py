"""Calendar-boundary regressions through the authenticated invoice and budget APIs."""
from datetime import date, datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser
import unittest
from unittest.mock import patch
from uuid import uuid4

import database
import test_notifications as notifications
import test_outgoing_cancellation as fixtures
from core import budget_year
from core.budget_distribution import amounts
from core.budget_journal import budget_payment_totals
from core.invoice_routing import targets
from core.mailbox_import import matching_rules
from invoice_fixture_ids import invoice_fixture_id
from models.audit import BudgetEntry
from models.budget import Budget
from models.budget_monitoring import BudgetLimitApproval, BudgetMonitoringPolicy
from models.invoice import Invoice, InvoiceStatus
from models.invoice_correction import InvoiceSettlement
from models.mailbox import InboxRule
from models.notifications import NotificationEvent
from models.process import ProcessHead, ProcessVersion
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows


OLD = date(2026, 12, 31)
NEW = date(2027, 1, 1)
INCOMING = invoice_fixture_id(1)
CONFIG = '/api/v1/admin/budget-year'
BUDGETS = '/api/v1/budgets'
PLAN = '/api/v1/budget-plans/2027'


class BudgetRolloverReview(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixtures.OutgoingCancellationTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.OutgoingCancellationTests.tearDownClass.__func__)
    headers = fixtures.OutgoingCancellationTests.headers
    make_invoice = fixtures.OutgoingCancellationTests.make_invoice
    outgoing = fixtures.OutgoingCancellationTests.outgoing
    version = fixtures.OutgoingCancellationTests.version

    def setUp(self):
        fixtures.OutgoingCancellationTests.setUp(self)
        self.day = self.enterContext(patch.object(budget_year, 'today', return_value=NEW))
        with database.SessionLocal() as db:
            for budget in db.query(Budget):
                budget.start_date = datetime(2026, 1, 1)
                budget.end_date = datetime(2026, 12, 31, 23, 59, 59)
            for row in db.query(Invoice):
                row.created_at = row.invoice_date = datetime(2026, 12, 15)
                db.add(BudgetEntry(budget_id=row.budget_id, invoice_id=row.id,
                                   incoming_delta=row.amount, reason='invoice.reserve'))
            db.commit()

    def step(self, key=INCOMING, actor='member', **extra):
        with database.SessionLocal() as db:
            step = db.query(Workflows).filter_by(invoice_id=key, completed=False).order_by(
                Workflows.step_position).first()
            body = dict(expected_invoice_version=db.get(Invoice, key).version,
                        expected_step_id=step.step_id, expected_step_position=step.step_position)
        return self.client.post(f'/api/v1/workflows/invoice/{key}/execute',
                                headers=self.headers(actor), json=body | extra)

    def paid(self, key, day, actor='treasurer'):
        headers = self.headers(actor) | {'If-Match': str(self.version(key))}
        return self.client.post(f'/api/v1/workflows/invoice/{key}/paid', headers=headers,
                                json={'payment_date': day.isoformat()})

    def settle(self, key, day, amount):
        return self.client.post(f'/api/v1/invoice-corrections/invoice/{key}/settle',
                                headers=self.headers('treasurer'), json=dict(
                                    kind='payment', amount=amount, booking_date=day.isoformat(),
                                    evidence='Kontoauszug geprüft', expected_invoice_version=self.version(key)))

    def incoming(self, budget, actor='member', **extra):
        body = dict(invoice_number=str(uuid4()), amount='0.01', description='Beitrag',
                    currency='EUR', is_outgoing=False, budget_id=budget, invoice_date='2026-12-30')
        return self.client.post('/api/v1/invoices/', headers=self.headers(actor), json=body | extra)

    def copy(self, **options):
        return self.client.post(BUDGETS + '/copy-year', headers=self.headers('treasurer'),
                                json=dict(source_year=2026, target_year=2027) | options)

    def configure(self, actor='treasurer', enabled=True, revision=1):
        return self.client.put(CONFIG, headers=self.headers(actor),
                               json={'enabled': enabled, 'revision': revision})

    def planning(self, *, draft=False):
        response = self.client.get(PLAN, headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        if draft:
            data['rows'] = data['draft']['rows']
        return {key: data[key] for key in ('rows', 'revision', 'fingerprint')}

    def save(self, data, release=False, actor='treasurer'):
        return self.client.put(PLAN, headers=self.headers(actor), json=data | {'release': release})

    def enable_before_new_year(self):
        self.day.return_value = OLD
        response = self.configure()
        self.assertEqual(response.status_code, 200, response.text)
        self.day.return_value = NEW
        with database.SessionLocal() as db:
            budget_year.ensure_year(db)
            db.commit()
            return db.query(Budget).filter_by(previous_budget_id=1).one().id

    @staticmethod
    def signed_process():
        with database.SessionLocal() as db:
            head = db.get(ProcessHead, 1)
            version = db.get(ProcessVersion, head.active_id)
            return (head.active_id, head.draft_id, head.revision, version.signature,
                    version.document, db.query(ProcessVersion).count())

    def test_only_admin_and_treasury_can_change_policy_without_resigning_process(self):
        before = self.signed_process()
        for actor in ['member', 'outsider']:
            self.assertEqual(self.configure(actor).status_code, 403)
        for actor in ['treasurer', 'admin']:
            result = self.client.get(CONFIG, headers=self.headers(actor))
            self.assertEqual(result.status_code, 200, result.text)
            self.assertFalse(result.json()['enabled'])
        changed = self.configure('admin')
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertTrue(changed.json()['enabled'])
        self.assertEqual(self.configure(enabled=False).status_code, 409)
        reset = self.configure(enabled=False, revision=changed.json()['revision'])
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertFalse(reset.json()['enabled'])
        self.assertEqual(self.signed_process(), before)

    def test_prior_year_remains_readable_but_old_invoice_date_cannot_reopen_intake(self):
        admin = self.headers('treasurer')
        self.assertEqual(self.client.get(BUDGETS + '/1', headers=admin).status_code, 200)
        path = '/api/v1/budget-plans/2026'
        historical = self.client.get(path, headers=admin)
        self.assertEqual(historical.status_code, 200, historical.text)
        prior = {field: historical.json()[field] for field in ('rows', 'revision', 'fingerprint')}
        for release in (True, False):
            rejected = self.client.put(path, headers=admin, json=prior | {'release': release})
            self.assertEqual(rejected.status_code, 409, rejected.text)
        for actor in ['member', 'treasurer']:
            blocked = self.incoming(1, actor)
            self.assertIn(blocked.status_code, (403, 409, 422), blocked.text)
        for method, suffix, values in [('PUT', '', {'total_amount': '1'}), ('PATCH', '/archive', {})]:
            response = self.client.request(method, BUDGETS + '/1' + suffix, headers=admin, json=values)
            self.assertIn(response.status_code, (403, 409, 422), response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.query(BudgetEntry).count(), 2)
            budget = db.get(Budget, 1)
            self.assertEqual((budget.total_amount, budget.remaining_amount, budget.is_archived), (10000, 9900, False))

    def test_calendar_boundary_with_berlin_offset_stays_in_requested_plan(self):
        body = dict(name='Mitgliedsbeiträge', org_unit_id=1, total_amount='123.45',
                    start_date='2027-01-01T00:00:00+01:00', end_date='2027-12-31T23:59:59+01:00')
        created = self.client.post(BUDGETS + '/', headers=self.headers('treasurer'), json=body)
        self.assertEqual(created.status_code, 201, created.text)
        key = created.json()['id']
        self.assertEqual(created.json()['start_date'][:10], NEW.isoformat())
        self.assertTrue(created.json()['is_active'])
        updated = self.client.put(f'{BUDGETS}/{key}', headers=self.headers('treasurer'),
                                  json={'start_date': body['start_date']})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual([r['id'] for r in self.planning()['rows']], [key])

    def test_copy_both_modes_and_repeated_runs_preserve_single_successor(self):
        copied = self.copy(copy_active_only=False)
        self.assertEqual(copied.status_code, 200, copied.text)
        self.assertEqual(copied.json()['budgets_copied'], 2, copied.text)
        with database.SessionLocal() as db:
            b = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual((b.total_amount, b.remaining_amount, b.outgoing_amount, b.outgoing_target),
                             (10000, 10000, 0, 500))
            b.name = 'Neuer Name'
            db.commit()
        repeated = self.copy()
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json()['budgets_copied'], 0, repeated.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Budget).count(), 4)
            self.assertEqual(db.query(Budget).filter_by(previous_budget_id=1).one().name, 'Neuer Name')

    def test_bookable_list_and_outgoing_number_follow_provisional_availability(self):
        self.day.return_value = OLD
        self.assertEqual(self.configure().status_code, 200)
        self.day.return_value = NEW
        # The worker may not have run when the first user opens the application.
        budgets = self.client.get(BUDGETS + '/?is_active=true&is_archived=false', headers=self.headers())
        self.assertEqual(budgets.status_code, 200, budgets.text)
        self.assertEqual(budgets.json()['total'], 1)
        budget = budgets.json()['items'][0]
        self.assertEqual((budget['plan_status'], budget['previous_budget_id']), ('provisional', 1))
        for key, expected in [(1, 409), (budget['id'], 200)]:
            number = self.client.post('/api/v1/outgoing/number', headers=self.headers(),
                                      json=dict(budget_id=key, key=str(uuid4()), invoice_date=NEW.isoformat()))
            self.assertEqual(number.status_code, expected, number.text)

    def test_manual_expense_cannot_bypass_historical_or_provisional_controls(self):
        current = self.enable_before_new_year()
        for key, day in [(1, OLD), (current, NEW)]:
            path = f'{BUDGETS}/{key}/bookings'
            body = dict(request_id=str(uuid4()), kind='expense', amount='0.01', booking_date=day.isoformat(),
                        payment_method='cash', description='Kleine Ausgabe', counterparty='Verein',
                        reference='Kassenbuch', authorization_reference='Kassenbeleg', confirmed=True)
            for actor in ('member', 'treasurer'):
                rejected = self.client.post(path, headers=self.headers(actor), json=body)
                self.assertIn(rejected.status_code, (403, 409), rejected.text)
                for endpoint in ('bookings', 'journal'):
                    response = self.client.get(f'{BUDGETS}/{key}/{endpoint}', headers=self.headers(actor))
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertFalse(response.json()['can_book'])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertEqual(db.get(Budget, current).remaining_amount, 0)
            self.assertEqual(db.query(BudgetEntry).count(), 2)

    def test_release_orders_by_hierarchy_then_name_and_rechecks_delete_before_commit(self):
        self.assertEqual(self.copy().status_code, 200)
        plan = self.planning()
        # Unit 1 (A) is a child of unit 3 (Leitung), unit 2 (B) is a separate root.
        for unit, name in [(3, 'Zentrale'), (1, 'Anschaffungen')]:
            plan['rows'].append(dict(name=name, org_unit_id=unit, total_amount='50.00', action='keep'))
        release = self.save(plan, release=True)
        self.assertEqual(release.status_code, 200, release.text)
        editing = self.planning()
        rows = editing['rows']
        self.assertEqual([(r['org_unit_id'], r['name']) for r in rows],
                         [(2, 'Budget 2'), (3, 'Zentrale'), (1, 'Anschaffungen'), (1, 'Budget 1')])
        self.assertTrue(all(r['can_delete'] for r in rows))
        disposable, booked = rows[0], rows[-1]
        disposable['action'] = booked['action'] = 'delete'
        created = self.incoming(booked['id'])
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.save(editing, release=True).status_code, 409)
        retry = self.planning()
        self.assertEqual(len(retry['rows']), 4)
        self.assertFalse(retry['rows'][-1]['can_delete'])
        retry['rows'][0]['action'] = 'delete'
        retry['rows'][-1]['action'] = 'archive'
        released = self.save(retry, release=True)
        self.assertEqual(released.status_code, 200, released.text)
        with database.SessionLocal() as db:
            self.assertIsNone(db.get(Budget, disposable['id']))
            self.assertTrue(db.get(Budget, booked['id']).is_archived)
            self.assertEqual(db.get(Invoice, created.json()['id']).budget_id, booked['id'])

    def test_split_and_reassignment_cannot_sneak_in_old_budget(self):
        self.assertEqual(self.copy().json()['budgets_copied'], 2)
        with database.SessionLocal() as db:
            current = db.query(Budget).filter_by(previous_budget_id=1).one().id
        split = [dict(position='manual:split', description='Anteil', amount='1.00',
                      shares=[dict(budget_id=1, amount='1.00')])]
        result = self.incoming(current, amount='2.00', budget_distribution=split)
        self.assertIn(result.status_code, (403, 409, 422), result.text)
        valid = self.incoming(current, amount='2.00')
        self.assertEqual(valid.status_code, 201, valid.text)
        path = '/api/v1/invoices/' + valid.json()['id']
        for suffix, payload in [('', {'budget_id': 1}), ('', {'budget_distribution': split}),
                                ('/assignment', {'budget_id': 1, 'reason': 'Vorgang weiterleiten'})]:
            update = self.client.put(path + suffix, json=payload, headers=self.headers('treasurer'))
            self.assertIn(update.status_code, (403, 409, 422), update.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertEqual(db.get(Budget, current).remaining_amount, 9998)
            self.assertEqual(db.get(Invoice, valid.json()['id']).version, 1)

    def test_existing_invoice_allows_description_correction_but_no_new_charge(self):
        path = f'/api/v1/invoices/{INCOMING}'
        editable = self.client.put(path, headers=self.headers(), json={'description': 'Beleg ergänzt'})
        self.assertEqual(editable.status_code, 200, editable.text)
        for field in ('amount', 'payment_amount'):
            denied = self.client.put(path, headers=self.headers() | {'If-Match': str(self.version(INCOMING))},
                                     json={field: '204.60'})
            self.assertEqual(denied.status_code, 409, denied.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, INCOMING)
            self.assertEqual((row.description, row.amount, row.payment_amount), ('Beleg ergänzt', 100, None))
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)

    def test_only_payment_step_of_existing_invoice_may_be_backdated_by_treasurer(self):
        invalid = self.step(payment_date=OLD.isoformat())
        self.assertIn(invalid.status_code, (403, 409, 422), invalid.text)
        self.assertEqual(self.step().status_code, 200)
        for invalid_day in ('2025-12-31', '2026-12-14', '2027-01-02'):
            denied = self.step(actor='treasurer', payment_date=invalid_day)
            self.assertIn(denied.status_code, (409, 422), denied.text)
        self.assertEqual(self.paid(INCOMING, OLD, 'member').status_code, 403)
        self.assertEqual(self.version(INCOMING), 2)
        result = self.step(actor='treasurer', payment_date=OLD.isoformat())
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, INCOMING)
            self.assertEqual((row.budget_id, row.status, row.payment_date), (1, InvoiceStatus.PAID, OLD))
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertEqual(db.query(Budget).count(), 2)

    def test_old_document_from_january_intake_cannot_be_paid_in_prior_year(self):
        self.assertEqual(self.copy().status_code, 200)
        with database.SessionLocal() as db:
            current = db.query(Budget).filter_by(previous_budget_id=1).one().id
        response = self.incoming(current)
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        self.assertEqual(self.step(key).status_code, 200)
        for denied in [self.step(key, 'treasurer', payment_date=OLD.isoformat()),
                       self.settle(key, OLD, '0.01')]:
            self.assertIn(denied.status_code, (409, 422), denied.text)
        with database.SessionLocal() as db:
            self.assertIsNone(db.get(Invoice, key).payment_date)
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=key).count(), 0)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)

    def test_incoming_payment_moves_reservation_once_and_blocks_new_intake(self):
        self.assertEqual(self.step().status_code, 200)
        paid = self.step(actor='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        self.assertEqual(self.paid(INCOMING, NEW).status_code, 409)
        with database.SessionLocal() as db:
            row = db.get(Invoice, INCOMING)
            self.assertEqual((row.status, row.payment_date), (InvoiceStatus.PAID, NEW))
            successor = db.query(Budget).filter_by(previous_budget_id=1).one()
            current = successor.id
            self.assertEqual(row.budget_id, current)
            self.assertEqual((successor.plan_status, successor.total_amount, successor.remaining_amount,
                              successor.outgoing_target), ('carried', 0, -100, 0))
            self.assertEqual(db.get(Budget, 1).remaining_amount, 10000)
            entries = db.query(BudgetEntry).filter_by(invoice_id=INCOMING).all()
            self.assertEqual(sum(e.incoming_delta for e in entries if e.budget_id == 1), 0)
            self.assertEqual(sum(e.incoming_delta for e in entries if e.budget_id == current), 100)
            self.assertNotIn(current, [r['id'] for r in targets(db)])
            self.assertEqual(budget_payment_totals(db, [current])[current]['paid_expense_total'], 100)
        journal = self.client.get(f'{BUDGETS}/{current}/journal', headers=self.headers('treasurer'))
        self.assertEqual(journal.status_code, 200, journal.text)
        self.assertEqual(journal.json()['items'][0]['booking_date'], NEW.isoformat())
        denied = self.incoming(current)
        self.assertIn(denied.status_code, (403, 409, 422), denied.text)
        self.assertEqual(self.copy().status_code, 200)
        with database.SessionLocal() as db:
            b = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual(b.id, current)
            self.assertEqual(b.total_amount - b.remaining_amount, 100)

    def test_draft_does_not_authorize_carried_budget_and_release_preserves_ledger(self):
        self.assertEqual(self.step().status_code, 200)
        self.assertEqual(self.step(actor='treasurer').status_code, 200)
        request = self.planning()
        self.assertEqual(len(request['rows']), 1)
        row = request['rows'][0]
        current = row['id']
        self.assertEqual(row['previous_budget_id'], 1)
        row.update(name='Plan 2027', total_amount='320.15', outgoing_target='500.41')
        self.assertEqual(self.save(request, release=True, actor='member').status_code, 403)
        self.assertEqual(self.save(request | {'rows': [row | {'action': 'delete'}]}, release=True).status_code, 409)
        saved = self.save(request)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.save(request, release=True).status_code, 409)
        with database.SessionLocal() as db:
            b = db.get(Budget, current)
            self.assertEqual((b.plan_status, b.total_amount, b.remaining_amount), ('carried', 0, -100))
            self.assertFalse(db.query(NotificationEvent).filter(
                NotificationEvent.kind.in_(['budget_created', 'budget_updated'])).first())
        self.assertIn(self.incoming(current).status_code, (403, 409, 422))
        draft = self.planning(draft=True)
        self.assertEqual(draft['rows'][0]['name'], 'Plan 2027')
        released = self.save(draft, release=True)
        self.assertEqual(released.status_code, 200, released.text)
        with database.SessionLocal() as db:
            b = db.get(Budget, current)
            self.assertEqual((b.name, b.plan_status), ('Plan 2027', 'released'))
            self.assertEqual((b.total_amount, b.remaining_amount, b.outgoing_target),
                             (Decimal('320.15'), Decimal('220.15'), Decimal('500.41')))
            self.assertTrue(db.query(NotificationEvent).filter(
                NotificationEvent.kind.in_(['budget_created', 'budget_updated'])).first())
        self.assertEqual(self.incoming(current).status_code, 201)

    def test_payment_while_drafting_requires_reloading_and_reusing_successor(self):
        request = self.planning()
        self.assertEqual(request['rows'], [])
        request['rows'].append(dict(id=None, previous_budget_id=1, name='Geänderte Bezeichnung',
                                    org_unit_id=1, total_amount='55.55', outgoing_target='5.30', action='keep'))
        saved = self.save(request)
        self.assertEqual(saved.status_code, 200, saved.text)
        stale = self.planning(draft=True)
        self.assertEqual(self.step().status_code, 200)
        paid = self.step(actor='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        self.assertEqual(self.save(stale, release=True).status_code, 409)
        refreshed = self.planning()
        self.assertEqual(len(refreshed['rows']), 1)
        draft = self.planning(draft=True)['rows'][0]
        self.assertEqual(draft['name'], 'Geänderte Bezeichnung')
        self.assertEqual(draft['previous_budget_id'], refreshed['rows'][0]['previous_budget_id'])
        refreshed['rows'][0] = draft | {'id': refreshed['rows'][0]['id']}
        accepted = self.save(refreshed, release=True)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        with database.SessionLocal() as db:
            b = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual(db.get(Invoice, INCOMING).budget_id, b.id)
            self.assertEqual((b.total_amount, b.remaining_amount), (Decimal('55.55'), Decimal('-44.45')))

    def test_multi_budget_carry_preserves_approval_evidence_and_remaining_balances(self):
        self.day.return_value = OLD
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=4, org_unit_id=2).one().responsible = True
            db.commit()
        split = [dict(position='manual:split', description='Einkauf', amount='0.07',
                      shares=[dict(budget_id=1, amount='0.02'), dict(budget_id=2, amount='0.05')])]
        response = self.incoming(1, 'treasurer', amount='0.11', budget_distribution=split)
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        for user in ('member', 'outsider'):
            approved = self.step(key, user)
            self.assertEqual(approved.status_code, 200, approved.text)
        self.day.return_value = NEW
        paid = self.step(key, 'treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, key)
            mapping = {b.previous_budget_id: b for b in db.query(Budget) if b.previous_budget_id}
            self.assertEqual(set(mapping), {1, 2})
            self.assertEqual(row.budget_id, mapping[1].id)
            self.assertEqual(amounts(row), {mapping[1].id: Decimal('0.06'), mapping[2].id: Decimal('0.05')})
            self.assertEqual({s['budget_id'] for s in row.budget_distribution[0]['shares']}, set(amounts(row)))
            self.assertEqual({a.approved_by for a in row.budget_allocations}, {1, 4})
            for old_id, successor in mapping.items():
                self.assertEqual(db.get(Budget, old_id).remaining_amount, 9900)
                self.assertEqual(successor.remaining_amount, -amounts(row)[successor.id])

    def test_outgoing_paid_and_settlement_routes_respect_the_actual_payment_year(self):
        self.day.return_value = OLD
        earlier, later = self.outgoing(), self.outgoing()
        self.day.return_value = NEW
        old_payment = self.paid(earlier, OLD)
        self.assertEqual(old_payment.status_code, 200, old_payment.text)
        new_payment = self.settle(later, NEW, '119.00')
        self.assertEqual(new_payment.status_code, 200, new_payment.text)
        with database.SessionLocal() as db:
            b = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual((b.plan_status, b.outgoing_target, b.outgoing_amount), ('carried', 0, 119))
            self.assertEqual(db.get(Budget, 1).outgoing_amount, 119)
            for key, budget, day in [(earlier, 1, OLD), (later, b.id, NEW)]:
                row = db.get(Invoice, key)
                self.assertEqual((row.status, row.budget_id, row.payment_date), (InvoiceStatus.PAID, budget, day))
                self.assertEqual(budget_payment_totals(db, [budget])[budget]['paid_income_total'], 119)
            settlement = db.query(InvoiceSettlement).filter_by(invoice_id=later).one()
            self.assertEqual((settlement.booking_date, settlement.amount), (NEW, 119))

    def test_partial_payment_cannot_backdate_or_leave_duplicate_reservations(self):
        self.assertEqual(self.step().status_code, 200)
        self.assertEqual(self.settle(INCOMING, OLD, '33.33').status_code, 422)
        self.assertEqual(self.settle(INCOMING, NEW, '33.33').status_code, 200)
        # A final payment cannot precede a partial payment already recorded in January.
        self.assertEqual(self.settle(INCOMING, OLD, '66.67').status_code, 422)
        with database.SessionLocal() as db:
            row = db.get(Invoice, INCOMING)
            self.assertEqual((row.payment_date, row.cash_paid_amount), (None, Decimal('33.33')))
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=INCOMING).count(), 1)
        paid = self.settle(INCOMING, NEW, '66.67')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, INCOMING)
            successor = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual((row.status, row.budget_id, row.payment_date), (InvoiceStatus.PAID, successor.id, NEW))
            self.assertEqual((db.get(Budget, 1).remaining_amount, successor.remaining_amount), (10000, -100))
            payments = db.query(InvoiceSettlement).filter_by(invoice_id=INCOMING).all()
            self.assertEqual(sorted(p.amount for p in payments), [Decimal('33.33'), Decimal('66.67')])

    def test_automatic_copy_is_idempotent_and_does_not_inherit_usage_or_archives(self):
        with database.SessionLocal() as db:
            db.get(Budget, 2).is_archived = True
            db.commit()
        current = self.enable_before_new_year()
        for _ in range(2):
            with database.SessionLocal() as db:
                budget_year.ensure_year(db)
                db.commit()
                self.assertEqual(db.query(Budget).count(), 3)
                b = db.get(Budget, current)
                self.assertEqual((b.plan_status, b.total_amount, b.remaining_amount, b.outgoing_target,
                                  b.outgoing_amount), ('provisional', 0, 0, 0, 0))
                self.assertEqual((b.start_date.date(), b.end_date.date()), (NEW, date(2027, 12, 31)))
                self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)

    def test_planned_and_renamed_successor_survives_rollover_and_late_payment(self):
        self.day.return_value = OLD
        self.assertEqual(self.configure().status_code, 200)
        plan = self.planning()
        plan['rows'].append(dict(previous_budget_id=1, org_unit_id=1, name='Sommerlager',
                                 total_amount='325.79', outgoing_target='500.00'))
        release = self.save(plan, release=True)
        self.assertEqual(release.status_code, 200, release.text)
        current = release.json()['rows'][0]['id']
        self.assertIn(self.incoming(current).status_code, (403, 409, 422))
        rule = str(uuid4())
        with database.SessionLocal() as db:
            db.add(InboxRule(id=rule, label='Lager', sender='provider@example.org',
                             buyer_reference='VEREIN', budget_id=1, created_at=datetime(2026, 12, 31)))
            db.commit()
        self.day.return_value = NEW
        self.assertEqual(len(self.planning()['rows']), 2)
        self.assertEqual(self.step().status_code, 200)
        paid = self.step(actor='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        self.assertEqual(self.copy().json()['budgets_copied'], 0)
        with database.SessionLocal() as db:
            b = db.query(Budget).filter_by(previous_budget_id=1).one()
            self.assertEqual((b.id, b.name, b.plan_status), (current, 'Sommerlager', 'released'))
            self.assertEqual((b.total_amount, b.remaining_amount), (Decimal('325.79'), Decimal('225.79')))
            self.assertEqual(db.get(InboxRule, rule).budget_id, current)
            self.assertEqual(db.get(Invoice, INCOMING).budget_id, current)

    def test_berlin_midnight_excludes_prior_budgets_from_routing(self):
        current = self.enable_before_new_year()
        # 00:30 in Berlin is still 23:30 UTC on 31 December.
        utc = datetime(2026, 12, 31, 23, 30)
        with database.SessionLocal() as db, patch('core.local_ai.utcnow', return_value=utc), \
                patch('core.mailbox_import.utcnow', return_value=utc):
            for key in [1, current]:
                db.add(InboxRule(id=str(uuid4()), label='Verein', sender='provider@example.org',
                                 buyer_reference='VEREIN', budget_id=key, created_at=utc))
            db.commit()
            candidates = {r['id'] for r in targets(db)}
            self.assertIn(current, candidates)
            self.assertTrue(candidates.isdisjoint({1, 2}))
            self.assertEqual([r.budget_id for r in matching_rules(db, 'provider@example.org', 'VEREIN')], [current])

    def test_provisional_cent_requires_board_even_with_every_traffic_light_disabled(self):
        current = self.enable_before_new_year()
        with database.SessionLocal() as db:
            rules = db.get(BudgetMonitoringPolicy, 1)
            rules.enabled = rules.red_enabled = False
            db.get(Budget, current).monitoring_enabled = False
            db.commit()
        response = self.incoming(current)
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        approved = self.step(key)
        self.assertEqual(approved.status_code, 200, approved.text)
        owner = self.client.get('/api/v1/workspace', headers=self.headers())
        self.assertEqual(owner.status_code, 200, owner.text)
        self.assertEqual(owner.json()['budget_notices'], [])
        before = self.version(key)
        for denied in [self.step(key, 'treasurer'), self.paid(key, NEW), self.settle(key, NEW, '0.01')]:
            self.assertIn(denied.status_code, (403, 409), denied.text)
            self.assertIn('Freigabe durch ', denied.text)
        self.assertEqual(self.version(key), before)
        path = f'/api/v1/invoices/{key}/budget-control/approve'
        body = dict(expected_invoice_version=before, reason='Notwendige Ausgabe im Übergang')
        self.assertEqual(self.client.post(path, headers=self.headers('member'), json=body).status_code, 403)
        result = self.client.post(path, headers=self.headers('admin'), json=body)
        self.assertEqual(result.status_code, 200, result.text)
        paid = self.step(key, 'treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, key).status, InvoiceStatus.PAID)
            self.assertEqual(db.query(BudgetLimitApproval).filter_by(invoice_id=key, budget_id=current).count(), 1)
            self.assertEqual(db.get(Budget, current).remaining_amount, Decimal('-0.01'))

    def test_disabling_automatic_policy_blocks_new_intake_without_closing_open_invoices(self):
        current = self.enable_before_new_year()
        initial = self.incoming(current)
        self.assertEqual(initial.status_code, 201, initial.text)
        key = initial.json()['id']
        config = self.client.get(CONFIG, headers=self.headers('admin')).json()
        disabled = self.configure('admin', False, config['revision'])
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertIn(self.incoming(current).status_code, (403, 409, 422))
        with database.SessionLocal() as db:
            self.assertNotIn(current, [r['id'] for r in targets(db)])
        self.assertEqual(self.step(key).status_code, 200)
        denied = self.paid(key, NEW)
        self.assertIn(denied.status_code, (403, 409), denied.text)
        self.assertIn('Freigabe durch ', denied.text)

    def test_board_controls_the_provisional_share_even_if_primary_budget_is_released(self):
        self.day.return_value = OLD
        self.assertEqual(self.configure().status_code, 200)
        plan = self.planning()
        plan['rows'].append(dict(name='Bereits geplant', org_unit_id=1, total_amount='50.00'))
        primary = self.save(plan, release=True).json()['rows'][0]['id']
        self.day.return_value = NEW
        provisional = next(r['id'] for r in self.planning()['rows'] if r['previous_budget_id'] == 1)
        split = [dict(position='manual:split', description='Anteil', amount='0.02',
                      shares=[dict(budget_id=provisional, amount='0.02')])]
        incoming = self.incoming(primary, amount='0.11', budget_distribution=split)
        self.assertEqual(incoming.status_code, 201, incoming.text)
        key = incoming.json()['id']
        self.assertEqual(self.step(key).status_code, 200)
        self.assertEqual(self.client.get('/api/v1/workspace', headers=self.headers()).json()['budget_notices'], [])
        denied = self.step(key, 'treasurer')
        self.assertIn(denied.status_code, (403, 409), denied.text)
        self.assertIn('Freigabe durch ', denied.text)
        approved = self.client.post(f'/api/v1/invoices/{key}/budget-control/approve', headers=self.headers('admin'),
                                    json=dict(expected_invoice_version=self.version(key),
                                              reason='Sachlich notwendige Jahresausgabe'))
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(self.step(key, 'treasurer').status_code, 200)
        with database.SessionLocal() as db:
            evidence = db.query(BudgetLimitApproval).filter_by(invoice_id=key).one()
            self.assertEqual((evidence.budget_id, evidence.amount), (provisional, Decimal('0.02')))

    def test_board_mandate_survives_plan_release_and_settlement_closes_after_approval(self):
        current = self.enable_before_new_year()
        initial = self.incoming(current, amount='10.05')
        self.assertEqual(initial.status_code, 201, initial.text)
        key = initial.json()['id']
        plan = self.planning()
        for row in plan['rows']:
            row['total_amount'] = '2000.00'
        accepted = self.save(plan, release=True)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        amended = self.client.put(f'/api/v1/invoices/{key}', headers=self.headers(),
                                  json={'description': 'Bezeichnung ergänzt'})
        self.assertEqual(amended.status_code, 200, amended.text)
        self.assertEqual(self.step(key).status_code, 200)
        denied = self.settle(key, NEW, '10.05')
        self.assertEqual(denied.status_code, 409, denied.text)
        self.assertIn('Freigabe durch ', denied.text)
        approved = self.client.post(f'/api/v1/invoices/{key}/budget-control/approve', headers=self.headers('admin'),
                                    json=dict(expected_invoice_version=self.version(key),
                                              reason='Sachlich notwendige Jahresausgabe'))
        self.assertEqual(approved.status_code, 200, approved.text)
        paid = self.settle(key, NEW, '10.05')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, key)
            self.assertEqual((invoice.status, invoice.payment_date, invoice.is_archived),
                             (InvoiceStatus.PAID, NEW, True))
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=key).count(), 1)

    def test_routing_via_secretariat_back_to_original_budget_preserves_board_mandate(self):
        current = self.enable_before_new_year()
        response = self.incoming(current)
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        plan = self.planning()
        for row in plan['rows']:
            row['total_amount'] = '800.00'
        self.assertEqual(self.save(plan, release=True).status_code, 200)
        for target in (None, current):
            assigned = self.client.put(f'/api/v1/invoices/{key}/assignment',
                headers=self.headers('treasurer') | {'If-Match': str(self.version(key))},
                json=dict(budget_id=target, reason='Zuordnung vom Sekretariat prüfen lassen'))
            self.assertEqual(assigned.status_code, 200, assigned.text)
        self.assertEqual(self.step(key).status_code, 200)
        denied = self.step(key, 'treasurer')
        self.assertIn(denied.status_code, (403, 409), denied.text)
        self.assertIn('Freigabe durch ', denied.text)


class BudgetReleaseNotifications(unittest.TestCase):
    """Run the real notification scheduler against the isolated directory and mail outbox."""
    PROCESS_POLICY = 3
    setUpClass = classmethod(notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(notifications.NotificationTests.tearDownClass.__func__)
    setUp = notifications.NotificationTests.setUp
    headers = notifications.NotificationTests.headers
    planning = BudgetRolloverReview.planning
    save = BudgetRolloverReview.save
    configure = BudgetRolloverReview.configure
    enable_before_new_year = BudgetRolloverReview.enable_before_new_year

    def test_release_queues_a_single_digest_for_new_and_changed_budgets(self):
        self.day = self.enterContext(patch.object(budget_year, 'today', return_value=NEW))
        self.enterContext(patch('workflows.notification_events.utcnow', return_value=datetime(2027, 1, 1, 1)))
        current = self.enable_before_new_year()
        plan = self.planning()
        item = next(row for row in plan['rows'] if row['id'] == current)
        item.update(name='Vereinskasse A', total_amount='121.03', outgoing_target='250.03')
        plan['rows'].append(dict(name='Vereinskasse B', org_unit_id=1,
                                 total_amount='151.03', outgoing_target='250.23'))
        self.assertEqual(self.save(plan).status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(NotificationEvent).filter(
                NotificationEvent.kind.in_(['budget_created', 'budget_updated'])).count(), 0)
        self.assertEqual(self.save(self.planning(draft=True), release=True).status_code, 200)
        self.assertEqual(self.save(self.planning(), release=True).status_code, 200)
        for minute in (0, 1):
            notifications.NotificationTests.run_at(self, datetime(2027, 1, 1, 16, minute))
        created, = notifications.NotificationTests.messages(self, 'budget_created')
        changed, = notifications.NotificationTests.messages(self, 'budget_updated')
        self.assertEqual(created.id, changed.id)
        self.assertEqual(created.recipients, ['member@example.org'])
        self.assertEqual(created.state, 'queued')
        message = BytesParser(policy=policy.default).parsebytes(created.message)
        for subtype in ('plain', 'html'):
            content = message.get_body(subtype).get_content()
            for value in ('Vereinskasse A', '121,03', '250,03', 'Vereinskasse B', '151,03', '250,23'):
                self.assertIn(value, content)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(NotificationEvent).filter_by(mail_id=created.id).filter(
                NotificationEvent.kind.in_(['budget_created', 'budget_updated'])).count(), 2)
