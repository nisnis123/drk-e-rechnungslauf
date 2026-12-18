"""Recipient-wide delivery, action priority and transactional digest lifecycle."""
import json
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from unittest import TestCase
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_notifications
from core.browser_sessions import get_configuration
from core.operations import operation
from models.budget import Budget
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.notifications import NotificationEvent, NotificationWindow, TaskNotificationReceipt
from models.user_org_unit import UserOrgUnit
from workflows.notification_batch import notification_kinds
from workflows.notifications import internal_mail


class NotificationDigestTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    setUp = test_notifications.NotificationTests.setUp
    headers = test_notifications.NotificationTests.headers
    make_invoice = test_notifications.NotificationTests.make_invoice
    execute = test_notifications.NotificationTests.execute
    age = test_notifications.NotificationTests.age
    run_at = test_notifications.NotificationTests.run_at
    confirm_mail = test_notifications.NotificationTests.confirm_mail

    def budget_stage(self, used):
        from core.budget_monitoring import reconcile
        with patch('workflows.notification_events.utcnow', return_value=self.now - timedelta(hours=1)):
            with database.SessionLocal() as db:
                budget = db.get(Budget, 1)
                budget.total_amount, budget.remaining_amount = 100, 100-used
                db.flush(); reconcile(db, [1], actor_id=2); db.commit()

    def test_bank_warning_is_red_and_first_in_next_board_digest(self):
        target = 'admin@example.org'
        self.event('leadership_info','Ein weiterer Vorgang zur Kenntnis',email=target,invoice_id=invoice_fixture_id(1))
        self.event('bank_warning','Vorzeitiger Abfluss',email=target,invoice_id=invoice_fixture_id(1))
        self.configure(leadership_info='immediate')
        self.run_at(self.now)
        mail, = self.queued(target)
        self.assertIn('bank_warning', notification_kinds(mail))
        html = self.body(mail, 'html')
        self.assertIn('#a41422',html)
        self.assertLess(html.index('Vorzeitiger Abfluss'),html.index('Ein weiterer Vorgang'))
        self.assertIn('Zahlung ohne vollständige Freigabe',self.body(mail,'plain'))

    def test_budget_warning_joins_next_board_mail_even_outside_daily_slot(self):
        self.budget_stage(90)
        self.event('leadership_info', 'Ein weiterer Vorgang zur Kenntnis', email='admin@example.org', invoice_id=invoice_fixture_id(1))
        self.configure(leadership_info='immediate')
        self.run_at(self.now)
        mail, = self.queued('admin@example.org')
        self.assertIn('budget_warning', notification_kinds(mail))
        self.assertIn('Vorwarnung', self.body(mail, 'plain'))

    def test_budget_warning_without_other_board_mail_waits_for_information_slot(self):
        self.budget_stage(90)
        self.run_at(self.now)
        self.assertEqual(self.queued('admin@example.org'), [])
        self.run_at(self.now.replace(hour=16))
        mail, = self.queued('admin@example.org')
        self.assertIn('budget_warning', notification_kinds(mail))

    def test_unlock_withdraws_unsent_lock_snapshot(self):
        self.budget_stage(110)
        self.run_at(self.now)
        self.assertTrue(any('budget_locked' in notification_kinds(m) for m in self.queued('admin@example.org')))
        self.budget_stage(50)
        self.run_at(self.now + timedelta(minutes=2))
        self.assertFalse(any('budget_locked' in notification_kinds(m) for m in self.queued('admin@example.org')))

    def test_first_digest_with_production_autoflush_disabled(self):
        from workflows.notification_dispatch import run_notifications
        self.event('leadership_info', 'Information für die Leitung', invoice_id=invoice_fixture_id(1))
        self.configure(leadership_info='immediate')
        with database.SessionLocal(autoflush=False) as db:
            count = run_notifications(db, now=self.now)
            self.assertGreater(count, 0)
            mail, = db.query(MailOutbox).filter_by(state='queued').all()
            self.assertEqual(mail.notification_kinds, {'task': None, 'leadership_info': None})
            window = db.get(NotificationWindow, ('member@example.org', 'task'))
            self.assertEqual(window.mail_id, mail.id)
            self.assertIsNotNone(db.get(TaskNotificationReceipt, (invoice_fixture_id(1), 'member@example.org')))
            db.rollback()
            self.assertEqual(db.query(MailOutbox).count(), 0)
            self.assertEqual(db.query(NotificationWindow).count(), 0)
            self.assertEqual(db.query(TaskNotificationReceipt).count(), 0)

    def event(self, kind, detail, *, email='member@example.org', invoice_id=None, budget_id=None):
        with database.SessionLocal() as db:
            with patch('workflows.notification_events.utcnow', return_value=self.now):
                mail = internal_mail(db=db, subject='Information', text_body=detail, kind=kind,
                    invoice=db.get(Invoice, invoice_id) if invoice_id else None,
                    budget=db.get(Budget, budget_id) if budget_id else None)
                mail.add_address('to', email)
                mail.send()
            db.commit()

    def queued(self, email='member@example.org'):
        with database.SessionLocal() as db:
            return [m for m in db.query(MailOutbox).filter_by(state='queued') if m.recipients == [email]]

    def body(self, mail, subtype):
        return BytesParser(policy=policy.default).parsebytes(mail.message).get_body((subtype,)).get_content()

    def configure(self, **intervals):
        with database.SessionLocal() as db:
            config = get_configuration(db)
            config.organization = {**config.organization, 'notification_policies': {
                kind: {'interval': interval} for kind, interval in intervals.items()}}
            db.commit()

    def sent_invoice(self, due):
        invoice_id = self.make_invoice(outgoing=True)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            self.assertEqual(self.execute(invoice_id).status_code, 200)
        with database.SessionLocal() as db:
            source = db.query(MailOutbox).filter_by(invoice_id=invoice_id).one()
            source.state, source.sent_at = 'sent', self.now
            db.get(Invoice, invoice_id).due_date = due
            db.commit()
        return invoice_id

    def test_first_reminder_becomes_a_treasury_task_only_after_the_due_day(self):
        email = 'treasurer@example.org'
        self.now = datetime(2026, 12, 15, 16)  # 17:00 Berlin
        self.configure(tasks='daily', reminder='never', sent_copy='never')
        due = self.now + timedelta(days=3)
        sent = self.sent_invoice(due)
        self.sent_invoice(None)
        for day in (self.now, due):
            self.run_at(day)
            self.assertEqual(self.queued(email), [])
        slot = due + timedelta(days=1)
        self.run_at(slot)
        mail, = self.queued(email)
        self.assertEqual(notification_kinds(mail), {'tasks'})
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            self.assertIn('Handlungsbedarf', body)
            self.assertIn('Zahlungsfrist abgelaufen am 18.12.2026', body)
            self.assertIn('erste Erinnerung versenden', body)
            self.assertEqual(body.count(f'id={sent}'), 1)
        with database.SessionLocal() as db:
            db.get(Invoice, sent).return_review = {'pending': True}
            db.commit()
        self.run_at(slot + timedelta(minutes=1))
        self.assertEqual(self.queued(email), [])

    def test_treasury_task_alone_is_withdrawn_when_the_overdue_date_changes(self):
        email = 'treasurer@example.org'
        self.now = datetime(2026, 12, 18, 16)
        self.configure(tasks='daily', reminder='never', sent_copy='never')
        sent = self.sent_invoice(self.now - timedelta(days=2))
        self.run_at(self.now)
        mail, = self.queued(email)
        self.assertIn('16.12.2026', self.body(mail, 'plain'))
        with database.SessionLocal() as db:
            db.get(Invoice, sent).due_date = self.now - timedelta(days=1)
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertEqual(self.queued(email), [])

    def test_overdue_task_and_reminder_share_one_entry_and_respect_return_pause(self):
        email = 'treasurer@example.org'
        self.now = datetime(2026, 12, 18, 16)
        self.configure(tasks='daily', reminder='daily', sent_copy='never')
        sent = self.sent_invoice(self.now - timedelta(days=1))
        with database.SessionLocal() as db:
            db.get(Invoice, sent).return_review = {'pending': False, 'pause_until': '2026-12-19'}
            db.commit()
        self.run_at(self.now)
        self.assertEqual(self.queued(email), [])
        self.run_at(self.now + timedelta(days=1))
        mail, = self.queued(email)
        self.assertEqual(notification_kinds(mail), {'tasks', 'reminder'})
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            self.assertEqual(body.count(f'id={sent}'), 1)
            self.assertEqual(body.count('erste Erinnerung versenden'), 1)

    def test_treasury_gets_one_berlin_17_digest_including_dispatch_and_debits(self):
        from app.mail_worker import deliver_one
        email = 'treasurer@example.org'
        self.now = datetime(2026, 12, 10, 7)
        self.configure(tasks='12h', direct_debit_info='immediate', sent_copy='daily', reminder='daily')
        self.assertEqual(self.execute().status_code, 200)
        self.age(invoice_fixture_id(1), 5)  # triggers the reminder portfolio
        outgoing = self.make_invoice(outgoing=True)
        self.age(outgoing, 1)
        self.run_at(self.now.replace(hour=9))  # 10:00 CET
        self.assertEqual(self.queued(email), [])

        self.now = self.now.replace(hour=11)
        debits = [self.make_invoice(), self.make_invoice()]
        sent = self.make_invoice(outgoing=True)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            for debit in debits:
                with database.SessionLocal() as db:
                    db.get(Invoice, debit).payment_method = 'direct_debit'
                    db.commit()
                self.assertEqual(self.execute(debit).status_code, 200)
            self.assertEqual(self.execute(sent).status_code, 200)
        with database.SessionLocal() as db:
            source = db.query(MailOutbox).filter_by(invoice_id=sent).one()
            source.state, source.sent_at = 'sent', self.now
            db.get(Invoice, sent).due_date = self.now + timedelta(days=14)
            db.commit()
        for hour in (11, 12, 15):  # noon, 13:00 and 16:00 CET
            self.run_at(self.now.replace(hour=hour))
            self.assertEqual(self.queued(email), [])

        slot = self.now.replace(hour=16)
        self.run_at(slot)
        mail, = self.queued(email)
        self.assertEqual(notification_kinds(mail), {'tasks', 'outgoing_send', 'reminder', 'direct_debit_info', 'sent_copy'})
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            for invoice_id in (outgoing, invoice_fixture_id(1), *debits, sent):
                self.assertEqual(body.count(f'id={invoice_id}'), 1)
            self.assertEqual(body.count('Keine Überweisung'), 2)

        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=slot):
            for _ in range(10):
                if not deliver_one(lambda *args: delivered.append(args[1])):
                    break
        self.assertEqual(delivered.count([email]), 1)
        self.run_at(slot + timedelta(hours=1))
        self.assertEqual(self.queued(email), [])

    def test_migration_replaces_queued_debit_information_with_discounted_payment_task(self):
        from hashlib import sha256
        from test_direct_debit import repair_discounts
        email = 'treasurer@example.org'
        self.now = datetime(2026, 12, 10, 9)
        id = self.make_invoice()
        with database.SessionLocal() as db:
            bill = db.get(Invoice, id)
            bill.payment_method = 'direct_debit'
            bill.document_format = 'incoming'
            bill.xml_blob = b'<synthetic/>'
            digest = sha256(bill.xml_blob).hexdigest()
            bill.validation_report = {'input_sha256': digest}
            bill.invoice_date = self.now
            bill.document_data = {'_artifacts': {'xml_sha256': digest}, 'metadata': {'rechnungsdatum': '2026-12-10', 'waehrung': 'EUR',
                'zahlbetrag': '100.00', 'gesamtbetrag_brutto': '100.00',
                'zahlungsbedingung_text': '#SKONTO#TAGE=7#PROZENT=2.50#\n#SKONTO#TAGE=14#PROZENT=1.50#'}}
            db.commit()
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            approved = self.execute(id)
            self.assertEqual(approved.status_code, 200, approved.text)
        slot = self.now.replace(hour=16)
        self.run_at(slot)
        first, = self.queued(email)
        self.assertIn('Keine Überweisung', self.body(first, 'plain'))
        repair_discounts()
        self.run_at(slot + timedelta(minutes=5))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, first.id).state, 'cancelled')
        self.assertEqual(self.queued(email), [])
        self.run_at(slot + timedelta(days=1))  # next treasury slot, 17:00 Europe/Berlin
        replacement, = self.queued(email)
        for subtype in ('plain', 'html'):
            body = self.body(replacement, subtype)
            self.assertIn('Handlungsbedarf', body)
            self.assertIn('automatisch von Lastschrift auf Überweisung', body)
            self.assertIn('2,5 % Skonto bis 17.12.2026 · Zahlbetrag 97,50 EUR', body)
            self.assertIn('1,5 % Skonto bis 24.12.2026 · Zahlbetrag 98,50 EUR', body)
            self.assertNotIn('Keine Überweisung', body)

    def test_worker_holds_old_hourly_treasury_mail_and_rebuilds_it_at_17(self):
        from app.mail_worker import deliver_one
        from workflows.notification_dispatch import open_tasks, receipt, send
        email = 'treasurer@example.org'
        outgoing = self.make_invoice(outgoing=True)
        self.age(outgoing, 1)
        with database.SessionLocal() as db:
            task = next(t for t in open_tasks(db) if t.invoice.id == outgoing)
            old_id = send(db, email, 'outgoing_send', self.now, 'Alte Versandaufgabe', '',
                          [(task.invoice, task.detail(self.now))])
            receipt(db, email, task, self.now)
            db.commit()
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=self.now):
            self.assertFalse(deliver_one(lambda *args: self.fail('Premature treasury mail')))
        self.assertEqual([m.id for m in self.queued(email)], [old_id])
        self.run_at(self.now.replace(hour=15))
        mail, = self.queued(email)
        self.assertNotEqual(mail.id, old_id)
        self.assertIn(f'id={outgoing}', self.body(mail, 'plain'))

    def test_two_requests_can_each_be_traced_to_the_same_digest(self):
        with self.assertLogs('operations') as logs:
            with operation('api') as first:
                self.event('budget_created', 'Erster Vorgang', budget_id=1)
            with operation('api') as second:
                self.event('budget_updated', 'Zweiter Vorgang', budget_id=1)
            with operation('notification-worker') as batch:
                self.run_at(self.now.replace(hour=16))
        mail, = self.queued()
        self.assertEqual(mail.request_id, batch)
        records = [json.loads(row.getMessage()) for row in logs.records]
        links = [row for row in records if row['event'] == 'notification.linked']
        self.assertCountEqual([(row['origin_id'], row['mail_id']) for row in links],
                              [(first, mail.id), (second, mail.id)])
        for reference in (first, second):
            found = self.client.get('/api/v1/mail-outbox', params={'request_id': reference, 'state': 'all'},
                                    headers=self.headers('treasurer'))
            self.assertEqual([row['id'] for row in found.json()['items']], [mail.id])

    def test_task_budget_and_leadership_notices_share_one_mail_and_one_transaction_row(self):
        self.event('budget_created', 'Neues Budget <2026>', budget_id=1)
        self.event('budget_updated', 'Geänderter Budgetrahmen', budget_id=1, email='Member@EXAMPLE.ORG')
        self.event('leadership_info', 'Freigabe zur Information', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Kein Zugriff', budget_id=2, email='outsider@example.org')
        self.run_at(self.now.replace(hour=16))
        mails = self.queued()
        self.assertEqual(len(mails), 1)
        mail = mails[0]
        self.assertEqual(notification_kinds(mail), {'task', 'budget_created', 'budget_updated', 'leadership_info'})
        self.assertEqual(mail.purpose, 'notification.digest')
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            self.assertLess(body.index('Handlungsbedarf'), body.index('TEST-1'))
            self.assertLess(body.index('TEST-1'), body.index('Zur Information'))
            self.assertIn('Geänderter Budgetrahmen', body)
            self.assertIn('Freigabe zur Information', body)
            self.assertEqual(body.count('Nächster Schritt:'), 1)
            self.assertEqual(body.count(f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}'), 1)
            self.assertEqual(body.count('/budget/buchungen?budget=1'), 1)
            self.assertNotIn('Kein Zugriff', body)
        self.assertIn('Neues Budget &lt;2026&gt;', self.body(mail, 'html'))
        with database.SessionLocal() as db:
            self.assertEqual({w.mail_id for w in db.query(NotificationWindow).filter_by(recipient='member@example.org')}, {mail.id})
            self.assertEqual({e.mail_id for e in db.query(NotificationEvent).filter_by(recipient='member@example.org')}, {mail.id})
        self.run_at(self.now.replace(hour=16, minute=1))
        self.assertEqual([m.id for m in self.queued()], [mail.id])

    def test_inapplicable_approval_is_discarded_even_for_a_user_with_read_access(self):
        self.event('budget_created', 'Nur Information', budget_id=1, email='admin@example.org')
        with operation('api') as origin:
            self.event('approval', 'Bitte genehmigen', invoice_id=invoice_fixture_id(1), email='admin@example.org')
        with self.assertLogs('operations') as logs:
            self.run_at(self.now.replace(hour=16))
        records = [json.loads(row.getMessage()) for row in logs.records]
        skipped, = [e for e in records if e.get('origin_id') == origin]
        self.assertEqual((skipped['state'], skipped['error_code']), ('skipped', 'NOTICE_SUPERSEDED'))
        mail, = self.queued('admin@example.org')
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            self.assertIn('Nur Information', body)
            self.assertNotIn('Bitte genehmigen', body)
            self.assertNotIn('Handlungsbedarf', body)

    def test_information_does_not_pull_forward_an_assignment(self):
        self.configure(task='weekly')
        self.event('budget_created', 'Nur zur Information', budget_id=1)
        self.event('leadership_info', 'Information zum offenen Vorgang', invoice_id=invoice_fixture_id(1))
        self.run_at(self.now.replace(hour=16))
        mail, = self.queued()
        self.assertNotIn('task', notification_kinds(mail))
        for subtype in ('plain', 'html'):
            body = self.body(mail, subtype)
            self.assertIn('Information zum offenen Vorgang', body)
            self.assertNotIn('Nächster Schritt:', body)
            self.assertNotIn('Handlungsbedarf', body)

    def test_hourly_events_at_minutes_one_and_fifty_nine_share_the_next_digest(self):
        self.configure(task='never', status='1h')
        hour = self.now
        for minute in (1, 59):
            self.now = hour.replace(minute=minute)
            self.event('status', f'Änderung um Minute {minute}', invoice_id=invoice_fixture_id(1))
            self.run_at()
            self.assertEqual(self.queued(), [])
        self.now = hour.replace(minute=0) + timedelta(hours=1, seconds=10)
        self.event('status', 'Gehört zur nächsten Stunde', invoice_id=invoice_fixture_id(1))
        self.run_at()
        mail, = self.queued()
        body = self.body(mail, 'plain')
        self.assertIn('Änderung um Minute 1', body)
        self.assertIn('Änderung um Minute 59', body)
        self.assertNotIn('Gehört zur nächsten Stunde', body)

    def test_worker_delivers_exactly_one_mail_for_all_due_kinds(self):
        from app.mail_worker import deliver_one
        self.event('budget_created', 'Budgetinformation', budget_id=1)
        self.event('leadership_info', 'Leitungsinformation', invoice_id=invoice_fixture_id(1))
        at = self.now.replace(hour=16)
        self.run_at(at)
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=at):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
            self.assertFalse(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][1], ['member@example.org'])
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).one()
            self.assertEqual(mail.state, 'sent')
            self.assertEqual({w.mail_id for w in db.query(NotificationWindow)}, {mail.id})

    def test_each_kind_keeps_its_own_cadence_and_does_not_pull_future_information_forward(self):
        self.configure(task='never', status='1h')
        self.event('status', 'Erste Änderung', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Budget heute', budget_id=1)
        self.run_at(self.now.replace(hour=16))
        first, = self.queued()
        self.assertEqual(notification_kinds(first), {'status', 'budget_created'})
        self.confirm_mail('status', self.now.replace(hour=16))
        self.event('status', 'Zweite Änderung', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Budget morgen', budget_id=1)
        self.run_at(self.now.replace(hour=17))
        second, = self.queued()
        self.assertEqual(notification_kinds(second), {'status'})
        self.assertNotIn('Budget morgen', self.body(second, 'plain'))
        self.confirm_mail('status', self.now.replace(hour=17))
        self.run_at(self.now.replace(hour=16) + timedelta(days=1))
        third, = self.queued()
        self.assertIn('Budget morgen', self.body(third, 'plain'))

    def test_worker_cancels_stale_task_bundle_and_scheduler_restores_information(self):
        from app.mail_worker import deliver_one
        self.event('budget_created', 'Budget bleibt relevant', budget_id=1)
        at = self.now.replace(hour=16)
        self.run_at(at)
        old, = self.queued()
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = False
            db.commit()
        delivered = []
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=at):
            self.assertTrue(deliver_one(lambda *args: delivered.append(args)))
        self.assertEqual(delivered, [])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, old.id).state, 'cancelled')
            self.assertIsNone(db.get(TaskNotificationReceipt, (invoice_fixture_id(1), 'member@example.org')))
            self.assertEqual(db.query(NotificationEvent).filter_by(processed_at=None).count(), 1)
        self.run_at(at + timedelta(days=1))
        rebuilt, = self.queued()
        self.assertEqual(notification_kinds(rebuilt), {'budget_created'})
        self.assertIn('Budget bleibt relevant', self.body(rebuilt, 'plain'))

    def test_replanning_one_kind_restores_all_parts_and_the_previous_sent_windows(self):
        from api.notification_settings import reconsider_queued
        self.configure(task='never', status='immediate', budget_created='immediate')
        self.event('status', 'Erste Änderung', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Erstes Budget', budget_id=1)
        self.run_at()
        previous, = self.queued()
        self.confirm_mail('status', self.now)
        self.event('status', 'Zweite Änderung', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Zweites Budget', budget_id=1)
        self.run_at(self.now + timedelta(minutes=1))
        pending, = self.queued()
        with database.SessionLocal() as db:
            reconsider_queued(db, {'budget_created'}, 'member@example.org')
            db.commit()
            self.assertEqual(db.get(MailOutbox, pending.id).state, 'cancelled')
            self.assertEqual({w.mail_id for w in db.query(NotificationWindow)}, {previous.id})
        self.run_at(self.now + timedelta(minutes=2))
        rebuilt, = self.queued()
        self.assertEqual(notification_kinds(rebuilt), {'status', 'budget_created'})
        body = self.body(rebuilt, 'plain')
        self.assertIn('Zweite Änderung', body)
        self.assertIn('Zweites Budget', body)
        self.assertNotIn('Erste Änderung', body)

    def test_uncertain_bundle_is_preserved_and_its_events_are_not_replayed(self):
        self.configure(task='never', status='immediate', budget_created='immediate')
        self.event('status', 'Änderung', invoice_id=invoice_fixture_id(1))
        self.event('budget_created', 'Budget', budget_id=1)
        self.run_at()
        pending, = self.queued()
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, pending.id)
            mail.state, mail.attempt_count = 'uncertain', 1
            db.commit()
        self.run_at(self.now + timedelta(days=1))
        self.assertEqual(self.queued(), [])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).count(), 1)
            self.assertEqual(db.query(NotificationEvent).filter_by(processed_at=None).count(), 0)

    def test_new_kind_joins_an_unattempted_mail_from_the_previous_poll(self):
        self.configure(status='immediate')
        self.run_at()
        old, = self.queued()
        with operation('api') as origin:
            self.event('status', 'Später hinzugekommene Information', invoice_id=invoice_fixture_id(1))
        with self.assertLogs('operations') as logs:
            self.run_at(self.now + timedelta(minutes=1))
        combined, = self.queued()
        events = [json.loads(row.getMessage()) for row in logs.records]
        self.assertCountEqual([(e['mail_id'], e['state']) for e in events if e['event'] == 'mail.delivery'],
                              [(old.id, 'cancelled'), (combined.id, 'queued')])
        self.assertEqual([e['mail_id'] for e in events if e.get('origin_id') == origin], [combined.id])
        self.assertEqual(notification_kinds(combined), {'task', 'status'})
        self.assertIn('Später hinzugekommene Information', self.body(combined, 'plain'))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, old.id).state, 'cancelled')
            self.assertEqual(db.get(NotificationWindow, ('member@example.org', 'task')).mail_id, combined.id)
            self.assertEqual(db.get(NotificationWindow, ('member@example.org', 'status')).mail_id, combined.id)
