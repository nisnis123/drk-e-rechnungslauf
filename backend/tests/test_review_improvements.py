"""Regression contracts for self notifications, sole treasury and audit access."""
from copy import deepcopy
from datetime import timedelta
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser
from unittest import TestCase
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_api
import test_workflow_policy_v2
import test_notifications
import test_mailbox
from core.browser_sessions import utcnow
from core.audit import record_invoice_change
from core.incoming_check_cache import pack, unpack
from core.mailbox_mime import parse_incoming
from models.audit import AuditEvent
from models.invoice import Invoice, InvoiceStatus
from models.identity import UserIdentity
from models.mailbox import InboxDocument
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.user import User
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from workflows.treasury_review import reconcile, treasury_members
from processes.store import invoice_version


class TreasuryReviewTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers
    make_invoice = test_workflow_policy_v2.WorkflowPolicyV2Tests.make_invoice
    execute = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute
    actions = test_workflow_policy_v2.WorkflowPolicyV2Tests.actions

    def setUp(self):
        test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp(self)
        with database.SessionLocal() as db:
            db.add_all([UserOrgUnit(user_id=2, org_unit_id=1, responsible=True),
                        UserOrgUnit(user_id=2, org_unit_id=3, responsible=True)])
            db.commit()

    def test_sole_treasurer_needs_other_leader_then_may_pay(self):
        self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            self.assertTrue(invoice.treasury_review_required)
            invoice_version(db, invoice)
            self.assertEqual([s.step_id for s in db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).order_by(Workflows.step_position)],
                             ['BUDGET_APPROVAL', 'LEAD_APPROVAL', 'MARK_AS_PAID'])
            version = invoice.version
        # Both the normal action and shortcut must fail closed.
        self.assertEqual(self.execute(username='treasurer').status_code, 403)
        self.assertEqual(self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/paid',
            headers={**self.headers('treasurer'), 'If-Match': str(version)}).status_code, 409)
        lead = self.execute(username='admin', roles=[])
        self.assertEqual(lead.status_code, 200, lead.text)
        paid = self.execute(username='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).status, InvoiceStatus.PAID)
            self.assertEqual([s.completed_by for s in db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).order_by(Workflows.step_position)], [2, 3, 2])

    def test_board_can_cover_sole_treasurer_review_when_immediate_leader_is_the_approver(self):
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=5, name='Vorstand', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 3).parent_id = 5
            db.query(UserOrgUnit).filter_by(user_id=3, org_unit_id=3).delete()
            db.add(UserOrgUnit(user_id=4, org_unit_id=5, responsible=True))
            db.commit()
        approved = self.execute(username='treasurer')
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(self.execute(username='treasurer').status_code, 403)
        tasks = self.client.get('/api/v1/workspace', headers=self.headers('outsider')).json()['tasks']
        self.assertNotIn(invoice_fixture_id(1), [item['id'] for item in tasks['items']])
        self.assertTrue(self.actions(username='outsider')['action'])
        lead = self.execute(username='outsider')
        self.assertEqual(lead.status_code, 200, lead.text)
        self.assertEqual(self.execute(username='treasurer').status_code, 200)

    def test_two_treasurers_keep_existing_separation(self):
        with patch('workflows.treasury_review.treasury_members', return_value={('user', 2), ('user', 4)}):
            self.assertEqual(self.execute(username='treasurer').status_code, 200)
        self.assertEqual(self.execute(username='treasurer').status_code, 403)
        paid = self.execute(username='outsider', roles=['treasurer'])
        self.assertEqual(paid.status_code, 200, paid.text)

    def test_creator_as_only_other_leader_can_approve_then_treasurer_can_pay(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.query(UserOrgUnit).filter_by(user_id=3).delete()
            db.commit()
        for amount, shortcut in [('100', False), ('1200', True)]:
            with self.subTest(amount=amount, shortcut=shortcut):
                id = self.make_invoice(amount)
                budget = self.execute(id, username='treasurer')
                self.assertEqual(budget.status_code, 200, budget.text)
                self.assertTrue(self.actions(id, username='member')['action'])
                self.assertFalse(self.actions(id, username='treasurer')['action'])
                self.assertEqual(self.execute(id, username='treasurer').status_code, 403)
                self.assertEqual(self.execute(id, username='outsider', roles=['admin']).status_code, 403)
                lead = self.execute(id, username='member')
                self.assertEqual(lead.status_code, 200, lead.text)
                if shortcut:
                    with database.SessionLocal() as db:
                        version = db.get(Invoice, id).version
                    paid = self.client.post(f'/api/v1/workflows/invoice/{id}/paid',
                        headers={**self.headers('treasurer'), 'If-Match': str(version)})
                else:
                    paid = self.execute(id, username='treasurer')
                self.assertEqual(paid.status_code, 200, paid.text)
                with database.SessionLocal() as db:
                    self.assertEqual(db.get(Invoice, id).status, InvoiceStatus.PAID)
                    self.assertEqual([s.completed_by for s in db.query(Workflows).filter_by(invoice_id=id, completed=True).order_by(Workflows.step_position)], [2,1,2])

    def test_creator_who_is_treasurer_still_cannot_approve_own_budget_review(self):
        id = self.make_invoice(treasury=True)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 200)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 403)
        self.assertEqual(self.execute(id, username='admin', roles=[]).status_code, 200)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 200)

    def test_creator_without_leadership_stays_blocked(self):
        self.assertEqual(self.execute(username='treasurer').status_code, 200)
        self.assertFalse(self.actions(username='member')['action'])
        self.assertEqual(self.execute(username='member').status_code, 403)

    def test_incoming_creator_can_lead_after_another_person_approved_the_budget(self):
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=3, responsible=True))
            db.commit()
        id = self.make_invoice('1200')
        with patch('workflows.treasury_review.treasury_members', return_value={('user',2),('user',4)}):
            self.assertEqual(self.execute(id, username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice, id).treasury_review_required)
        self.assertFalse(self.actions(id, username='treasurer')['action'])
        self.assertEqual(self.execute(id, username='treasurer').status_code, 403)
        self.assertTrue(self.actions(id, username='member')['action'])
        self.assertEqual(self.execute(id, username='member').status_code, 200)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 403)
        self.assertEqual(self.execute(id, username='outsider', roles=['treasurer']).status_code, 200)

    def test_treasury_lead_requires_prior_documented_budget_approval(self):
        from workflows.approval_policy import independent_review_permission
        self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice,invoice_fixture_id(1))
            budget = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1),step_id='BUDGET_APPROVAL').one()
            lead = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1),step_id='LEAD_APPROVAL').one()
            for attribute,value in [('completed',False),('completed_by',None),('completed_at',None),('step_position',lead.step_position+1)]:
                original = getattr(budget,attribute)
                setattr(budget,attribute,value)
                self.assertFalse(independent_review_permission(db,invoice,lead,1)[0])
                setattr(budget,attribute,original)

    def test_migration_preserves_evidence_and_signature_and_is_idempotent(self):
        with database.SessionLocal() as db:
            # An already-running case created by its independent leader.
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 3
            db.commit()
        with patch('workflows.treasury_review.treasury_members', return_value={('user', 2), ('user', 4)}):
            self.assertEqual(self.execute(username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            version, _ = invoice_version(db, invoice)
            signature = version.signature
            budget = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one()
            evidence = (budget.completed_by, budget.completed_at)
            self.assertEqual(reconcile(db), 1)
            db.commit()
            self.assertEqual(reconcile(db), 0)
            self.assertEqual(invoice_version(db, invoice)[0].signature, signature)
            self.assertEqual((budget.completed_by, budget.completed_at), evidence)
            self.assertEqual(db.query(AuditEvent).filter_by(action='process.treasury_review_required').count(), 1)
        self.assertEqual(self.execute(username='treasurer').status_code, 403)
        self.assertEqual(self.execute(username='admin', roles=[]).status_code, 200)
        self.assertEqual(self.execute(username='treasurer').status_code, 200)

    def test_missing_other_leader_rolls_back_budget_approval(self):
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3).delete()
            db.commit()
        self.assertEqual(self.execute(username='treasurer').status_code, 422)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice, invoice_fixture_id(1)).treasury_review_required)
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one().completed)

    def test_high_amount_uses_existing_lead_without_duplicate(self):
        id = self.make_invoice('1200')
        self.assertEqual(self.execute(id, username='treasurer').status_code, 200)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=id, step_id='LEAD_APPROVAL').count(), 1)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 403)
        self.assertEqual(self.execute(id, username='admin', roles=[]).status_code, 200)
        self.assertEqual(self.execute(id, username='treasurer').status_code, 200)

    def test_unavailable_directory_never_silently_relaxes_policy(self):
        from fastapi import HTTPException
        with patch('core.role_recipients.keycloak_treasurers', side_effect=HTTPException(503, 'Unavailable')):
            self.assertEqual(self.execute(username='treasurer').status_code, 503)
        with database.SessionLocal() as db:
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one().completed)

    def test_role_without_mail_and_remote_unbound_holder_still_count(self):
        with database.SessionLocal() as db, patch('core.role_recipients.keycloak_treasurers', return_value=[
                {'id': 'treasurer', 'enabled': True}, {'id': 'never-logged-in', 'enabled': True}]):
            self.assertEqual(treasury_members(db), {('user', 2), ('subject', 'never-logged-in')})


class AuditWorkspaceTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    setUp = test_api.APIRegressionTests.setUp
    headers = test_api.APIRegressionTests.headers

    def seed(self):
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            record_invoice_change(db, invoice, 1, 'invoice.created', increment=False)
            invoice.description = '=HYPERLINK("https://example.org")'
            record_invoice_change(db, invoice, 2, 'invoice.update_invoice')
            db.commit()

    def test_named_history_and_snapshot_survive_profile_rename(self):
        self.seed()
        with database.SessionLocal() as db:
            db.get(User, 2).last_name = 'New Name'
            db.commit()
        result = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/history', headers=self.headers())
        self.assertEqual(result.status_code, 200, result.text)
        item = result.json()['items'][0]
        self.assertEqual(item['actor_name'], 'Test treasurer')
        self.assertEqual(item['actor_name_source'], 'snapshot')
        self.assertIn('description', [c['field'] for c in item['changes']])

    def test_admin_and_auditor_only_with_filters_and_exports(self):
        self.seed()
        for username, roles in [('member', []), ('treasurer', ['treasurer']), ('outsider', [])]:
            self.assertEqual(self.client.get('/api/v1/audit', headers=self.headers(username, roles)).status_code, 403)
        for username, roles in [('admin', ['admin']), ('outsider', ['auditor'])]:
            response = self.client.get('/api/v1/audit', headers=self.headers(username, roles),
                params={'category': 'invoice', 'actor': 'treasurer', 'action': 'update', 'invoice_id': invoice_fixture_id(1)})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['total'], 1)
            self.assertEqual(response.json()['items'][0]['actor_name'], 'Test treasurer')
        response = self.client.get('/api/v1/audit', headers=self.headers('outsider', ['auditor']), params={'export': 'json', 'category': 'invoice'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()['items']), 2)
        self.assertNotIn('document_data', response.text)
        self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers('outsider', ['auditor'])).status_code, 403)
        with database.SessionLocal() as db:
            from models.provisioning import SecurityEvent
            self.assertEqual(db.query(SecurityEvent).filter_by(action='audit.exported').count(), 1)

    def test_csv_injection_and_pagination(self):
        from api.audit import csv_value
        for value in ['=cmd()', '+cmd', '-cmd', '@cmd', '\tcmd', '\r=cmd', '  =cmd']:
            self.assertTrue(csv_value(value).startswith("'"))
        self.seed()
        headers = self.headers('admin', ['admin'])
        first = self.client.get('/api/v1/audit', headers=headers, params={'category': 'invoice', 'limit': 1}).json()
        second = self.client.get('/api/v1/audit', headers=headers, params={'category': 'invoice', 'limit': 1, 'skip': 1}).json()
        self.assertNotEqual(first['items'][0]['id'], second['items'][0]['id'])
        self.assertEqual(first['total'], 2)
        csv = self.client.get('/api/v1/audit', headers=headers, params={'export': 'csv', 'category': 'invoice'})
        self.assertEqual(csv.status_code, 200, csv.text)
        self.assertTrue(csv.content.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(csv.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get('/api/v1/audit', headers=headers,
            params={'since': '2026-10-28T00:00:00Z', 'until': '2026-10-27T00:00:00Z'}).status_code, 422)

    def test_responsibility_distinguishes_direct_and_inherited(self):
        with database.SessionLocal() as db:
            from models.organizational_unit import OrganizationalUnit
            db.get(OrganizationalUnit, 1).parent_id = 2
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.query(UserOrgUnit).filter_by(user_id=4, org_unit_id=2).one().responsible = True
            db.commit()
        for user, expected in [('member', 'direct'), ('outsider', 'leadership')]:
            result = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(user))
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['responsibility']['view'], expected)
            self.assertEqual(result.json()['responsibility']['unit_name'], 'A')


class InboxSpeedTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    local_session = test_mailbox.MailboxTests.local_session
    setUp = test_mailbox.MailboxTests.setUp
    imported = test_mailbox.MailboxTests.imported
    source = test_mailbox.MailboxTests.source

    def test_imported_preview_reuses_check_and_still_checks_revision_and_access(self):
        _, id = self.imported()
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        with patch('api.inbox.check_incoming', side_effect=AssertionError('Unexpected duplicate validation')):
            result = self.client.post(test_mailbox.INBOX + f'/documents/{id}/preview', headers=self.origin, json={'version': 1})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(self.client.post(test_mailbox.INBOX + f'/documents/{id}/preview', headers=self.origin, json={'version': 99}).status_code, 409)
            self.local_session(roles=[], username='outsider', subject='outsider')
            self.assertEqual(self.client.post(test_mailbox.INBOX + f'/documents/{id}/preview', headers=self.origin, json={'version': 1}).status_code, 403)

    def test_cached_preview_rechecks_access_after_cache_read(self):
        from core.incoming_check_cache import read as read_cache
        from models.identity import BrowserSession
        _, id = self.imported()
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        def revoke(*args):
            checked = read_cache(*args)
            self.assertIsNotNone(checked)
            with self.sessions() as db:
                for row in db.query(BrowserSession):
                    row.expires_at = utcnow() - timedelta(seconds=1)
                db.commit()
            return checked
        with patch('core.incoming_check_cache.read', side_effect=revoke), patch(
                'api.inbox.check_incoming', side_effect=AssertionError('Unexpected duplicate check')):
            response = self.client.post(test_mailbox.INBOX + f'/documents/{id}/preview', headers=self.origin, json={'version': 1})
        self.assertEqual(response.status_code, 401, response.text)

    def test_existing_inline_images_are_migrated_once_without_deleting_original(self):
        from core.inbox_inline_migration import reconcile_inline_images
        from core.mailbox_import import acquire, store
        mail = EmailMessage()
        mail['From'], mail['Subject'] = 'supplier@example.org', 'Legacy logos'
        mail.set_content('<img src="cid:logo">', subtype='html')
        mail.add_related(b'\x89PNG\r\n\x1a\nold', maintype='image', subtype='png', cid='<logo>', filename='logo.png', disposition='inline')
        mail.add_attachment(b'%PDF-test', maintype='application', subtype='pdf', filename='invoice.pdf')
        config, lease, _ = acquire()
        store(config, lease, 'legacy-logos', mail.as_bytes())
        with self.sessions() as db:
            logo = db.query(InboxDocument).filter_by(filename='logo.png').one()
            logo.status, logo.extracted = 'quarantined', {}
            original = logo.content
            db.commit()
            self.assertEqual(reconcile_inline_images(db), 1)
            db.commit()
            self.assertEqual(logo.status, 'ignored')
            self.assertEqual(logo.content, original)
            self.assertEqual(reconcile_inline_images(db), 0)

    def test_cache_tampering_changed_bytes_and_expiry_force_new_check(self):
        _, id = self.imported()
        with self.sessions() as db:
            row = db.get(InboxDocument, id)
            current = unpack(row.check_cache, row.content, row.filename)
            self.assertIsNotNone(current)
            with patch('core.incoming_check_cache.VERSION', 6):
                previous = pack(current)
            self.assertIsNone(unpack(previous, row.content, row.filename))
            self.assertIsNone(unpack(row.check_cache, row.content + b'changed', row.filename))
            tampered = deepcopy(row.check_cache)
            tampered['payload']['metadata']['gesamtbetrag_brutto'] = '0.01'
            self.assertIsNone(unpack(tampered, row.content, row.filename))
            with patch('core.incoming_check_cache.utcnow', return_value=utcnow() + timedelta(days=8)):
                self.assertIsNone(unpack(row.check_cache, row.content, row.filename))

    def test_mime_logos_are_not_invoice_tasks_and_message_paging_is_whole(self):
        from core.mailbox_import import acquire, store
        mail = EmailMessage()
        mail['From'], mail['Subject'] = 'supplier@example.org', 'Invoice and logos'
        mail.set_content('<p>Invoice</p><img src="cid:logo">', subtype='html')
        mail.add_related(b'\x89PNG\r\n\x1a\nsynthetic', maintype='image', subtype='png', cid='<logo>', filename='logo.png', disposition='inline')
        mail.add_attachment(b'%PDF-synthetic', maintype='application', subtype='pdf', filename='invoice.pdf')
        config, lease, _ = acquire()
        store(config, lease, 'logos', mail.as_bytes())
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        response = self.client.get(test_mailbox.INBOX + '/documents', params={'group_by_mail': True, 'limit': 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['total'], 1)
        self.assertEqual([r['filename'] for r in response.json()['groups'][0]['items']], ['invoice.pdf'])
        with self.sessions() as db:
            logo = db.query(InboxDocument).filter_by(filename='logo.png').one()
            self.assertEqual(logo.status, 'ignored')
            self.assertTrue(logo.content.startswith(b'\x89PNG'))


class NotificationChangesTests(TestCase):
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

    def test_own_creation_has_no_task_but_other_owner_does(self):
        id = self.make_invoice()
        self.run_at()
        for mail in self.messages('task', 'member@example.org'):
            html = BytesParser(policy=policy.default).parsebytes(mail.message).get_body(('html',)).get_content()
            self.assertNotIn(f'id={id}\"', html)
        with database.SessionLocal() as db:
            db.get(Invoice, id).creator_id = 3
            db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(id)).delete()
            db.commit()
        self.run_at(self.now + timedelta(minutes=1))
        self.assertTrue(self.messages('task', 'member@example.org'))

    def test_sent_invoice_only_copy_and_no_reminder_before_due(self):
        id = self.make_invoice(outgoing=True)
        with patch('workflows.notification_events.utcnow', return_value=self.now):
            self.assertEqual(self.execute(id).status_code, 200)
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter_by(invoice_id=id):
                mail.state, mail.sent_at = 'sent', self.now
            invoice = db.get(Invoice, id)
            invoice.due_date = self.now + timedelta(days=10)
            db.commit()
        self.age(id, 8)
        self.run_at(self.now.replace(hour=15))
        self.assertEqual(self.messages('tasks', 'treasurer@example.org'), [])
        self.assertEqual(self.messages('reminder', 'treasurer@example.org'), [])
        self.assertEqual(len(self.messages('sent_copy', 'treasurer@example.org')), 1)
        self.run_at((self.now + timedelta(days=11)).replace(hour=16))
        self.assertEqual(len(self.messages('reminder', 'treasurer@example.org')), 1)

    def test_queued_reminder_with_changed_payment_deadline_is_cancelled_before_delivery(self):
        from app.mail_worker import deliver_one
        id = self.make_invoice(outgoing=True)
        self.assertEqual(self.execute(id).status_code, 200)
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter_by(invoice_id=id):
                mail.state, mail.sent_at = 'sent', self.now
            db.get(Invoice, id).due_date = self.now - timedelta(days=1)
            db.commit()
        at = self.now.replace(hour=15)
        self.run_at(at)
        reminder, = self.messages('reminder', 'treasurer@example.org')
        # A treasury reminder can share an envelope with the daily tasks.
        with database.SessionLocal() as db:
            for mail in db.query(MailOutbox).filter(MailOutbox.id != reminder.id):
                mail.state, mail.sent_at = 'sent', at
            db.get(Invoice, id).due_date = self.now + timedelta(days=20)
            db.commit()
        with patch('app.mail_worker.SessionLocal', database.SessionLocal), patch('app.mail_worker.utcnow', return_value=at):
            self.assertTrue(deliver_one(lambda *args: self.fail('Stale reminder must not be sent')))
        self.assertEqual(self.messages('reminder', 'treasurer@example.org')[0].state, 'cancelled')
