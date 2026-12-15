"""Elected budget send rights, historical signatures and mandatory BCC delivery."""
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
from fastapi import HTTPException

import database
import test_workflow_policy_v2
from models.invoice import Invoice
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.mail_outbox import MailOutbox
from models.notifications import NotificationEvent
from models.workflows import Workflows
from processes import store


class WorkflowPolicyV3Tests(test_workflow_policy_v2.WorkflowPolicyV2Tests):
    PROCESS_POLICY = 3

    def elected_budget(self, *, top_level=False):
        with database.SessionLocal() as db:
            unit = db.get(OrganizationalUnit, 1)
            unit.voted = True
            if top_level:
                unit.parent_id = None
            db.commit()

    def test_elected_budget_owner_and_supervisor_send_own_high_invoices_without_treasury(self):
        self.elected_budget()
        for username, creator in [('member', 1), ('admin', 3)]:
            for amount in ['499.99', '500', '1000', '1000.01', '1000000']:
                with self.subTest(username=username, amount=amount):
                    id = self.make_invoice(amount, outgoing=True)
                    with database.SessionLocal() as db:
                        item = db.get(Invoice, id)
                        item.creator_id = creator
                        self.assertEqual(item.process_branch, 'OUTGOING_ELECTED')
                        self.assertNotIn('LEAD_APPROVAL', [s.step_id for s in db.query(Workflows).filter_by(invoice_id=id)])
                        db.commit()
                    self.assertTrue(self.actions(id, username=username, roles=[])['action'])
                    draft = self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.headers(username, []))
                    self.assertEqual(draft.status_code, 200, draft.text)
                    sent = self.execute(id, username=username, roles=[])
                    self.assertEqual(sent.status_code, 200, sent.text)

    def test_top_level_elected_budget_needs_no_nonexistent_supervisor(self):
        self.elected_budget(top_level=True)
        id = self.make_invoice('1001', outgoing=True)
        sent = self.execute(id)
        self.assertEqual(sent.status_code, 200, sent.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).count(), 1)

    def test_elected_budget_does_not_grant_send_rights_to_creator_or_unrelated_user(self):
        self.elected_budget()
        id = self.make_invoice('1001', outgoing=True)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = False
            db.commit()
        self.assertEqual(self.execute(id).status_code, 403)
        self.assertEqual(self.execute(id, username='outsider').status_code, 403)

    def test_elected_foreign_currency_still_requires_two_people(self):
        self.elected_budget()
        id = self.make_invoice('1001', 'USD', outgoing=True)
        self.assertEqual(self.execute(id).status_code, 200)
        self.assertEqual(self.execute(id).status_code, 403)
        self.assertEqual(self.execute(id, username='admin', roles=[]).status_code, 200)

    def test_initial_send_and_reminders_queue_separate_internal_notifications(self):
        id = self.make_invoice(outgoing=True)
        with patch('core.role_recipients.keycloak_treasurers', return_value=[
            {'id': 'treasurer', 'email': 'treasurer@example.org'},
            {'id': 'second', 'email': 'second@example.org'},
            {'id': 'duplicate', 'email': 'treasurer@example.org'},
        ]):
            for step in ['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT']:
                result = self.execute(id, username='member' if step == 'SENT2CUSTOMER' else 'treasurer')
                self.assertEqual(result.status_code, 200, result.text)
                with database.SessionLocal() as db:
                    mail = db.query(MailOutbox).filter_by(invoice_id=id, purpose=step).one()
                    expected = {'second@example.org'}
                    if step == 'SENT2CUSTOMER':
                        expected.add('treasurer@example.org')
                    self.assertEqual(mail.recipients, ['recipient@example.org'])
                    copies = db.query(NotificationEvent).filter_by(source_mail_id=mail.id, kind='sent_copy').all()
                    self.assertEqual({e.recipient for e in copies}, expected)
                    self.assertEqual(len(copies), len(expected))
                    status = db.query(NotificationEvent).filter_by(invoice_id=id, kind='status').all()
                    self.assertEqual({e.recipient for e in status},
                                     set() if step == 'SENT2CUSTOMER' else {'member@example.org'})
                    message = BytesParser(policy=policy.default).parsebytes(mail.message)
                    self.assertEqual(message['To'], 'recipient@example.org')
                    self.assertIsNone(message['Bcc'])
                    self.assertIsNone(message['Cc'])
                    self.assertNotIn('second@example.org', str(message))
                    mail.state = 'sent'
                    db.commit()

    def test_missing_or_invalid_treasurer_rolls_back_send(self):
        for remote in [[], [{'id': 'broken', 'email': None}], [{'id': 'broken', 'email': 'invalid'}]]:
            id = self.make_invoice(outgoing=True)
            with patch('core.role_recipients.keycloak_treasurers', return_value=remote):
                result = self.execute(id)
            self.assertEqual(result.status_code, 422, result.text)
            self.assertIn('Kassier', result.text)
            with database.SessionLocal() as db:
                self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).count(), 0)
                self.assertFalse(db.query(Workflows).filter_by(invoice_id=id, step_id='SENT2CUSTOMER').one().completed)

    def test_elected_workflow_keeps_snapshot_when_org_flag_changes(self):
        self.elected_budget(top_level=True)
        id = self.make_invoice('1001', outgoing=True)
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = False
            db.commit()
            store.invoice_version(db, db.get(Invoice, id))
        self.assertEqual(self.execute(id).status_code, 200)

    def test_role_directory_failure_rolls_back_workflow_and_outbox(self):
        id = self.make_invoice(outgoing=True)
        with patch('core.role_recipients.keycloak_treasurers', side_effect=HTTPException(503, 'Kassierrollen nicht verfügbar')):
            result = self.execute(id)
        self.assertEqual(result.status_code, 503, result.text)
        with database.SessionLocal() as db:
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=id, step_id='SENT2CUSTOMER').one().completed)
            self.assertEqual(db.query(MailOutbox).count(), 0)

    def test_elected_branch_keeps_additional_signed_reviews(self):
        from copy import deepcopy
        import time
        from models.identity import UserIdentity
        self.elected_budget()
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            document = deepcopy(draft.document)
            branch = next(b for b in document['branches'] if b['key'] == 'OUTGOING_ELECTED')
            branch['steps'].insert(0, dict(id='REVIEW_0123456789abcdef', description='Zusätzliche sachliche Prüfung',
                action='Bestätigen', role_ids=[2], relations=[]))
            store.save_draft(db, draft, document, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            db.commit()
        id = self.make_invoice('1001', outgoing=True)
        self.assertEqual(self.execute(id).status_code, 403)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 200)
        self.assertEqual(self.execute(id).status_code, 200)
