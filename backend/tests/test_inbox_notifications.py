"""Intake reminders, escalation scopes, durable cadence and permission-checked links."""
import os
import time
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from invoice_fixture_ids import invoice_fixture_id
import database
import test_notifications
import test_notification_settings
from models.identity import UserIdentity
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMessage
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit

KIND = 'inbox_reminder'
BASE = '/api/v1/inbox'


class InboxNotificationTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    headers = test_notifications.NotificationTests.headers
    run_at = test_notifications.NotificationTests.run_at
    messages = test_notifications.NotificationTests.messages
    confirm_mail = test_notifications.NotificationTests.confirm_mail
    configure = test_notification_settings.NotificationDeliveryPolicy.configure

    def setUp(self):
        test_notifications.NotificationTests.setUp(self)
        self.now = self.now.replace(hour=10)
        with database.SessionLocal() as db:
            db.get(UserIdentity, 'notification-user-4').local_roles = ['secretary']
            db.get(Invoice, invoice_fixture_id(1)).is_archived = True
            db.commit()

    def incoming(self, days=4, *, status='new', budget=None, message_state='review', related_to=None):
        identifier = str(uuid4())
        with database.SessionLocal() as db:
            at = self.now - timedelta(days=days)
            message_id = db.get(InboxDocument, related_to).message_id if related_to else str(uuid4())
            if not related_to:
                db.add(InboxMessage(id=message_id, source_key='synthetic', remote_key=identifier,
                    remote_id=identifier, subject='Private outer subject', sender='vendor@example.org',
                    preview_text='Private unrelated outer body', imported_at=at, status=message_state))
                db.flush()
            raw = b'%PDF synthetic invoice'
            db.add(InboxDocument(id=identifier, message_id=message_id, filename='Rechnung <test>.pdf',
                media_type='application/pdf', content=raw, sha256=sha256(raw).hexdigest(),
                status=status, budget_id=budget, related_to=related_to, created_at=at, modified_at=at,
                extracted={'metadata': {'rechnungsnummer': 'SYNTHETIC'}}))
            db.commit()
        return identifier

    def body(self, mail, kind='plain'):
        return BytesParser(policy=policy.default).parsebytes(mail.message).get_body((kind,)).get_content()

    def listing(self, document_id, user='admin', roles=None):
        return self.client.get(BASE + '/documents', params={'document_id': document_id, 'state': 'all'},
                               headers=self.headers(user, roles or []))

    def test_four_day_boundary_and_one_daily_secretariat_mail(self):
        self.incoming()
        self.run_at(self.now - timedelta(days=1))
        self.assertEqual(self.messages(KIND), [])
        self.run_at()
        self.assertEqual(len(self.messages(KIND, 'outsider@example.org')), 1)
        self.assertEqual(self.messages(KIND, 'admin@example.org'), [])
        self.confirm_mail(KIND, self.now + timedelta(minutes=1))
        self.run_at(self.now + timedelta(minutes=2))
        self.assertEqual(len(self.messages(KIND)), 1)
        self.run_at(self.now + timedelta(days=1))
        self.assertEqual(len(self.messages(KIND)), 2)

    def test_seven_day_boundary_escalates_to_board_not_budget_owners_or_treasury(self):
        self.incoming(days=7)
        self.run_at(self.now - timedelta(seconds=1))  # Before daily slot and escalation threshold.
        self.assertEqual(self.messages(KIND), [])
        self.run_at(self.now)
        self.assertEqual({mail.recipients[0] for mail in self.messages(KIND)}, {'outsider@example.org'})
        self.run_at(self.now.replace(hour=16))
        self.assertEqual({mail.recipients[0] for mail in self.messages(KIND)},
                         {'outsider@example.org', 'admin@example.org'})
        self.assertIn('Eskalation zur Kenntnis', self.body(self.messages(KIND, 'admin@example.org')[0]))

    def test_overview_lists_open_cases_once_with_escaped_table_and_direct_links(self):
        old = self.incoming(days=7)
        alternative = self.incoming(days=7, related_to=old)
        young = self.incoming(days=1, status='assigned', budget=1)
        quarantined = self.incoming(days=5, status='quarantined')
        excluded = [self.incoming(days=10, status=status) for status in ('converted', 'ignored')]
        excluded.append(self.incoming(days=10, message_state='spam'))
        self.run_at()
        self.run_at(self.now.replace(hour=16))
        for mail in (m for m in self.messages(KIND) if m.state == 'queued'):
            html = self.body(mail, 'html')
            self.assertIn('<thead>', html)
            self.assertIn('Rechnung &lt;test&gt;.pdf', html)
            secretary = mail.recipients == ['outsider@example.org']
            self.assertEqual(html.count(f'/posteingang?document={old}"'), 1)
            for doc_id in (young, quarantined):
                self.assertEqual(html.count(f'/posteingang?document={doc_id}"'), int(secretary))
            self.assertEqual('Handlungsbedarf' in html, secretary)
            for doc_id in [alternative, *excluded]:
                self.assertNotIn(doc_id, html)
            self.assertNotIn('Private outer', html)

    def test_assignment_resets_inactivity_and_withdraws_pending_digest(self):
        doc_id = self.incoming(days=5)
        self.run_at()
        with patch('api.inbox.utcnow', return_value=self.now):
            result = self.client.put(BASE + f'/documents/{doc_id}/assignment',
                headers=self.headers('outsider', ['secretary']),
                json={'version': 1, 'budget_id': 1, 'reason': 'Zuständiges Budget ausgewählt'})
        self.assertEqual(result.status_code, 200, result.text)
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(self.messages(KIND)[0].state, 'cancelled')
        self.run_at(self.now + timedelta(days=4))
        self.assertEqual([mail.state for mail in self.messages(KIND)], ['cancelled', 'queued'])

    def test_activity_on_an_alternative_resets_the_whole_case(self):
        primary = self.incoming(days=8)
        self.incoming(days=1, related_to=primary)
        self.run_at()
        self.assertEqual(self.messages(KIND), [])

    def test_escalation_link_grants_read_only_unassigned_access_and_no_mail_body(self):
        doc_id = self.incoming(days=7)
        with patch('core.inbox_reminders.utcnow', return_value=self.now):
            response = self.listing(doc_id)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['total'], 1)
            self.assertTrue(response.json()['items'][0]['read_only'])
            self.assertFalse(response.json()['items'][0]['can_reassign'])
            self.assertEqual(self.client.get(BASE + f'/documents/{doc_id}/details',
                params={'version': 1}, headers=self.headers('admin', [])).status_code, 200)
            self.assertEqual(self.client.get(BASE + f'/documents/{doc_id}/file',
                headers=self.headers('admin', [])).status_code, 200)
            self.assertEqual(self.client.get(BASE + f'/documents/{doc_id}/message-text',
                headers=self.headers('admin', [])).status_code, 403)
            denied = self.client.put(BASE + f'/documents/{doc_id}/assignment',
                headers=self.headers('admin', []),
                json={'version': 1, 'budget_id': 1, 'reason': 'Nicht erlaubte Änderung'})
            self.assertEqual(denied.status_code, 404, denied.text)
            self.assertEqual(self.client.post(BASE + f'/documents/{doc_id}/preview',
                headers=self.headers('admin', []), json={'version': 1}).status_code, 404)
            self.assertEqual(self.listing(doc_id, 'member').json()['total'], 0)
            secretary = self.listing(doc_id, 'outsider', ['secretary'])
            self.assertFalse(secretary.json()['items'][0]['read_only'])

    def test_reading_does_not_reset_timer_and_access_closes_when_escalation_is_resolved(self):
        old, young = self.incoming(days=7), self.incoming(days=1)
        def menu_count():
            return self.client.get('/api/v1/workspace/counts', headers=self.headers('admin', [])).json()['inbox']

        with patch('core.inbox_reminders.utcnow', return_value=self.now):
            self.assertEqual(menu_count(), 2)
            self.assertEqual(self.listing(young).json()['total'], 1)
            self.assertEqual(self.listing(old).json()['total'], 1)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(InboxDocument, old).modified_at, self.now - timedelta(days=7))
                db.get(InboxDocument, old).status = 'ignored'
                db.commit()
            self.assertEqual(self.listing(young).json()['total'], 0)
            self.assertEqual(menu_count(), 0)
            self.assertEqual(self.listing(old).json()['total'], 0)
            self.assertEqual(self.client.get(BASE + f'/documents/{young}/file',
                headers=self.headers('admin', [])).status_code, 404)

    def test_before_seven_days_board_has_no_unassigned_access_or_reminder(self):
        doc_id = self.incoming(days=6)
        self.run_at()
        self.assertEqual(self.messages(KIND, 'admin@example.org'), [])
        with patch('core.inbox_reminders.utcnow', return_value=self.now):
            self.assertEqual(self.listing(doc_id).json()['total'], 0)
            self.assertEqual(self.client.get(BASE + f'/documents/{doc_id}/details',
                params={'version': 1}, headers=self.headers('admin', [])).status_code, 404)

    def test_only_relevant_board_for_assigned_budget_and_no_duplicate_for_dual_role(self):
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=5, name='Anderer Vorstand', voted=True))
            db.flush()
            db.add(UserOrgUnit(user_id=1, org_unit_id=5, responsible=True))
            db.get(UserIdentity, 'notification-user-3').local_roles = ['secretary']
            db.commit()
        self.incoming(days=7, status='assigned', budget=1)
        self.run_at()
        self.assertEqual(len(self.messages(KIND, 'admin@example.org')), 1)
        self.assertEqual(self.messages(KIND, 'member@example.org'), [])
        self.confirm_mail(KIND, self.now)
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(len(self.messages(KIND, 'admin@example.org')), 1)

    def test_role_and_responsibility_revocation_and_disabled_accounts_drop_recipients(self):
        self.incoming(days=7)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3).one().responsible = False
            db.get(UserIdentity, 'notification-user-4').active = False
            db.commit()
        self.run_at()
        self.assertEqual(self.messages(KIND), [])

    def test_admin_interval_and_immediate_deduplication(self):
        self.incoming(days=4)
        self.configure(KIND, 'never')
        self.run_at()
        self.assertEqual(self.messages(KIND), [])
        self.configure(KIND, 'immediate')
        self.run_at(self.now + timedelta(minutes=1))
        self.confirm_mail(KIND, self.now + timedelta(minutes=1))
        self.run_at(self.now + timedelta(minutes=2))
        self.assertEqual(len(self.messages(KIND)), 1)

    def test_weekly_uses_saturday_ten_for_secretary_and_sixteen_for_board(self):
        self.incoming(days=7)
        self.configure(KIND, 'weekly')
        self.run_at()  # Friday
        self.assertEqual(self.messages(KIND), [])
        self.run_at(self.now + timedelta(days=1, minutes=-1))
        self.assertEqual(self.messages(KIND), [])
        self.run_at(self.now + timedelta(days=1))
        self.assertEqual(len(self.messages(KIND)), 1)
        self.assertEqual(self.messages(KIND)[0].recipients, ['outsider@example.org'])
        self.confirm_mail(KIND, self.now + timedelta(days=1))
        self.run_at(self.now + timedelta(days=1, minutes=1))
        self.assertEqual(len(self.messages(KIND)), 1)
        self.run_at(self.now + timedelta(days=1, hours=6))
        self.assertEqual(len(self.messages(KIND)), 2)

    def test_missed_morning_slot_is_not_sent_at_sixteen(self):
        self.incoming(days=4)
        self.run_at(self.now - timedelta(minutes=1))
        self.assertEqual(self.messages(KIND), [])
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(self.messages(KIND), [])
        self.run_at(self.now + timedelta(days=1))
        self.assertEqual(len(self.messages(KIND, 'outsider@example.org')), 1)

    def test_server_local_ten_handles_summer_and_winter_time(self):
        self.incoming(days=5)
        with patch.dict(os.environ, {'TZ': 'Europe/Berlin'}):
            time.tzset()
            self.run_at(datetime(2026, 10, 23, 7, 59))
            self.assertEqual(self.messages(KIND), [])
            self.run_at(datetime(2026, 10, 23, 8))  # 10:00 CEST
            self.assertEqual(len(self.messages(KIND)), 1)
            self.confirm_mail(KIND, datetime(2026, 10, 23, 8))
            self.run_at(datetime(2026, 10, 25, 8, 59))
            self.assertEqual(len(self.messages(KIND)), 1)
            self.run_at(datetime(2026, 10, 25, 9))  # 10:00 CET
            self.assertEqual(len(self.messages(KIND)), 2)
        time.tzset()

    def test_role_change_after_morning_delivery_does_not_send_twice_that_saturday(self):
        self.incoming(days=8)
        self.configure(KIND, 'weekly')
        with database.SessionLocal() as db:
            db.get(UserIdentity, 'notification-user-3').local_roles = ['secretary']
            db.commit()
        saturday = self.now + timedelta(days=1)
        self.run_at(saturday)
        self.confirm_mail(KIND, saturday)
        with database.SessionLocal() as db:
            db.get(UserIdentity, 'notification-user-3').local_roles = []
            db.commit()
        self.run_at(saturday.replace(hour=16))
        self.assertEqual(len(self.messages(KIND, 'admin@example.org')), 1)
        self.run_at(saturday.replace(hour=16) + timedelta(days=7))
        self.assertEqual(len(self.messages(KIND, 'admin@example.org')), 2)

    def test_worker_holds_queued_mail_until_each_recipients_slot(self):
        from app.mail_worker import deliver_one
        self.incoming(days=7)
        self.run_at()
        self.run_at(self.now.replace(hour=16))
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal):
            with patch('app.mail_worker.utcnow', return_value=self.now.replace(hour=16)):
                self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
                self.assertFalse(deliver_one(lambda *args: delivered.append(args)))
            self.assertEqual([args[1] for args in delivered], [['admin@example.org']])
            self.run_at(self.now + timedelta(days=1))
            with patch('app.mail_worker.utcnow', return_value=self.now + timedelta(days=1)):
                self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
            self.assertEqual([args[1] for args in delivered], [['admin@example.org'], ['outsider@example.org']])

    def test_worker_rechecks_completed_cases_before_sending(self):
        from app.mail_worker import deliver_one
        doc_id = self.incoming(days=4)
        self.run_at()
        with database.SessionLocal() as db:
            db.get(InboxDocument, doc_id).status = 'converted'
            db.commit()
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(delivered, [])
        self.assertEqual(self.messages(KIND)[0].state, 'cancelled')

    def test_worker_delivers_current_digest_and_uncertain_delivery_is_not_repeated(self):
        from app.mail_worker import deliver_one
        self.incoming(days=4)
        self.run_at()
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][1], ['outsider@example.org'])
        with database.SessionLocal() as db:
            db.query(MailOutbox).filter_by(purpose='notification.' + KIND).one().state = 'uncertain'
            db.commit()
        self.run_at(self.now + timedelta(days=2))
        self.assertEqual(len(self.messages(KIND)), 1)
