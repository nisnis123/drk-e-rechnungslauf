"""Notification contracts: real policies/ACLs, durable cadence and atomic outbox."""
import os
import time
import unittest
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from unittest.mock import patch, Mock

from invoice_fixture_ids import invoice_fixture_id
import database
import test_api
import test_workflow_policy_v2
from core.config import settings
from core.notification_recipients import recipients, keycloak_directory
from models.identity import AppConfiguration, UserIdentity
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from models.notifications import NotificationSchedule, OutgoingCompletionNotice, TaskNotificationReceipt
from models.organizational_unit import OrganizationalUnit
from models.user import User
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from workflows.notification_dispatch import run_notifications


class NotificationTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers
    make_invoice = test_workflow_policy_v2.WorkflowPolicyV2Tests.make_invoice
    def execute(self, id=invoice_fixture_id(1), **kwargs):
        result = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute(self, id, **kwargs)
        if result.status_code == 200:
            # Historical assignments are already due at the first scheduler scan.
            self.age(id, 1)
        return result

    def setUp(self):
        test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp(self)
        self.enterContext(patch.object(settings, 'MAIL_ENABLED', True))
        self.enterContext(patch('core.notification_recipients.keycloak_directory', return_value=[
            ({'id': name, 'enabled': True, 'email': f'{name}@example.org'}, {'treasurer'} if name == 'treasurer' else set())
            for name in ['member', 'treasurer', 'admin', 'outsider']]))
        self.enterContext(patch.dict(os.environ, {'TZ': 'UTC'}))
        time.tzset()
        self.addCleanup(time.tzset)
        self.now = datetime(2026, 10, 23, 1)
        with database.SessionLocal() as db:
            db.get(AppConfiguration, 1).active_provider = {'kind': 'keycloak', 'key': 'notifications-test',
                'issuer': settings.KEYCLOAK_ISSUER, 'client_id': 'invoices'}
            for user in db.query(User):
                db.add(UserIdentity(id=f'notification-user-{user.id}', provider_key='notifications-test',
                    subject=user.keycloak_id, user_id=user.id, active=True,
                    local_roles=['treasurer'] if user.id == 2 else []))
            db.get(Invoice, invoice_fixture_id(2)).is_archived = True
            # General task fixtures represent assignment by another person.
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 3
            db.get(Invoice, invoice_fixture_id(1)).created_at = db.get(Invoice, invoice_fixture_id(1)).updated_at = self.now
            db.commit()

    def run_at(self, at=None):
        with database.SessionLocal(autoflush=False) as db:
            count = run_notifications(db, now=at or self.now)
            db.commit()
            return count

    def messages(self, kind, email=None):
        from workflows.notification_batch import notification_kinds
        with database.SessionLocal() as db:
            rows = db.query(MailOutbox).order_by(MailOutbox.created_at, MailOutbox.id).all()
            return [row for row in rows if kind in notification_kinds(row) and
                    (email is None or email in row.recipients)]

    def confirm_mail(self, kind, at):
        from workflows.notification_batch import notification_kinds
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter_by(state='queued'):
                if kind in notification_kinds(mail):
                    mail.state, mail.sent_at = 'sent', at
            db.commit()

    def age(self, id, days):
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            invoice.created_at = invoice.updated_at = self.now - timedelta(days=days)
            for step in db.query(Workflows).filter_by(invoice_id=id, completed=True):
                step.completed_at = invoice.updated_at
            db.commit()

    def completed_outgoing(self, creator=1):
        id = self.make_invoice(outgoing=True)
        with database.SessionLocal() as db:
            db.get(Invoice, id).creator_id = creator
            db.commit()
        result = self.execute(id)
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter_by(invoice_id=id):
                mail.state, mail.sent_at = 'sent', self.now
            version = db.get(Invoice, id).version
            db.commit()
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/paid',
            headers={**self.headers('treasurer'), 'If-Match': str(version)})
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            for notice in db.query(OutgoingCompletionNotice).filter_by(invoice_id=id):
                notice.completed_at = self.now - timedelta(hours=12)
            db.commit()
        return id

    def test_new_task_once_and_next_step_only_to_eligible_treasurers(self):
        self.run_at()
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(self.messages('task', 'admin@example.org'), [])
        self.assertEqual(self.messages('task', 'outsider@example.org'), [])
        self.assertEqual(self.messages('tasks'), [])
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(self.execute().status_code, 200)
        self.run_at(self.now + timedelta(minutes=2))
        self.assertEqual(self.messages('tasks', 'treasurer@example.org'), [])
        self.run_at(self.now + timedelta(hours=1))
        self.assertEqual(self.messages('tasks', 'treasurer@example.org'), [])
        self.run_at(self.now.replace(hour=15))  # 17:00 CEST
        self.assertEqual(len(self.messages('tasks', 'treasurer@example.org')), 1)
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)

    def test_custom_review_and_creator_relationship_are_resolved(self):
        from copy import deepcopy
        from processes import store
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            document = deepcopy(draft.document)
            branch = next(b for b in document['branches'] if b['key'] == 'INCOMING_LOW')
            branch['steps'].insert(0, dict(id='REVIEW_0123456789abcdef', description='Sachliche Prüfung',
                action='Prüfen', role_ids=[], relations=['creator']))
            store.save_draft(db, draft, document, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            db.commit()
        id = self.make_invoice()
        self.run_at()
        member = self.messages('task', 'member@example.org')
        self.assertEqual(len(member), 1)
        self.assertNotIn(f'id={id}', BytesParser(policy=policy.default).parsebytes(member[-1].message).get_body(('plain',)).get_content())
        self.assertEqual(self.messages('task', 'admin@example.org'), [])

    def test_treasury_digest_contains_all_current_tasks_but_not_closed_ones(self):
        ids = [invoice_fixture_id(1), self.make_invoice(), self.make_invoice()]
        for id in ids:
            self.assertEqual(self.execute(id).status_code, 200)
        with database.SessionLocal() as db:
            db.get(Invoice, ids[-1]).is_archived = True
            db.commit()
        self.run_at(self.now.replace(hour=15))
        mail = self.messages('tasks', 'treasurer@example.org')[0]
        body = BytesParser(policy=policy.default).parsebytes(mail.message).get_body(('plain',)).get_content().replace('\r\n', '\n')
        for id in ids[:-1]:
            self.assertIn(f'id={id}\n', body)
        self.assertNotIn(f'id={ids[-1]}\n', body)
        self.assertIsNone(mail.invoice_id)

    def test_treasury_digest_rebuilds_missed_slot_and_tracks_berlin_dst(self):
        self.assertEqual(self.execute().status_code, 200)
        slot = self.now.replace(hour=15)  # 23 October, 17:00 CEST
        self.run_at(slot)
        self.assertEqual([m.state for m in self.messages('tasks')], ['queued'])
        self.run_at(slot + timedelta(hours=1))
        self.assertEqual([m.state for m in self.messages('tasks')], ['cancelled'])
        self.run_at(slot + timedelta(days=1))
        self.assertEqual([m.state for m in self.messages('tasks')].count('queued'), 1)
        self.confirm_mail('tasks', slot + timedelta(days=1, seconds=2))
        self.run_at(slot + timedelta(days=2))  # 25 October, 16:00 CET
        self.assertEqual([m.state for m in self.messages('tasks')].count('queued'), 0)
        self.run_at(slot + timedelta(days=2, hours=1))
        self.assertEqual([m.state for m in self.messages('tasks')].count('queued'), 1)

    def test_four_eyes_and_disabled_identity_prevent_task_delivery(self):
        with database.SessionLocal() as db:
            db.get(UserIdentity, 'notification-user-1').local_roles = ['treasurer']
            db.get(UserIdentity, 'notification-user-3').active = False
            db.commit()
        self.assertEqual(self.execute(roles=['treasurer']).status_code, 200)
        self.run_at(self.now.replace(hour=15))
        self.assertEqual(self.messages('tasks', 'member@example.org'), [])
        self.assertEqual(self.messages('task', 'admin@example.org'), [])
        self.assertEqual(len(self.messages('tasks', 'treasurer@example.org')), 1)

    def test_reassigned_responsibility_gets_task_without_resending_to_previous_people(self):
        self.run_at()
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = False
            db.add(UserOrgUnit(user_id=4, org_unit_id=1, responsible=True))
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(len(self.messages('task', 'member@example.org')), 1)
        self.assertEqual(len(self.messages('task', 'outsider@example.org')), 1)

    def test_paid_outgoing_digest_only_immediate_owners_and_distinct_creator(self):
        # Creator can read but is not a budget owner; higher leadership gets no completion.
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=4, org_unit_id=1, responsible=False))
            db.commit()
        ids = [self.completed_outgoing(), self.completed_outgoing(creator=4)]
        self.run_at()
        self.assertEqual(len(self.messages('completed', 'member@example.org')), 1)
        self.assertEqual(len(self.messages('completed', 'outsider@example.org')), 1)
        self.assertEqual(self.messages('completed', 'admin@example.org'), [])
        mail = self.messages('completed', 'member@example.org')[0]
        body = BytesParser(policy=policy.default).parsebytes(mail.message).get_body(('html',)).get_content()
        for id in ids:
            self.assertEqual(body.count(f'RechnungsDetails?id={id}"'), 1)
        self.run_at(self.now + timedelta(days=2))
        self.assertEqual([m.state for m in self.messages('completed', 'member@example.org')].count('queued'), 1)

    def test_new_completions_wait_and_accumulate_until_twelve_hours(self):
        self.completed_outgoing()
        self.run_at()
        self.confirm_mail('completed', self.now)
        self.completed_outgoing()
        self.completed_outgoing()
        self.run_at(self.now + timedelta(hours=11, minutes=59))
        self.assertEqual(len(self.messages('completed')), 1)
        self.run_at(self.now + timedelta(hours=12))
        self.assertEqual(len(self.messages('completed')), 2)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(OutgoingCompletionNotice).filter_by(processed_at=None).count(), 0)

    def test_sending_is_not_completion_and_access_revocation_drops_pending_notice(self):
        id = self.make_invoice(outgoing=True)
        self.assertEqual(self.execute(id).status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(OutgoingCompletionNotice).count(), 0)
        self.completed_outgoing()
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).delete()
            db.commit()
        self.run_at()
        self.assertEqual(self.messages('completed'), [])

    def test_daily_reminder_after_four_days_lists_young_tasks_too(self):
        self.age(invoice_fixture_id(1), 4)
        young = self.make_invoice()
        self.age(young, 1)
        self.run_at()  # before 16:00
        self.assertEqual(self.messages('reminder'), [])
        self.run_at(self.now + timedelta(hours=15))
        rows = self.messages('reminder', 'member@example.org')
        self.assertEqual(len(rows), 1)
        content = BytesParser(policy=policy.default).parsebytes(rows[0].message)
        for kind in ['plain', 'html']:
            body = content.get_body((kind,)).get_content()
            self.assertIn(f'id={invoice_fixture_id(1)}', body)
            self.assertIn(f'id={young}', body)
        self.confirm_mail('reminder', self.now + timedelta(hours=15))
        self.run_at(self.now + timedelta(hours=15))
        self.assertEqual(len(self.messages('reminder', 'member@example.org')), 1)
        self.run_at(self.now + timedelta(days=1, hours=15))
        self.assertEqual(len(self.messages('reminder', 'member@example.org')), 2)

    def test_reminder_at_four_days_and_treasury_escalation_is_read_only(self):
        self.now = datetime(2026, 10, 23, 16)
        self.age(invoice_fixture_id(1), 4)
        self.run_at()
        owner, = self.messages('reminder', 'member@example.org')
        self.assertIn('Handlungsbedarf', BytesParser(policy=policy.default).parsebytes(owner.message).get_body(('plain',)).get_content())
        self.confirm_mail('reminder', self.now)
        self.assertEqual(self.execute().status_code, 200)
        self.age(invoice_fixture_id(1), 5)
        self.run_at(self.now + timedelta(days=1))
        self.assertEqual(self.messages('reminder', 'admin@example.org'), [])
        self.run_at(self.now + timedelta(days=2))
        rows = self.messages('reminder', 'admin@example.org')
        self.assertEqual(len(rows), 1)
        body = BytesParser(policy=policy.default).parsebytes(rows[0].message).get_body(('plain',)).get_content()
        self.assertIn('Eskalation zur Kenntnis', body)
        self.assertIn('Zuständig: Kasse', body)
        self.assertNotIn('Handlungsbedarf', body)

    def test_outgoing_send_waits_at_least_an_hour_and_drops_already_sent_invoices(self):
        self.now = self.now.replace(hour=13)
        ids = [self.make_invoice(outgoing=True), self.make_invoice(outgoing=True)]
        with database.SessionLocal() as db:
            for invoice_id in ids:
                invoice = db.get(Invoice, invoice_id)
                invoice.created_at = invoice.updated_at = self.now + timedelta(minutes=1)
            db.commit()
        self.run_at(self.now + timedelta(hours=1))
        self.assertEqual(self.messages('outgoing_send'), [])
        self.run_at(self.now + timedelta(hours=1, minutes=1))
        self.assertEqual(self.messages('outgoing_send'), [])
        self.assertEqual(self.execute(ids[0]).status_code, 200)
        self.run_at(self.now + timedelta(hours=2))
        rows = self.messages('outgoing_send')
        self.assertEqual([mail.recipients for mail in rows], [['treasurer@example.org']])
        body = BytesParser(policy=policy.default).parsebytes(rows[0].message).get_body(('plain',)).get_content()
        self.assertIn(f'RechnungsDetails?id={ids[1]}', body)
        self.assertNotIn(f'RechnungsDetails?id={ids[0]}', body)
        self.assertNotIn('Seit 0', body)

    def test_outgoing_send_is_hourly_for_owner_and_daily_for_treasury(self):
        invoice_id = self.make_invoice(outgoing=True)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            invoice.creator_id = 3  # user 1 is the direct budget owner
            invoice.created_at = invoice.updated_at = self.now + timedelta(minutes=1)
            db.commit()
        self.run_at(self.now + timedelta(hours=1))
        self.assertEqual(self.messages('outgoing_send'), [])
        self.run_at(self.now + timedelta(hours=2))
        mail, = self.messages('outgoing_send')
        self.assertEqual(mail.recipients, ['member@example.org'])
        self.confirm_mail('outgoing_send', self.now + timedelta(hours=2))
        self.run_at(self.now.replace(hour=15))
        self.assertEqual(len(self.messages('outgoing_send', 'member@example.org')), 1)
        self.assertEqual(len(self.messages('outgoing_send', 'treasurer@example.org')), 1)

    def test_edit_resets_inactivity_but_read_and_scans_do_not(self):
        self.age(invoice_fixture_id(1), 10)
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).updated_at = self.now
            db.commit()
        self.run_at(self.now + timedelta(hours=15))
        self.assertEqual(self.messages('reminder'), [])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).updated_at, self.now)
        self.run_at(self.now + timedelta(days=5, hours=15))
        self.assertEqual(len(self.messages('reminder', 'member@example.org')), 1)

    def test_late_delivery_does_not_produce_two_daily_reminders_on_one_day(self):
        self.age(invoice_fixture_id(1), 10)
        self.run_at(self.now + timedelta(hours=15))
        self.confirm_mail('reminder', self.now + timedelta(days=1, hours=15))
        self.run_at(self.now + timedelta(days=1, hours=15))
        self.assertEqual(len(self.messages('reminder', 'member@example.org')), 1)
        self.run_at(self.now + timedelta(days=2, hours=15))
        self.assertEqual(len(self.messages('reminder', 'member@example.org')), 2)

    def test_stalled_leadership_approval_escalates_above_that_leadership(self):
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=5, name='Vorstand', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 3).parent_id = 5
            db.add(UserOrgUnit(user_id=4, org_unit_id=5, responsible=True))
            db.commit()
        id = self.make_invoice('1001')
        self.assertEqual(self.execute(id).status_code, 200)
        self.age(id, 7)
        self.run_at(self.now + timedelta(hours=15))
        escalation = self.messages('reminder', 'outsider@example.org')
        self.assertEqual(len(escalation), 1)
        body = BytesParser(policy=policy.default).parsebytes(escalation[0].message).get_body(('plain',)).get_content()
        self.assertIn('Eskalation', body)
        self.assertIn(f'id={id}', body)

    def test_server_timezone_and_dst_control_daily_sixteen_oclock(self):
        with patch.dict(os.environ, {'TZ': 'Europe/Berlin'}):
            time.tzset()
            self.age(invoice_fixture_id(1), 10)
            self.run_at(datetime(2026, 10, 25, 14, 59))  # 15:59 CET, after fallback
            self.assertEqual(self.messages('reminder'), [])
            self.run_at(datetime(2026, 10, 25, 15, 0))
            self.assertEqual(len(self.messages('reminder', 'member@example.org')), 1)
        time.tzset()

    def test_uncertain_mail_never_creates_another_digest(self):
        self.assertEqual(self.execute().status_code, 200)
        self.run_at(self.now.replace(hour=15))
        with database.SessionLocal() as db:
            db.query(MailOutbox).filter_by(purpose='notification.tasks').one().state = 'uncertain'
            db.commit()
        self.run_at(self.now.replace(hour=16) + timedelta(days=2))
        self.assertEqual(len(self.messages('tasks')), 1)

    def test_rollback_keeps_mail_receipts_and_completion_events_atomic(self):
        from core.audit import record_invoice_change
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.is_outgoing, invoice.status, invoice.creator_id = True, InvoiceStatus.PAID, 1
            record_invoice_change(db, invoice, 2, 'workflow.paid')
            db.flush()
            self.assertEqual(db.query(OutgoingCompletionNotice).count(), 1)
            db.rollback()
            self.assertEqual(db.query(OutgoingCompletionNotice).count(), 0)
            run_notifications(db, now=self.now)
            self.assertGreater(db.query(TaskNotificationReceipt).count(), 0)
            db.rollback()
            self.assertEqual(db.query(TaskNotificationReceipt).count(), 0)
            self.assertEqual(db.query(MailOutbox).count(), 0)
        self.assertGreater(self.run_at(), 0)

    def test_disabled_transport_and_directory_failure_consume_no_windows(self):
        with patch.object(settings, 'MAIL_ENABLED', False):
            self.assertEqual(self.run_at(), 0)
        with patch('workflows.notification_dispatch.recipients', side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError):
                self.run_at()
        with database.SessionLocal() as db:
            self.assertIsNone(db.get(NotificationSchedule, 1).last_checked_at)
        self.assertGreater(self.run_at(), 0)

    def test_html_is_escaped_and_links_are_per_invoice(self):
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).description = '<script>alert(1)</script>'
            db.commit()
        self.run_at()
        content = BytesParser(policy=policy.default).parsebytes(self.messages('task', 'member@example.org')[0].message)
        html = content.get_body(('html',)).get_content()
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn(f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}', html)

    def test_keycloak_directory_enumerates_all_current_roles_without_sessions(self):
        with database.SessionLocal() as db:
            db.get(AppConfiguration, 1).active_provider = {'key': 'notifications-test', 'kind': 'keycloak', 'client_id': 'invoices'}
            db.get(UserIdentity, 'notification-user-1').active = False
            db.commit()
            with patch('core.notification_recipients.keycloak_directory', return_value=[
                ({'id': 'member', 'email': 'member@example.org'}, {'treasurer'}),
                ({'id': 'treasurer', 'email': 'treasurer@example.org'}, set()),
                ({'id': 'not-yet-local', 'email': 'new@example.org'}, {'treasurer'}),
            ]):
                people = recipients(db)
                self.assertEqual({p.email for p in people}, {'treasurer@example.org', 'new@example.org'})
                self.assertTrue(all('treasurer' in p.roles for p in people))
        client = Mock()
        client.get_users.return_value = [{'id': 'active', 'enabled': True}, {'id': 'disabled', 'enabled': False}]
        client.get_client_id.return_value = 'client'
        client.get_composite_client_roles_of_user.return_value = [{'name': 'secretary'}]
        with patch('keycloak_service.get_keycloak_admin_client', return_value=client):
            self.assertEqual(keycloak_directory(None, {'client_id': 'invoices'})[0][1], {'secretary'})
        self.assertEqual(client.get_composite_client_roles_of_user.call_count, 1)
