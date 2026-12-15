"""Policy API authorization, personal boundaries and calendar-based digests."""
import os
import time
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from unittest import TestCase
from unittest.mock import patch

import test_mailbox
import test_notifications
from invoice_fixture_ids import invoice_fixture_id
import database
from core.notification_policy import KINDS, effective_interval, is_due
from core.browser_sessions import get_configuration
from models.notifications import NotificationEvent, NotificationPreference, NotificationWindow
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from workflows.notifications import internal_mail

ADMIN = '/api/v1/admin/notifications'
PERSONAL = '/api/v1/users/me/notifications'


class NotificationSettingsAPI(TestCase):
    local_session = test_mailbox.MailboxTests.local_session
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    setUp = test_mailbox.MailboxTests.setUp

    def update(self, **changes):
        state = self.client.get(ADMIN).json()
        data = {'revision': state['revision'], 'policies': {
            row['kind']: {'interval': row['interval'], 'user_overridable': row['user_overridable']} for row in state['types']}}
        for kind, change in changes.items():
            data['policies'][kind].update(change)
        return self.client.put(ADMIN, headers=self.origin, json=data)

    def personal(self, intervals):
        state = self.client.get(PERSONAL).json()
        return self.client.put(PERSONAL, headers=self.origin, json={
            'revision': state['revision'], 'policy_revision': state['policy_revision'], 'intervals': intervals})

    def test_only_admin_controls_types_and_validates_intervals_and_task_optouts(self):
        self.assertEqual(self.client.get(ADMIN).status_code, 200)
        self.assertEqual(self.update(status={'interval': '2h'}).status_code, 422)
        self.assertEqual(self.update(task={'user_overridable': True}).status_code, 422)
        self.assertEqual(self.update(inbox_reminder={'user_overridable': True}).status_code, 422)
        self.assertEqual(self.update(inbox_reminder={'interval': 'never'}).status_code, 200)
        self.assertEqual(self.update(approval={'interval': 'never'}).status_code, 200)
        self.local_session(roles=[], username='member', subject='member')
        self.assertEqual(self.client.get(ADMIN).status_code, 403)
        self.assertEqual(self.client.put(ADMIN, headers=self.origin, json={'revision': 1, 'policies': {}}).status_code, 403)
        self.assertEqual(self.client.get(PERSONAL).status_code, 200)

    def test_treasury_settings_only_allow_daily_or_disabled(self):
        self.assertEqual(self.update(sent_copy={'user_overridable': True}).status_code, 200)
        self.assertEqual(self.personal({'sent_copy': 'immediate'}).status_code, 422)
        self.assertEqual(self.personal({'sent_copy': 'never'}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(effective_interval(db, 'sent_copy', self.admin_id), 'never')
        for kind in ('tasks', 'direct_debit_info', 'sent_copy'):
            for interval in ('immediate', '12h'):
                self.assertEqual(self.update(**{kind: {'interval': interval}}).status_code, 422)
            result = self.update(**{kind: {'interval': 'never'}})
            self.assertEqual(result.status_code, 200)
            item = next(row for row in result.json()['types'] if row['kind'] == kind)
            self.assertTrue(item['treasury_daily'])
            self.assertEqual(item['interval'], 'never')

    def test_personal_view_shows_the_actual_treasury_schedule(self):
        self.assertEqual(self.update(reminder={'interval': 'immediate'}).status_code, 200)
        self.local_session(roles=['treasurer'], username='cashier', subject='cashier')
        types = {row['kind']: row for row in self.client.get(PERSONAL).json()['types']}
        for kind in ('outgoing_send', 'reminder', 'sent_copy', 'tasks', 'direct_debit_info'):
            self.assertTrue(types[kind]['treasury_daily'])
            self.assertEqual(types[kind]['effective_interval'], 'daily')
        self.assertFalse(types['inbox_reminder']['treasury_daily'])
        self.local_session(roles=[], username='member', subject='member')
        types = {row['kind']: row for row in self.client.get(PERSONAL).json()['types']}
        self.assertEqual(types['outgoing_send']['effective_interval'], '1h')
        self.assertEqual(types['reminder']['effective_interval'], 'immediate')

    def test_personal_optout_needs_permission_and_important_cannot_be_disabled(self):
        self.assertEqual(self.personal({'status': 'never'}).status_code, 422)
        self.assertEqual(self.update(status={'user_overridable': True}, declined={'user_overridable': True}).status_code, 200)
        self.assertEqual(self.personal({'status': 'never', 'declined': 'weekly'}).status_code, 200)
        self.assertEqual(self.personal({'declined': 'never'}).status_code, 422)
        self.assertEqual(self.personal({'task': 'weekly'}).status_code, 422)
        self.assertEqual(self.personal({'inbox_reminder': 'never'}).status_code, 422)
        self.assertEqual(self.personal({'unknown': 'daily'}).status_code, 422)
        self.assertEqual(self.personal({'status': '2h'}).status_code, 422)
        with self.sessions() as db:
            self.assertEqual(effective_interval(db, 'status', self.admin_id), 'never')
            self.assertEqual(effective_interval(db, 'declined', self.admin_id), 'weekly')
        self.assertEqual(self.update(status={'user_overridable': False}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(effective_interval(db, 'status', self.admin_id), 'daily')
        self.assertEqual(self.update(declined={'interval': 'never'}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(effective_interval(db, 'declined', self.admin_id), 'never')

    def test_stale_changes_and_cross_origin_are_rejected_preferences_are_personal(self):
        self.update(status={'user_overridable': True})
        before = self.client.get(PERSONAL).json()
        self.assertEqual(self.personal({'status': '8h'}).status_code, 200)
        stale = self.client.put(PERSONAL, headers=self.origin, json={'revision': before['revision'],
            'policy_revision': before['policy_revision'], 'intervals': {'status': 'never'}})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.put(PERSONAL, headers={'Origin': 'https://foreign.invalid'}, json={
            'revision': 1, 'policy_revision': before['policy_revision'], 'intervals': {}}).status_code, 403)
        other = self.local_session(roles=[], username='other', subject='other')
        state = self.client.get(PERSONAL).json()
        status = next(row for row in state['types'] if row['kind'] == 'status')
        self.assertIsNone(status['override'])
        self.assertEqual(self.personal({'status': 'never'}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(effective_interval(db, 'status', self.admin_id), '8h')
            self.assertEqual(effective_interval(db, 'status', other), 'never')

    def test_policy_change_withdraws_unattempted_snapshots_but_not_uncertain_mail(self):
        with self.sessions() as db:
            from workflows.mail import Mail
            from core.browser_sessions import utcnow
            for state in ('queued', 'uncertain'):
                mail = Mail('test', text_body='test', db=db, purpose='notification.status')
                mail.add_address('to', 'person@example.org')
                mail.send()
                row = db.get(MailOutbox, mail.outbox_id)
                row.state = state
                db.add(NotificationEvent(recipient='person@example.org', kind='status', budget_id=1,
                    detail='test', created_at=utcnow(), processed_at=utcnow(), mail_id=row.id))
            db.commit()
        self.assertEqual(self.update(status={'interval': 'never'}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual({m.state for m in db.query(MailOutbox)}, {'cancelled', 'uncertain'})
            self.assertEqual(db.query(NotificationEvent).filter_by(processed_at=None).count(), 1)


class NotificationDeliveryPolicy(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    setUp = test_notifications.NotificationTests.setUp
    headers = test_notifications.NotificationTests.headers
    make_invoice = test_notifications.NotificationTests.make_invoice
    execute = test_notifications.NotificationTests.execute
    age = test_notifications.NotificationTests.age
    run_at = test_notifications.NotificationTests.run_at
    messages = test_notifications.NotificationTests.messages
    confirm_mail = test_notifications.NotificationTests.confirm_mail

    def configure(self, kind, interval, personal=False):
        with database.SessionLocal() as db:
            config = get_configuration(db)
            config.organization = {**config.organization, 'notification_policies': {
                **config.organization.get('notification_policies', {}), kind: {'interval': interval, 'user_overridable': personal}}}
            db.commit()

    def event(self, kind='status', email='member@example.org', detail='Änderung', invoice_id=invoice_fixture_id(1)):
        with database.SessionLocal() as db:
            with patch('workflows.notification_events.utcnow', return_value=self.now):
                mail = internal_mail(db=db, subject='Information', text_body=detail, invoice=db.get(Invoice, invoice_id), kind=kind)
                mail.add_address('to', email)
                mail.send()
            db.commit()

    def test_all_intervals_and_weekday_local_time_dst_boundaries(self):
        first = datetime(2026, 10, 23, 10)
        self.assertTrue(is_due('immediate', first, first))
        self.assertFalse(is_due('never', first + timedelta(days=20), first))
        self.assertFalse(is_due('1h', first.replace(minute=59), first.replace(minute=1)))
        self.assertTrue(is_due('1h', first.replace(hour=11), first.replace(minute=59)))
        for hours in (8, 12):
            self.assertFalse(is_due(f'{hours}h', first + timedelta(hours=hours, seconds=-1), first))
            self.assertTrue(is_due(f'{hours}h', first + timedelta(hours=hours), first))
        self.assertFalse(is_due('daily', first.replace(hour=15, minute=59), first))
        self.assertTrue(is_due('daily', first.replace(hour=16), first))
        self.assertFalse(is_due('daily', first.replace(hour=17), first))
        self.assertFalse(is_due('weekly', first.replace(hour=16), first))  # Friday
        self.assertTrue(is_due('weekly', datetime(2026, 10, 24, 16), first))
        self.assertFalse(is_due('weekly', datetime(2026, 10, 24, 16, 1), first, datetime(2026, 10, 24, 16)))
        with patch.dict(os.environ, {'TZ': 'Europe/Berlin'}):
            time.tzset()
            self.assertTrue(is_due('daily', datetime(2026, 10, 24, 14), first))
            self.assertFalse(is_due('daily', datetime(2026, 10, 25, 14), first))
            self.assertTrue(is_due('daily', datetime(2026, 10, 25, 15), first))
        time.tzset()

    def test_events_accumulate_table_and_buttons_at_daily_slot_only(self):
        self.event(detail='<script>unsafe</script>')
        self.event(detail='Weitere Änderung')
        self.event(email='outsider@example.org')  # No permission: discarded.
        self.run_at(self.now.replace(hour=15, minute=59))
        self.assertEqual(self.messages('status'), [])
        self.run_at(self.now.replace(hour=16))
        rows = self.messages('status')
        self.assertEqual(len(rows), 1)
        parsed = BytesParser(policy=policy.default).parsebytes(rows[0].message)
        html = parsed.get_body(('html',)).get_content()
        self.assertIn('<thead>', html)
        self.assertIn('Vorgang öffnen', html)
        self.assertIn('Weitere Änderung', html)
        self.assertNotIn('<script>', html)
        self.assertEqual(html.count(f'RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}"'), 1)
        self.confirm_mail('status', self.now.replace(hour=16))
        self.event(detail='Späte Änderung')
        self.run_at(self.now.replace(hour=16, minute=1))
        self.assertEqual(len(self.messages('status')), 1)

    def test_personal_interval_and_never_enforced_in_dispatcher(self):
        self.configure('status', 'daily', personal=True)
        with database.SessionLocal() as db:
            db.add(NotificationPreference(user_id=1, intervals={'status': '1h'}))
            db.commit()
        self.event()
        self.run_at(self.now + timedelta(minutes=59))
        self.assertEqual(self.messages('status'), [])
        self.run_at(self.now + timedelta(hours=1))
        self.assertEqual(len(self.messages('status')), 1)
        self.configure('status', 'never', personal=True)
        self.event()
        self.confirm_mail('status', self.now + timedelta(hours=1))
        self.run_at(self.now + timedelta(hours=2))
        self.assertEqual(len(self.messages('status')), 1)

    def test_closed_invoice_has_no_pending_changed_notice(self):
        self.event()
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.status, invoice.is_archived = InvoiceStatus.PAID, True
            db.commit()
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(self.messages('status'), [])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(NotificationEvent).filter_by(processed_at=None).count(), 0)

    def test_customer_mail_is_immediate_without_bcc_copies_wait_for_acceptance(self):
        self.configure('sent_copy', 'immediate')
        id = self.make_invoice(outgoing=True)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            self.assertEqual(self.execute(id).status_code, 200)
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=id).one()
            self.assertEqual(mail.recipients, ['recipient@example.org'])
            self.assertEqual(mail.state, 'queued')
            self.assertIsNone(BytesParser(policy=policy.default).parsebytes(mail.message)['Bcc'])
            self.assertEqual([e.recipient for e in db.query(NotificationEvent).filter_by(kind='sent_copy')],
                             ['treasurer@example.org'])
        self.run_at()
        self.assertEqual(self.messages('sent_copy'), [])
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=id).one()
            mail.state, mail.sent_at = 'sent', self.now
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(self.messages('sent_copy'), [])
        self.run_at(self.now.replace(hour=15))
        self.assertEqual(len(self.messages('sent_copy')), 1)
        self.assertEqual(self.messages('sent_copy', 'member@example.org'), [])

    def test_legacy_immediate_treasury_preferences_join_the_daily_mail(self):
        self.configure('reminder', 'immediate')
        self.configure('tasks', 'immediate')
        self.assertEqual(self.execute().status_code, 200)
        test_notifications.NotificationTests.age(self, invoice_fixture_id(1), 10)
        self.run_at()
        email = 'treasurer@example.org'
        self.assertEqual(self.messages('reminder', email), [])
        self.assertEqual(self.messages('tasks', email), [])
        slot = self.now.replace(hour=15)
        self.run_at(slot)
        mail, = self.messages('tasks', email)
        self.assertEqual([m.id for m in self.messages('reminder', email)], [mail.id])
        self.confirm_mail('reminder', slot)
        self.run_at(slot + timedelta(minutes=1))
        self.assertEqual(len(self.messages('reminder', email)), 1)
        self.assertEqual(len(self.messages('tasks', email)), 1)

    def test_payment_cancels_queued_progress_and_only_sends_completion(self):
        self.configure('status', 'immediate')
        self.event()
        self.run_at()
        self.assertEqual(len(self.messages('status')), 1)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            self.assertEqual(self.execute().status_code, 200)
            self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).status, InvoiceStatus.PAID)
            self.assertEqual(self.messages('status')[0].state, 'cancelled')
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='status', processed_at=None).count(), 0)
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='paid', recipient='member@example.org').count(), 1)
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(len(self.messages('paid', 'member@example.org')), 1)

    def test_delivery_worker_observes_local_slot_without_blocking_customer_mail(self):
        from app.mail_worker import deliver_one
        from workflows.mail import Mail
        with database.SessionLocal() as db:
            for kind in ('notification.status', 'SENT2CUSTOMER'):
                mail = Mail('test', text_body='test', db=db, purpose=kind)
                mail.add_address('to', 'member@example.org')
                mail.send()
            db.commit()
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
            self.assertFalse(deliver_one(lambda *args: delivered.append(args)))
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(purpose='SENT2CUSTOMER').one().state, 'sent')
            self.assertEqual(db.query(MailOutbox).filter_by(purpose='notification.status').one().state, 'queued')
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now.replace(hour=16)):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 2)

    def test_disabled_internal_copies_do_not_require_treasury_lookup(self):
        self.configure('sent_copy', 'never')
        id = self.make_invoice(outgoing=True)
        with patch('core.role_recipients.treasury_bcc', side_effect=AssertionError('disabled copies must not resolve recipients')):
            response = self.execute(id)
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).one().recipients, ['recipient@example.org'])
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='sent_copy').count(), 0)

    def test_replanning_a_new_task_keeps_receipts_for_previously_delivered_tasks(self):
        from api.notification_settings import reconsider_queued
        from models.notifications import TaskNotificationReceipt
        self.run_at()
        self.confirm_mail('task', self.now)
        new_id = self.make_invoice()
        # A different person assigns this new task to the member.
        from models.audit import AuditEvent
        with database.SessionLocal() as db:
            db.get(Invoice, new_id).creator_id = 3
            db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(new_id)).delete()
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        with database.SessionLocal() as db:
            reconsider_queued(db, {'task'}, 'member@example.org')
            db.commit()
            self.assertIsNotNone(db.get(TaskNotificationReceipt, (invoice_fixture_id(1), 'member@example.org')))
            self.assertIsNone(db.get(TaskNotificationReceipt, (new_id, 'member@example.org')))
        self.run_at(self.now + timedelta(minutes=2))
        rows = [m for m in self.messages('task', 'member@example.org') if m.state == 'queued']
        self.assertEqual(len(rows), 1)
        html = BytesParser(policy=policy.default).parsebytes(rows[0].message).get_body(('html',)).get_content()
        self.assertIn(f'id={new_id}"', html)
        self.assertNotIn(f'id={invoice_fixture_id(1)}"', html)
