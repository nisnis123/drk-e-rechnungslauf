"""Own informational actions are silent; actionable mail and other people's changes remain."""
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_notifications
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.notifications import NotificationEvent, OutgoingCompletionNotice
from models.user import User
from models.user_org_unit import UserOrgUnit
from workflows.notifications import internal_mail


class SelfActionNotificationTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    setUp = test_notifications.NotificationTests.setUp
    headers = test_notifications.NotificationTests.headers
    make_invoice = test_notifications.NotificationTests.make_invoice
    execute = test_notifications.NotificationTests.execute
    age = test_notifications.NotificationTests.age
    completed_outgoing = test_notifications.NotificationTests.completed_outgoing
    run_at = test_notifications.NotificationTests.run_at
    messages = test_notifications.NotificationTests.messages

    def events(self, kind, invoice_id=None):
        with database.SessionLocal() as db:
            query = db.query(NotificationEvent).filter_by(kind=kind)
            if invoice_id:
                query = query.filter_by(invoice_id=invoice_id)
            return query.all()

    def accept_customer_mail(self, invoice_id):
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter_by(invoice_id=invoice_id):
                mail.state, mail.sent_at = 'sent', self.now
            db.commit()

    def test_info_types_suppress_only_actor_across_to_cc_and_bcc(self):
        for kind in ('status', 'paid', 'completed', 'declined', 'leadership_info',
                     'budget_created', 'budget_updated', 'budget_overrun', 'sent_copy', 'task', 'tasks', 'approval'):
            with self.subTest(kind=kind), database.SessionLocal() as db:
                mail = internal_mail(db=db, subject='Information', text_body='Aktion abgeschlossen.',
                                     invoice=db.get(Invoice, invoice_fixture_id(1)), kind=kind, actor_id=1)
                mail.add_address('to', 'MEMBER@example.org')
                mail.add_address('cc', 'member@example.org')
                mail.add_address('bcc', ['Member@EXAMPLE.ORG', 'admin@example.org'])
                mail.send()
                self.assertEqual([e.recipient for e in db.query(NotificationEvent).filter_by(kind=kind)],
                                 ['admin@example.org'])
                db.rollback()

    def test_actionable_types_keep_actor_and_system_information_keeps_recipient(self):
        for kind in ('reminder', 'inbox_reminder'):
            with self.subTest(kind=kind), database.SessionLocal() as db:
                mail = internal_mail(db=db, subject='Aufgabe', text_body='Bitte bearbeiten.',
                                     invoice=db.get(Invoice, invoice_fixture_id(1)), kind=kind, actor_id=1)
                mail.add_address('to', 'member@example.org')
                mail.send()
                self.assertEqual(db.query(NotificationEvent).filter_by(kind=kind, recipient='member@example.org').count(), 1)
                db.rollback()
        with database.SessionLocal() as db:
            mail = internal_mail(db=db, subject='Information', text_body='Systemmeldung',
                                 invoice=db.get(Invoice, invoice_fixture_id(1)), kind='status')
            mail.add_address('to', 'member@example.org')
            mail.send()
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='status').count(), 1)

    def test_payment_informs_previous_handler_but_not_paying_treasurer(self):
        self.assertEqual(self.execute().status_code, 200)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            paid = self.execute(username='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        self.assertEqual([e.recipient for e in self.events('paid')], ['member@example.org'])
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(len(self.messages('paid', 'member@example.org')), 1)
        self.assertEqual(self.messages('paid', 'treasurer@example.org'), [])

    def test_outgoing_completion_excludes_actor_as_owner_creator_and_same_email(self):
        with database.SessionLocal() as db:
            db.add_all([UserOrgUnit(user_id=2, org_unit_id=1, responsible=True),
                        UserOrgUnit(user_id=4, org_unit_id=1, responsible=True)])
            db.get(User, 4).email = 'TREASURER@example.org'
            db.commit()
        invoice_id = self.completed_outgoing(creator=2)
        with database.SessionLocal() as db:
            self.assertEqual([n.user_id for n in db.query(OutgoingCompletionNotice).filter_by(invoice_id=invoice_id)], [1])
        self.run_at()
        self.assertEqual(len(self.messages('completed', 'member@example.org')), 1)
        self.assertEqual(self.messages('completed', 'treasurer@example.org'), [])

    def test_budget_creation_and_update_inform_other_owner_only(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=2, org_unit_id=1, responsible=True))
            db.commit()
        created = self.client.post('/api/v1/budgets/', headers=self.headers('treasurer'), json={
            'name': 'Jahresplanung', 'org_unit_id': 1, 'total_amount': '1000.00', 'outgoing_target': '500.00',
            'start_date': '2026-01-01T00:00:00Z', 'end_date': '2026-12-31T23:59:59Z'})
        self.assertEqual(created.status_code, 201, created.text)
        changed = self.client.put(f"/api/v1/budgets/{created.json()['id']}",
            headers=self.headers('treasurer'), json={'total_amount': '1200.00'})
        self.assertEqual(changed.status_code, 200, changed.text)
        for kind in ('budget_created', 'budget_updated'):
            self.assertEqual([e.recipient for e in self.events(kind)], ['member@example.org'])

    def test_dual_role_leadership_info_is_silent_but_required_approval_remains(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        for amount, kind, expected in [('600', 'leadership_info', {'admin@example.org'}),
                                      ('1200', 'approval', {'admin@example.org'})]:
            invoice_id = self.make_invoice(amount)
            with patch('workflows.notification_events.utcnow', return_value=self.now):
                response = self.execute(invoice_id)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual({e.recipient for e in self.events(kind, invoice_id)}, expected)
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(self.messages('approval', 'member@example.org'), [])
        self.assertEqual(self.messages('leadership_info', 'member@example.org'), [])

    def test_treasurer_gets_no_own_task_or_early_reminder_after_customer_reminder(self):
        invoice_id = self.make_invoice(outgoing=True)
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        self.accept_customer_mail(invoice_id)
        result = self.execute(invoice_id, username='treasurer')
        self.assertEqual(result.status_code, 200, result.text)
        # The first copy belongs to the member's earlier send; no new self-copy.
        self.assertEqual(len(self.events('sent_copy', invoice_id)), 1)
        self.accept_customer_mail(invoice_id)
        self.age(invoice_id, 5)
        self.run_at(self.now.replace(hour=16))
        for kind in ('tasks', 'reminder'):
            self.assertEqual(self.messages(kind, 'treasurer@example.org'), [])

    def test_own_budget_overrun_still_informs_other_board_members(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        result = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(), json={'amount': '20000.00'})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual({e.recipient for e in self.events('budget_locked')}, {'admin@example.org', 'member@example.org'})

    def test_legacy_approval_remains_actionable_even_without_explicit_type(self):
        from workflows.escalation import Escalation
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.amount = 1200
            Escalation(db, invoice, 1, 'legacy').notfiyNextVotedDepartment()
            Escalation(db, invoice, 1, 'invoice_over_1000_voted').notfiyNextVotedDepartment()
            self.assertEqual({e.recipient for e in db.query(NotificationEvent).filter_by(kind='approval')},
                             {'admin@example.org'})
            self.assertEqual([e.recipient for e in db.query(NotificationEvent).filter_by(kind='leadership_info')],
                             ['admin@example.org'])


if __name__ == '__main__':
    unittest.main()
