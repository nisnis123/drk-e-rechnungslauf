"""Rejection recipients and concise event details through the real API and outbox."""
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_notifications
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.notifications import NotificationEvent
from models.user import User
from models.user_org_unit import UserOrgUnit


class NotificationContentTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_notifications.NotificationTests.setUpClass.__func__)
    tearDownClass = classmethod(test_notifications.NotificationTests.tearDownClass.__func__)
    setUp = test_notifications.NotificationTests.setUp
    headers = test_notifications.NotificationTests.headers
    execute = test_notifications.NotificationTests.execute
    age = test_notifications.NotificationTests.age
    run_at = test_notifications.NotificationTests.run_at
    messages = test_notifications.NotificationTests.messages

    def decline(self, username='member', roles=None):
        with database.SessionLocal() as db:
            version = db.get(Invoice, invoice_fixture_id(1)).version
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            result = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline',
                headers={**self.headers(username, roles), 'If-Match': str(version)})
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).status, InvoiceStatus.REJECTED)
            self.assertTrue(db.get(Invoice, invoice_fixture_id(1)).is_archived)

    def events(self, kind='declined'):
        with database.SessionLocal() as db:
            return db.query(NotificationEvent).filter_by(kind=kind).all()

    def test_secretary_assigning_to_own_budget_gets_no_self_rejection_notice(self):
        with database.SessionLocal() as db:
            # Same person is both the direct budget owner and on the board.
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        for budget_id in (None, 1):
            with database.SessionLocal() as db:
                version = db.get(Invoice, invoice_fixture_id(1)).version
            result = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}/assignment',
                headers={**self.headers('member', ['secretary']), 'If-Match': str(version)},
                json={'budget_id': budget_id, 'reason': 'Zuordnung durch das Sekretariat'})
            self.assertEqual(result.status_code, 200, result.text)
        self.decline()
        self.assertEqual(self.events(), [])
        self.run_at(self.now.replace(hour=16))
        self.assertEqual(self.messages('declined'), [])
        self.assertEqual(self.messages('status'), [])

    def test_actor_is_excluded_even_if_they_completed_an_earlier_step(self):
        result = self.execute(roles=['treasurer'])
        self.assertEqual(result.status_code, 200, result.text)
        self.decline(roles=['treasurer'])
        self.assertEqual(self.events(), [])

    def test_other_previous_handler_receives_rejection_with_one_table_link(self):
        result = self.execute()
        self.assertEqual(result.status_code, 200, result.text)
        self.decline('treasurer')
        self.assertEqual([event.recipient for event in self.events()], ['member@example.org'])
        self.assertIn('Test treasurer', self.events()[0].detail)
        self.run_at(self.now.replace(hour=15, minute=59))
        self.assertEqual(self.messages('declined'), [])
        self.run_at(self.now.replace(hour=16))
        mails = self.messages('declined')
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails[0].recipients, ['member@example.org'])
        parsed = BytesParser(policy=policy.default).parsebytes(mails[0].message)
        for subtype in ('plain', 'html'):
            body = parsed.get_body((subtype,)).get_content()
            self.assertIn('Test treasurer', body)
            self.assertIn('abgelehnt', body)
            self.assertIn('TEST-1', body)
            self.assertEqual(body.count(f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}'), 1)
        self.assertIn('<thead>', parsed.get_body(('html',)).get_content())

    def test_earlier_account_with_same_email_does_not_notify_actor(self):
        with database.SessionLocal() as db:
            db.get(User, 1).email = 'Treasurer@EXAMPLE.ORG'
            db.commit()
        result = self.execute()
        self.assertEqual(result.status_code, 200, result.text)
        self.decline('treasurer')
        self.assertEqual(self.events(), [])

    def test_budget_notice_preserves_amounts_and_escaped_budget_with_table_link(self):
        with database.SessionLocal() as db:
            budget = db.get(Budget, 1)
            budget.name, budget.remaining_amount = 'Einsätze <2026>', 0
            db.commit()
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            result = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers('treasurer'),
                                     json={'amount': '1100.50'})
        self.assertEqual(result.status_code, 200, result.text)
        events = self.events('budget_locked')
        self.assertEqual({event.recipient for event in events}, {'admin@example.org', 'member@example.org'})
        self.assertIn('1.000,50 €', events[0].detail)
        self.assertIn('10.000,00 €', events[0].detail)
        self.run_at(self.now.replace(hour=16))
        mails = [mail for mail in self.messages('budget_locked') if mail.recipients == ['admin@example.org']]
        self.assertEqual(len(mails), 1)
        parsed = BytesParser(policy=policy.default).parsebytes(mails[0].message)
        html = parsed.get_body(('html',)).get_content()
        self.assertIn('Einsätze &lt;2026&gt;', html)
        self.assertNotIn('<2026>', html)
        self.assertIn('/budget/buchungen?budget=1', html)
        self.assertIn('<thead>', html)


if __name__ == '__main__':
    unittest.main()
