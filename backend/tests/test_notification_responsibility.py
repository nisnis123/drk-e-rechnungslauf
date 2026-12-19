"""Immediate task responsibility differs from hierarchical intervention rights."""
import unittest
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_notifications
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from models.notifications import NotificationWindow, TaskNotificationReceipt
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from workflows.action_validaton_utils import ActionValidationUtils
from workflows.notification_dispatch import open_tasks, receipt, send, task_recipients


class NotificationResponsibilityTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    setUp = test_notifications.NotificationTests.setUp
    headers = test_notifications.NotificationTests.headers
    make_invoice = test_notifications.NotificationTests.make_invoice
    execute = test_notifications.NotificationTests.execute
    run_at = test_notifications.NotificationTests.run_at
    messages = test_notifications.NotificationTests.messages
    age = test_notifications.NotificationTests.age

    def body(self, mail):
        return BytesParser(policy=policy.default).parsebytes(mail.message).get_body(('plain',)).get_content()

    def queue_old_task(self, email='admin@example.org'):
        """A durable snapshot from the old, overly broad recipient resolver."""
        with database.SessionLocal() as db:
            task = open_tasks(db)[0]
            mail_id = send(db, email, 'task', self.now, 'Ihre offenen Rechnungsvorgänge',
                           'Diese Vorgänge warten auf Ihre Bearbeitung.', [(task.invoice, task.detail(self.now))])
            receipt(db, email, task, self.now)
            db.commit()
            return mail_id

    def deliver(self, delivered):
        from app.mail_worker import deliver_one
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now):
            return deliver_one(lambda *args: delivered.append(args))

    def test_parent_can_intervene_but_only_immediate_owner_gets_new_task(self):
        from core.notification_recipients import recipients
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            task = open_tasks(db)[0]
            validator = ActionValidationUtils(db, 3, task.invoice, task.step, False)
            self.assertTrue(validator.validate_step_permissions()[0])
            self.assertEqual([p.user_id for p in task_recipients(db, task, recipients(db))], [1])
        self.run_at()
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(self.messages('task', 'admin@example.org'), [])
        self.assertEqual(self.messages('reminder'), [])

    def test_creator_in_both_units_gets_no_self_task_but_can_approve(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.add(Budget(id=3, name='Einsätze', org_unit_id=1, total_amount=10000,
                          remaining_amount=10000, outgoing_amount=0, outgoing_target=0,
                          start_date=db.get(Budget, 1).start_date, end_date=db.get(Budget, 1).end_date))
            version = db.get(Invoice, invoice_fixture_id(1)).version
            db.commit()
        result = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}/assignment',
            headers={**self.headers(), 'If-Match': str(version)},
            json={'budget_id': 3, 'reason': 'Dem zuständigen Budget zuordnen'})
        self.assertEqual(result.status_code, 200, result.text)
        self.run_at()
        self.assertEqual(self.messages('task', 'member@example.org'), [])
        self.assertEqual(self.messages('task', 'admin@example.org'), [])
        self.assertEqual(self.execute(roles=['treasurer']).status_code, 200)
        denied = self.execute(roles=['treasurer'])
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertIn('Vier-Augen', denied.text)
        self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).status, InvoiceStatus.PAID)

    def test_group_based_direct_responsibility_is_included_and_live(self):
        from models.group_org_unit import GroupOrgUnit
        from models.provisioning import ScimGroup, ScimMembership, ScimUser
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).delete()
            db.add(ScimUser(id='scim-member', identity_id='notification-user-1', provider_key='notifications-test',
                           external_id='member', user_name='member', created_at=self.now, modified_at=self.now))
            db.add(ScimGroup(id='scim-leitung', provider_key='notifications-test', display_name='Bereitschaftsleitung',
                            created_at=self.now, modified_at=self.now))
            db.flush()
            db.add(ScimMembership(group_id='scim-leitung', user_id='scim-member'))
            db.add(GroupOrgUnit(group_id='scim-leitung', org_unit_id=1, responsible=True))
            db.commit()
        self.run_at()
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(self.messages('task', 'admin@example.org'), [])
        with database.SessionLocal() as db:
            db.query(ScimMembership).delete()
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(self.messages('task', 'member@example.org')[0].state, 'cancelled')

    def test_vacant_budget_unit_notifies_nearest_staffed_parent(self):
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).delete()
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 2
            db.commit()
        self.run_at()
        self.assertEqual(len(self.messages('task', 'admin@example.org')), 1)
        self.assertEqual(self.messages('task', 'member@example.org'), [])
        result = self.execute(username='admin', roles=[])
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).budget_id, 1)

    def test_inactive_owner_is_a_vacancy_and_restaffing_withdraws_parent_mail(self):
        from models.user import User
        with database.SessionLocal() as db:
            db.get(User, 1).is_active = False
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 2
            db.commit()
        self.run_at()
        self.assertEqual(len(self.messages('task', 'admin@example.org')), 1)
        with database.SessionLocal() as db:
            db.get(User, 1).is_active = True
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(self.messages('task', 'admin@example.org')[0].state, 'cancelled')
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)

    def test_vacant_elected_leadership_falls_back_for_mail_and_command(self):
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3).delete()
            db.add(OrganizationalUnit(id=5, name='Vorstand', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 3).parent_id = 5
            db.add(UserOrgUnit(user_id=4, org_unit_id=5, responsible=True))
            db.commit()
        invoice_id = self.make_invoice('3000')
        result = self.execute(invoice_id)
        self.assertEqual(result.status_code, 200, result.text)
        self.run_at()
        self.assertEqual(len(self.messages('task', 'outsider@example.org')), 1)
        result = self.execute(invoice_id, username='outsider', roles=[])
        self.assertEqual(result.status_code, 200, result.text)

    def test_scim_secretaries_receive_budget_tasks_with_microsoft_login(self):
        from models.group_org_unit import GroupOrgUnit
        from models.identity import AppConfiguration
        from models.provisioning import ScimGroup, ScimMembership, ScimUser
        from models.process import ScimGroupRole
        with database.SessionLocal() as db:
            config = db.get(AppConfiguration, 1)
            config.active_provider = {**config.active_provider, 'kind': 'microsoft'}
            db.query(UserOrgUnit).filter_by(org_unit_id=1).delete()
            db.add(ScimGroup(id='owners', provider_key='notifications-test', display_name='Budgetleitung',
                            created_at=self.now, modified_at=self.now))
            db.flush()
            db.add(GroupOrgUnit(group_id='owners', org_unit_id=1, responsible=True))
            db.add(ScimGroupRole(group_id='owners', role_id=3))
            for user_id in (1, 4):
                db.add(ScimUser(id=f'scim-{user_id}', identity_id=f'notification-user-{user_id}',
                    provider_key='notifications-test', external_id=f'user-{user_id}', user_name=f'user-{user_id}',
                    created_at=self.now, modified_at=self.now))
                db.flush()
                db.add(ScimMembership(group_id='owners', user_id=f'scim-{user_id}'))
            config.organization = {**(config.organization or {}),
                'notification_policies': {'task': {'interval': '1h'}}}
            db.commit()
        self.run_at(self.now + timedelta(minutes=59))
        self.assertEqual(self.messages('task'), [])
        self.run_at(self.now + timedelta(hours=1))
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(len(self.messages('task', 'outsider@example.org')), 1)

    def add_board(self):
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=5, name='Übergeordneter Vorstand', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 3).parent_id = 5
            db.add(UserOrgUnit(user_id=4, org_unit_id=5, responsible=True))
            db.commit()

    def task_ids(self, username):
        response = self.client.get('/api/v1/workspace', headers=self.headers(username, roles=[]))
        self.assertEqual(response.status_code, 200, response.text)
        return {row['id'] for row in response.json()['tasks']['items']}

    def test_incoming_creator_in_elected_parent_gets_lead_task_after_independent_budget_approval(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        invoice_id = self.make_invoice('4141.20')
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_id).creator_id = 3
            db.commit()
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        self.assertIn(invoice_id, self.task_ids('admin'))
        self.assertNotIn(invoice_id, self.task_ids('member'))
        self.run_at()
        self.assertIn(f'id={invoice_id}', self.body(self.messages('task', 'admin@example.org')[0]))
        self.assertEqual(self.execute(invoice_id).status_code, 403)
        result = self.execute(invoice_id, username='admin', roles=[])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn(invoice_id, self.task_ids('admin'))

    def test_board_can_cover_incoming_lead_but_only_nearest_lead_gets_task(self):
        self.add_board()
        invoice_id = self.make_invoice('1001')
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        self.run_at()
        self.assertIn(f'id={invoice_id}', self.body(self.messages('task', 'admin@example.org')[0]))
        self.assertEqual(self.messages('task', 'outsider@example.org'), [])
        self.assertIn(invoice_id, self.task_ids('admin'))
        self.assertNotIn(invoice_id, self.task_ids('outsider'))
        url = f'/api/v1/workflows/invoice/{invoice_id}/actionrequired/'
        actions = self.client.get(url, headers=self.headers('outsider', roles=[]))
        self.assertEqual(actions.status_code, 200, actions.text)
        self.assertTrue(actions.json()['action'], actions.text)
        approved = self.execute(invoice_id, username='outsider', roles=[])
        self.assertEqual(approved.status_code, 200, approved.text)
        with database.SessionLocal() as db:
            bill = db.get(Invoice, invoice_id)
            self.assertEqual(next(s.completed_by for s in bill.workflows if s.step_id == 'LEAD_APPROVAL'), 4)
            self.assertEqual([s.step_id for s in bill.workflows if not s.completed], ['MARK_AS_PAID'])
        self.assertNotIn(invoice_id, self.task_ids('admin'))

    def test_intervention_requires_active_elected_ancestor_and_independence(self):
        self.add_board()
        invoice_id = self.make_invoice('1001')
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=5, responsible=True))
            db.get(OrganizationalUnit, 5).voted = False
            db.commit()
        self.assertEqual(self.execute(invoice_id, username='outsider', roles=[]).status_code, 403)
        with database.SessionLocal() as db:
            board = db.get(OrganizationalUnit, 5)
            board.voted, board.is_archived = True, True
            db.commit()
        self.assertEqual(self.execute(invoice_id, username='outsider', roles=[]).status_code, 403)
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 5).is_archived = False
            db.query(UserOrgUnit).filter_by(user_id=4, org_unit_id=5).one().responsible = False
            db.commit()
        self.assertEqual(self.execute(invoice_id, username='outsider', roles=['treasurer']).status_code, 403)
        self.assertEqual(self.execute(invoice_id).status_code, 403)

    def test_outgoing_leadership_has_the_same_intervention_scope(self):
        self.add_board()
        invoice_id = self.make_invoice('3000', outgoing=True)
        self.assertIn(invoice_id, self.task_ids('admin'))
        self.assertNotIn(invoice_id, self.task_ids('outsider'))
        result = self.execute(invoice_id, username='outsider', roles=[])
        self.assertEqual(result.status_code, 200, result.text)

    def test_own_reminder_does_not_pull_in_young_subordinate_work_before_escalation(self):
        self.now = self.now.replace(hour=16)
        with database.SessionLocal() as db:
            db.get(Budget, 2).org_unit_id = 3
            db.get(Invoice, invoice_fixture_id(2)).is_archived = False
            db.commit()
        self.age(invoice_fixture_id(2), 5)
        self.age(invoice_fixture_id(1), 1)
        self.run_at()
        body = self.body(self.messages('reminder', 'admin@example.org')[0])
        self.assertIn(f'id={invoice_fixture_id(2)}', body)
        self.assertNotIn(f'id={invoice_fixture_id(1)}', body)
        self.assertNotIn('Eskalation', body)

    def test_seven_day_escalation_only_lists_overdue_subordinate_tasks_as_information(self):
        self.now = self.now.replace(hour=16)
        young = self.make_invoice()
        self.age(young, 1)
        self.age(invoice_fixture_id(1), 7)
        self.run_at()
        body = self.body(self.messages('reminder', 'admin@example.org')[0])
        self.assertIn('Eskalation', body)
        self.assertIn(f'id={invoice_fixture_id(1)}', body)
        self.assertNotIn(f'id={young}', body)
        self.assertNotIn('Handlungsbedarf', body)
        self.assertEqual(self.messages('task', 'admin@example.org'), [])

    def test_scheduler_withdraws_old_queued_parent_tasks_and_clears_their_receipts(self):
        mail_id = self.queue_old_task()
        self.run_at()
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, mail_id).state, 'cancelled')
            self.assertIsNone(db.get(TaskNotificationReceipt, (invoice_fixture_id(1), 'admin@example.org')))
            self.assertIsNone(db.get(NotificationWindow, ('admin@example.org', 'task')))
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)

    def test_worker_withdraws_old_parent_task_even_before_scheduler_runs(self):
        mail_id = self.queue_old_task()
        delivered = []
        self.assertTrue(self.deliver(delivered))
        self.assertEqual(delivered, [])
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, mail_id)
            self.assertEqual(mail.state, 'cancelled')
            self.assertEqual(mail.attempt_count, 0)
        self.run_at()
        self.assertTrue(self.deliver(delivered))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][1], ['member@example.org'])

    def test_mixed_old_digest_is_rebuilt_with_only_the_recipients_own_tasks(self):
        with database.SessionLocal() as db:
            db.get(Budget, 2).org_unit_id = 3
            db.get(Invoice, invoice_fixture_id(2)).is_archived = False
            tasks = open_tasks(db)
            old_id = send(db, 'admin@example.org', 'task', self.now, 'Alte Aufgabenübersicht', '',
                          [(task.invoice, task.detail(self.now)) for task in tasks])
            for task in tasks:
                receipt(db, 'admin@example.org', task, self.now)
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, old_id).state, 'cancelled')
        queued = [mail for mail in self.messages('task', 'admin@example.org') if mail.state == 'queued']
        self.assertEqual(len(queued), 1)
        self.assertIn(f'id={invoice_fixture_id(2)}', self.body(queued[0]))
        self.assertNotIn(f'id={invoice_fixture_id(1)}', self.body(queued[0]))

    def test_uncertain_and_sent_snapshots_and_receipts_are_preserved(self):
        for state in ('uncertain', 'sent'):
            with self.subTest(state=state):
                mail_id = self.queue_old_task()
                with database.SessionLocal() as db:
                    mail = db.get(MailOutbox, mail_id)
                    mail.state, mail.attempt_count = state, 1
                    db.commit()
                self.now += timedelta(minutes=1)
                self.run_at()
                with database.SessionLocal() as db:
                    self.assertEqual(db.get(MailOutbox, mail_id).state, state)
                    self.assertIsNotNone(db.get(TaskNotificationReceipt, (invoice_fixture_id(1), 'admin@example.org')))

    def test_directory_failure_keeps_tasks_pending_without_blocking_customer_delivery(self):
        from workflows.mail import Mail
        mail_id = self.queue_old_task('member@example.org')
        with database.SessionLocal() as db:
            mail = Mail('Rechnung', text_body='test', db=db, purpose='SENT2CUSTOMER')
            mail.add_address('to', 'customer@example.org')
            mail.send()
            db.commit()
        delivered = []
        with patch('core.notification_recipients.keycloak_directory', side_effect=RuntimeError('unavailable')):
            self.assertTrue(self.deliver(delivered))
            self.assertFalse(self.deliver(delivered))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][1], ['customer@example.org'])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, mail_id).state, 'queued')
            self.assertEqual(db.get(MailOutbox, mail_id).attempt_count, 0)
