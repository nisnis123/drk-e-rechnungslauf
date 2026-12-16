"""Dashboard tasks, informational receivables, leadership scopes and bounded I/O."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_api
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.invoice_correction import InvoiceSettlement
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from workflows.workflows import Workflow

NOW = datetime(2026, 10, 28, 12, tzinfo=timezone.utc)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz else NOW.replace(tzinfo=None)


class WorkspaceTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        self.enterContext(patch('core.workspace.datetime', FrozenDateTime))
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = True
            db.add(OrganizationalUnit(id=3, name='Vorstand', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 3
            db.add(UserOrgUnit(user_id=3, org_unit_id=3, responsible=True))
            db.commit()

    def get(self, user='member', **params):
        response = self.client.get('/api/v1/workspace', headers=self.headers(user), params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def outgoing(self, *, budget=1, creator=2, paid=None, status=None, due=1):
        with database.SessionLocal() as db:
            number = db.query(Invoice).count() + 1
            invoice = Invoice(invoice_number=f'OUT-{number}', amount=100, description='Synthetic',
                is_outgoing=True, currency='EUR', budget_id=budget, creator_id=creator,
                due_date=NOW + timedelta(days=due) if due is not None else None,
                supplier_name='Synthetic supplier', customer_name='Synthetic customer')
            db.add(invoice); db.flush()
            Workflow(invoice, db).init()
            step = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='SENT2CUSTOMER').one()
            step.completed, step.completed_by, step.completed_at = True, creator, NOW - timedelta(days=9)
            invoice.status = status or InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
            if paid is not None:
                db.add(Workflows(invoice_id=invoice.id, step_id='PAID', step_position=99,
                    description='Zahlung erfasst', responsible='SYSTEM', action='', completed=True,
                    completed_by=2, completed_at=paid))
                invoice.status = status or InvoiceStatus.PAID
                invoice.is_archived = True
            db.commit()
            return invoice.id

    def test_navigation_counts_personal_tasks_across_pages_excluding_information_and_leadership(self):
        for _ in range(4):
            self.outgoing(due=-1)
        self.outgoing(due=1)
        self.outgoing(paid=NOW)
        for user, expected in [('member', 1), ('admin', 0), ('treasurer', 4)]:
            with self.subTest(user=user):
                dashboard = self.get(user, task_filter='approval', task_page=2)
                self.assertEqual(dashboard['tasks']['counts']['all'], expected)
                self.assertEqual(dashboard['tasks']['total'], 0)
                result = self.client.get('/api/v1/workspace/counts', headers=self.headers(user))
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json(), {'tasks': expected, 'inbox': 0})

    def test_direct_tasks_are_distinct_from_inherited_visibility(self):
        own = self.get()
        self.assertEqual([r['id'] for r in own['tasks']['items']], [invoice_fixture_id(1)])
        self.assertNotIn('recent', own)
        self.assertNotIn('leadership', own)
        leader = self.get('admin', unit_id=1)
        self.assertEqual(leader['tasks']['total'], 0)
        self.assertEqual(leader['leadership']['open'], 1)
        self.assertEqual([u['id'] for u in leader['leadership']['units']], [1])
        self.assertEqual([r['id'] for r in leader['leadership']['invoices']['items']], [invoice_fixture_id(1)])
        for user in ['member', 'admin']:
            self.assertEqual(self.client.get('/api/v1/workspace?unit_id=2', headers=self.headers(user)).status_code, 403)
        # Administrative authority alone must never reveal financial data.
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3).delete(); db.commit()
        result = self.get('admin')
        self.assertNotIn('tasks', result)
        self.assertNotIn('outgoing_info', result)
        self.assertNotIn('leadership', result)

    def test_lead_step_is_personal_but_budget_approver_cannot_approve_twice(self):
        from workflows.treasury_review import enable
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.creator_id = 3
            enable(db, invoice)
            budget = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one()
            budget.completed, budget.completed_by, budget.completed_at = True, 2, NOW
            db.add(UserOrgUnit(user_id=2, org_unit_id=3, responsible=True))
            db.commit()
        leader = self.get('admin')
        self.assertEqual([r['id'] for r in leader['tasks']['items']], [invoice_fixture_id(1)])
        self.assertEqual(leader['tasks']['items'][0]['category'], 'approval')
        self.assertEqual(self.get('treasurer')['tasks']['total'], 0)
        with database.SessionLocal() as db:
            lead = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='LEAD_APPROVAL').one()
            lead.completed, lead.completed_by, lead.completed_at = True, 3, NOW
            db.commit()
        self.assertEqual([r['id'] for r in self.get('treasurer')['tasks']['items']], [invoice_fixture_id(1)])
        self.assertEqual(self.get('admin')['tasks']['total'], 0)
        self.assertEqual(self.client.get('/api/v1/workspace/counts', headers=self.headers('admin')).json()['tasks'], 0)

    def test_outgoing_information_is_creator_or_direct_budget_and_still_acl_scoped(self):
        direct = self.outgoing()
        foreign = self.outgoing(budget=2, creator=1)
        other = self.outgoing(budget=2)
        leader_created = self.outgoing(creator=3)
        self.assertEqual({r['id'] for r in self.get()['outgoing_info']['items']}, {direct, leader_created})
        # Creator status is not a read privilege after reassignment/revocation.
        self.assertNotIn(foreign, {r['id'] for r in self.get()['outgoing_info']['items']})
        self.assertEqual({r['id'] for r in self.get('admin')['outgoing_info']['items']}, {leader_created})
        self.assertEqual({r['id'] for r in self.get('outsider')['outgoing_info']['items']}, {foreign, other})
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).delete(); db.commit()
        self.assertNotIn('outgoing_info', self.get())

    def test_waiting_is_information_not_a_task_until_after_due_day(self):
        today = self.outgoing(due=0)
        overdue = self.outgoing(due=-1)
        self.outgoing(due=None)
        treasury = self.get('treasurer')
        self.assertEqual([r['id'] for r in treasury['tasks']['items']], [overdue])
        self.assertTrue(treasury['tasks']['items'][0]['overdue'])
        info = self.get()['outgoing_info']['items']
        self.assertFalse(next(r for r in info if r['id'] == today)['overdue'])
        self.assertEqual(len(info), 3)

    def test_treasurer_sees_all_open_receivables_without_membership_or_creator_link(self):
        ids = {self.outgoing(budget=2, creator=3, due=days) for days in (30, 0, -1, None)}
        first = self.get('treasurer', info_filter='waiting')['outgoing_info']
        second = self.get('treasurer', info_filter='waiting', info_page=2)['outgoing_info']
        self.assertEqual(first['total'], 4)
        self.assertEqual(first['counts'], {'all': 4, 'waiting': 4})
        self.assertEqual({r['id'] for p in (first, second) for r in p['items']}, ids)
        self.assertEqual(sum(r['overdue'] for p in (first, second) for r in p['items']), 1)
        # Broad financial read access alone does not grant the treasury view.
        without_treasury = self.client.get('/api/v1/workspace',
            headers=self.headers('treasurer', roles=['secretary']))
        self.assertEqual(without_treasury.status_code, 200, without_treasury.text)
        self.assertEqual(without_treasury.json()['outgoing_info']['total'], 0)

    def test_treasurer_payment_information_stays_within_financial_read_scope(self):
        allowed = self.outgoing(budget=1, creator=3)
        self.outgoing(budget=2, creator=3)
        from core.access import access_summary

        def restricted_access(db, token):
            return {**access_summary(db, token), 'finance_org_ids': [1]}

        with patch('api.workspace.access_summary', side_effect=restricted_access):
            result = self.get('treasurer')['outgoing_info']
        self.assertEqual([r['id'] for r in result['items']], [allowed])

    def test_treasurer_keeps_paid_receivables_for_seven_days_across_all_budgets(self):
        fresh = self.outgoing(budget=2, creator=3, paid=NOW - timedelta(days=6, hours=23))
        self.outgoing(budget=2, creator=3, paid=NOW - timedelta(days=7))
        self.outgoing(budget=2, creator=3, paid=NOW + timedelta(seconds=1))
        result = self.get('treasurer', info_filter='paid')['outgoing_info']
        self.assertEqual([r['id'] for r in result['items']], [fresh])
        self.assertEqual(result['items'][0]['info_status'], 'paid')
        self.assertFalse(result['items'][0]['overdue'])

    def test_seven_day_payment_window_uses_event_including_archived_and_not_edits(self):
        fresh = self.outgoing(paid=NOW - timedelta(days=6, hours=23, minutes=59))
        boundary = self.outgoing(paid=NOW - timedelta(days=7))
        old = self.outgoing(paid=NOW - timedelta(days=8))
        future = self.outgoing(paid=NOW + timedelta(seconds=1))
        closed = self.outgoing(paid=NOW - timedelta(days=1), status=InvoiceStatus.OUT_PROCESS_CLOSED)
        no_evidence = self.outgoing(status=InvoiceStatus.PAID)
        with database.SessionLocal() as db:
            db.get(Invoice, old).updated_at = NOW
            db.get(Invoice, fresh).updated_at = NOW - timedelta(days=20)
            db.commit()
        result = self.get(info_filter='paid')['outgoing_info']
        self.assertEqual([r['id'] for r in result['items']], [closed, fresh])
        self.assertTrue(all(r['info_status'] == 'paid' and not r['overdue'] for r in result['items']))
        self.assertTrue({boundary, old, future, no_evidence}.isdisjoint(r['id'] for r in result['items']))
        self.assertEqual(self.get('admin')['leadership']['open'], 1)

    def test_recorded_payments_use_the_same_seven_day_window_as_workflow_payments(self):
        recent = self.outgoing(status=InvoiceStatus.PAID)
        previous_status = self.outgoing(status=InvoiceStatus.OUT_PROCESS_CLOSED)
        legacy = self.outgoing(paid=NOW - timedelta(days=2))
        boundary = self.outgoing(status=InvoiceStatus.PAID)
        future = self.outgoing(status=InvoiceStatus.PAID)
        archived = self.outgoing(status=InvoiceStatus.ARCHIVED)
        with database.SessionLocal() as db:
            db.get(Invoice, recent).is_archived = True
            for invoice_id, timestamp, kind in (
                (recent, NOW, 'payment'),
                (previous_status, NOW - timedelta(days=6, hours=23), 'payment'),
                (boundary, NOW - timedelta(days=7), 'payment'),
                (boundary, NOW, 'refund'),
                (future, NOW + timedelta(seconds=1), 'payment'),
                (archived, NOW, 'payment'),
            ):
                db.add(InvoiceSettlement(invoice_id=invoice_id, invoice_number=db.get(Invoice, invoice_id).invoice_number,
                    kind=kind, amount=100, booking_date=(NOW - timedelta(days=9)).date(),
                    evidence='', created_by=2, created_at=timestamp))
            db.commit()
        result = self.get('treasurer', info_filter='paid')['outgoing_info']
        self.assertEqual(result['total'], 3)
        self.assertEqual([row['id'] for row in result['items']], [recent, legacy, previous_status])
        self.assertEqual(datetime.fromisoformat(result['items'][0]['paid_at']).replace(tzinfo=timezone.utc), NOW)

    def test_payment_without_actor_and_archive_without_payment_are_not_recent(self):
        archived = self.outgoing(status=InvoiceStatus.ARCHIVED)
        paid = self.outgoing(paid=NOW)
        with database.SessionLocal() as db:
            db.query(Workflows).filter_by(invoice_id=paid, step_id='PAID').one().completed_by = None
            db.commit()
        self.assertEqual(self.get(info_filter='paid')['outgoing_info']['items'], [])

    def test_paid_process_closed_step_is_recognized(self):
        invoice_id = self.outgoing()
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            invoice.status, invoice.is_archived = InvoiceStatus.OUT_PROCESS_CLOSED, True
            step = db.query(Workflows).filter_by(invoice_id=invoice_id, step_id='PROCESS_CLOSED').one()
            step.completed, step.completed_at, step.completed_by = True, NOW - timedelta(hours=1), 2
            db.commit()
        self.assertEqual([r['id'] for r in self.get(info_filter='paid')['outgoing_info']['items']], [invoice_id])

    def test_delivered_legacy_status_is_informational_but_queued_mail_blocks_tasks(self):
        invoice_id = self.outgoing(status=InvoiceStatus.OUT_APPROVED_READY_TO_SEND)
        self.assertEqual([r['id'] for r in self.get()['outgoing_info']['items']], [invoice_id])
        with database.SessionLocal() as db:
            db.add(MailOutbox(id='dashboard-pending', invoice_id=invoice_id, state='pending',
                message=b'synthetic', recipients=['example@example.org'], sender='test@example.org'))
            db.commit()
        self.assertEqual(self.get()['outgoing_info']['total'], 0)
        self.assertEqual(self.get('treasurer')['outgoing_info']['total'], 0)
        self.assertEqual(self.get('treasurer')['tasks']['total'], 0)

    def test_tampered_workflow_never_becomes_an_actionable_task(self):
        with database.SessionLocal() as db:
            step = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one()
            step.auth_rules = {'role_ids': [1], 'relations': ['budget_owner']}
            db.commit()
        self.assertEqual(self.get()['tasks']['total'], 0)

    def test_filters_pagination_and_stable_order_preserve_counts(self):
        ids = [self.outgoing(due=1) for _ in range(10)]
        self.outgoing(paid=NOW)
        first = self.get(info_filter='waiting')['outgoing_info']
        second = self.get(info_filter='waiting', info_page=2)['outgoing_info']
        third = self.get(info_filter='waiting', info_page=3)['outgoing_info']
        fourth = self.get(info_filter='waiting', info_page=4)['outgoing_info']
        self.assertEqual(first['total'], 10)
        self.assertEqual(first['counts'], {'all': 11, 'waiting': 10, 'paid': 1})
        pages = [first, second, third, fourth]
        self.assertEqual([len(p['items']) for p in pages], [3, 3, 3, 1])
        self.assertEqual([r['id'] for p in pages for r in p['items']], sorted(ids))
        self.assertEqual(self.get(info_page=999, info_filter='waiting')['outgoing_info']['page'], 4)
        for params in [{'task_page': 0}, {'info_filter': 'invalid'}, {'unit_id': -1}]:
            self.assertEqual(self.client.get('/api/v1/workspace', headers=self.headers(), params=params).status_code, 422)

    def test_group_assignments_are_live_for_tasks_and_information(self):
        from models.group_org_unit import GroupOrgUnit
        from models.identity import AppConfiguration, UserIdentity
        from models.provisioning import ScimGroup, ScimMembership, ScimUser
        self.outgoing()
        with database.SessionLocal() as db:
            config = db.get(AppConfiguration, 1)
            config.active_provider = {**config.active_provider, 'key': 'workspace-test'}
            db.query(UserOrgUnit).filter_by(user_id=1).delete()
            db.add(UserIdentity(id='workspace-member', provider_key='workspace-test', subject='member', user_id=1, active=True))
            db.flush()
            db.add(ScimUser(id='workspace-scim', identity_id='workspace-member', provider_key='workspace-test',
                external_id='member', user_name='member', created_at=NOW, modified_at=NOW))
            db.add(ScimGroup(id='workspace-group', provider_key='workspace-test', display_name='Team', created_at=NOW, modified_at=NOW))
            db.flush()
            db.add(ScimMembership(group_id='workspace-group', user_id='workspace-scim'))
            db.add(GroupOrgUnit(group_id='workspace-group', org_unit_id=1, responsible=False))
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 1
            db.commit()
        # The unstaffed budget unit delegates its task to the nearest staffed
        # parent. Membership alone would not grant that responsibility.
        member = self.get()
        self.assertEqual(member['tasks']['total'], 1)
        self.assertEqual(member['outgoing_info']['total'], 1)
        self.assertEqual(member['leadership']['open'], 2)
        with database.SessionLocal() as db:
            db.get(GroupOrgUnit, ('workspace-group', 1)).responsible = True
            db.commit()
        result = self.get()
        self.assertEqual(result['tasks']['total'], 1)
        self.assertEqual(result['outgoing_info']['total'], 1)
        # Revoking direct responsibility makes the parent responsible again.
        with database.SessionLocal() as db:
            db.get(GroupOrgUnit, ('workspace-group', 1)).responsible = False
            db.commit()
        self.assertEqual(self.get()['tasks']['total'], 1)
        with database.SessionLocal() as db:
            db.query(ScimMembership).delete()
            db.query(UserOrgUnit).filter_by(user_id=1).delete()
            db.commit()
        self.assertNotIn('tasks', self.get())

    def test_query_growth_and_original_bytes_are_bounded(self):
        from test_performance import metrics
        measurements = []
        for count in [1, 25]:
            if count > 1:
                with database.SessionLocal() as db:
                    for number in range(3, 27):
                        invoice = Invoice(id=invoice_fixture_id(number), invoice_number=f'PERF-WORK-{number}', amount=100,
                            creator_id=2, budget_id=1, currency='EUR', file_blob=b'0' * 131072,
                            xml_blob=b'<synthetic/>', document_data={'private': 'not for dashboard'})
                        db.add(invoice); db.flush(); Workflow(invoice, db).init()
                    db.commit()
            with metrics(database.engine, database.SessionLocal) as measured:
                result = self.get()
            measurements.append(measured)
            self.assertEqual(result['tasks']['total'], count)
            self.assertLessEqual(len(result['tasks']['items']), 3)
            self.assertTrue(all('document_data' not in r for r in result['tasks']['items']))
        self.assertEqual(measurements[1]['original_bytes'], 0)
        self.assertLessEqual(measurements[1]['selects'], measurements[0]['selects'] + 1, measurements)


class LegacyWorkspaceTests(unittest.TestCase):
    """Existing signed version-1 processes retain their evidence requirements."""
    PROCESS_POLICY = 1
    setUpClass = WorkspaceTests.__dict__['setUpClass']
    tearDownClass = WorkspaceTests.__dict__['tearDownClass']
    headers = WorkspaceTests.headers
    setUp = WorkspaceTests.setUp
    get = WorkspaceTests.get

    def test_legacy_review_and_payment_remain_independent(self):
        self.assertEqual([r['id'] for r in self.get()['tasks']['items']], [invoice_fixture_id(1)])
        with database.SessionLocal() as db:
            first = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='SEND2CHECK').one()
            first.completed, first.completed_by, first.completed_at = True, 1, NOW
            db.commit()
        self.assertEqual(self.get()['tasks']['total'], 0)
        self.assertIn(invoice_fixture_id(1), [r['id'] for r in self.get('treasurer')['tasks']['items']])
        with database.SessionLocal() as db:
            for step in db.query(Workflows).filter(Workflows.invoice_id == invoice_fixture_id(1), Workflows.step_id.in_(['INVOICE_OK', 'CHECKED'])):
                step.completed, step.completed_by, step.completed_at = True, 2, NOW
            db.commit()
        self.assertIn(invoice_fixture_id(1), [r['id'] for r in self.get('treasurer')['tasks']['items']])
        with database.SessionLocal() as db:
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='INVOICE_OK').one().completed_by = 1
            db.commit()
        self.assertNotIn(invoice_fixture_id(1), [r['id'] for r in self.get('treasurer')['tasks']['items']])
