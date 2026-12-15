"""Synthetic Outlook-style reports. All transport and mailbox I/O stays in memory."""
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_api as fixture
import test_outgoing_dispatch as dispatch
from app.mail_worker import deliver_one
from core import mailbox_actions, mailbox_import
from core.invoice_balance import today
from core.mailbox_mime import parse_incoming
from models.invoice import Invoice
from models.mailbox import MailboxConfiguration, MailboxCursor, InboxMessage, InboxDocument, InboxMailboxAction
from models.mail_outbox import MailOutbox
from models.workflows import Workflows
from workflows.notification_dispatch import open_tasks


def report(raw, status='5.0.350', reason='550 unrouteable address', action='failed',
           recipient=None, reply=None, original=None):
    sent = BytesParser(policy=policy.default).parsebytes(raw)
    prefix = f"""From: postmaster@example.org
To: {sent['From']}
Subject: Undeliverable: {sent['Subject']}
Message-ID: <{uuid4()}@example.org>
In-Reply-To: {reply or sent['Message-ID']}
References: <old@example.org> {sent['Message-ID']}
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="boundary"

--boundary
Content-Type: text/plain

Delivery failed
--boundary
Content-Type: message/delivery-status

Reporting-MTA: dns; mail.example.org

Final-Recipient: rfc822; {recipient or sent['To']}
Action: {action}
Status: {status}
Diagnostic-Code: smtp; {reason}

--boundary
Content-Type: message/rfc822

"""
    return prefix.replace('\n', '\r\n').encode() + (original or raw) + b'\r\n--boundary--\r\n'


class FailedDeliveryTests(TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice
    create = dispatch.OutgoingDispatchTests.create
    command = dispatch.OutgoingDispatchTests.command
    prepare = dispatch.OutgoingDispatchTests.prepare
    enable_mailbox = dispatch.OutgoingDispatchTests.enable_mailbox

    def setUp(self):
        fixture.APIRegressionTests.setUp(self)
        self.sessions = fixture.database.SessionLocal
        for mod in ('app.mail_worker', 'core.mailbox_import', 'core.mailbox_actions'):
            self.enterContext(patch(mod + '.SessionLocal', self.sessions))
        self.enable_mailbox()
        with self.sessions() as db:
            mailbox = db.get(MailboxConfiguration, 1)
            mailbox.active = dict(mailbox.active, incoming_enabled=True, revision=1, source_key='test-inbox',
                                  address='invoices@example.org')
            db.add(MailboxCursor(source_key='test-inbox'))
            db.commit()
        self.config, self.lease, _ = mailbox_import.acquire()
        self.id = self.create()
        self.url = f'/api/v1/workflows/invoice/{self.id}'
        self.auth = self.headers('treasurer')
        self.content = {'subject': 'Ihre Rechnung', 'body': 'Die Rechnung im Anhang.'}
        self.preview = self.prepare(self.id, today())
        self.original = self.command(self.id)
        response = self.client.post(self.url + '/execute', headers=self.auth, json=dict(self.original, mail=self.content))
        self.assertEqual(response.status_code, 200, response.text)
        self.sent = []
        self.deliver()
        with self.sessions() as db:
            invoice = db.get(Invoice, self.id)
            self.files = invoice.file_blob, invoice.xml_blob, invoice.invoice_date, invoice.due_date
            self.first = invoice.dispatch_data['deliveries']['SENT2CUSTOMER']

    def deliver(self):
        self.assertTrue(deliver_one(lambda sender, to, raw: self.sent.append(raw)))

    def ingest(self, raw, remote=None):
        return mailbox_import.store(self.config, self.lease, remote or str(uuid4()), raw)

    def actions(self):
        return self.client.get(self.url + '/actionrequired/', headers=self.auth).json()

    def submit(self, command, status=200, **extra):
        response = self.client.post(self.url + '/redeliver', headers=self.auth, json=command | extra)
        self.assertEqual(response.status_code, status, response.text)

    def test_import_assignment_attachment_and_required_receipt_comment(self):
        raw = report(self.sent[0])
        key = self.ingest(raw, '1:11')
        self.assertEqual(self.ingest(raw, '1:11'), key)
        self.ingest(raw)
        actions = self.actions()
        self.assertTrue(actions['action'])
        self.assertFalse(actions['paid'] or actions['return_to_draft'])
        self.assertEqual(actions['current_step_action'], 'Rechnung erneut versenden')
        issue, = actions['delivery_failures']
        self.assertIn('nicht erreichbar', issue['reason'])
        workspace = self.client.get('/api/v1/workspace', headers=self.auth).json()
        self.assertIn(self.id, [row['id'] for row in workspace['tasks']['items']
                                if row['next_action'] == 'Rechnung erneut versenden'])
        path = f"/api/v1/inbox/invoices/{self.id}/originals/{issue['document_id']}/file"
        self.assertEqual(self.client.get(path, headers=self.auth).content, raw)
        self.assertEqual(self.client.get(path, headers=self.headers('outsider')).status_code, 403)
        with self.sessions() as db:
            self.assertEqual(db.query(InboxDocument).filter_by(invoice_id=self.id).count(), 1)
            task, = [t for t in open_tasks(db) if t.invoice.id == self.id]
            self.assertIn('erneut versenden', task.detail(task.assigned_at))
            self.assertEqual(task.step.step_id, 'SENT2CUSTOMER')
            self.assertFalse(db.get(InboxMailboxAction, key))
        command = dict(self.command(self.id), failure_id=key, received=True)
        for text in [None, '', '  \n ']:
            self.submit(command, 422, comment=text)
        self.submit(command, 422, comment='Ja', mail=self.content)
        self.submit(command, 409, comment='Ja', failure_id=str(uuid4()))
        self.submit(command, comment='  Empfang telefonisch bestätigt.  ')
        self.submit(command, 409, comment='Wiederholung')
        self.assertEqual(self.actions()['delivery_failures'][0]['comment'], 'Empfang telefonisch bestätigt.')
        with patch('core.mailbox_actions.imap_mark_read_and_move') as move:
            self.assertTrue(mailbox_actions.process_one())
            move.assert_called_once_with(self.config, '1:11', 'Unzustellbar')
            self.assertFalse(mailbox_actions.process_one())
        with self.sessions() as db:
            self.assertEqual(db.get(InboxMailboxAction, key).state, 'done')
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=self.id).count(), 1)

    def test_resend_uses_frozen_files_and_waits_for_server_then_handles_new_bounce(self):
        raw = report(self.sent[0], '5.4.1', '550 Recipient address rejected: Access denied')
        key = self.ingest(raw)
        self.assertIn('abgelehnt', self.actions()['delivery_failures'][0]['reason'])
        original = BytesParser(policy=policy.default).parsebytes(self.sent[0])
        self.assertEqual([p.get_payload(decode=True) for p in original.iter_attachments()], [self.files[1]])
        command = dict(self.command(self.id), failure_id=key, mail={**self.content, 'include_additional_file': True},
                       expected_recipient_email=self.preview['recipient'], recipient_email='new@example.org')
        denied = self.client.post(self.url + '/redeliver', headers=self.headers('outsider'), json=command)
        self.assertEqual(denied.status_code, 403)
        self.submit(command, 409, expected_recipient_email='stale@example.org')
        for path in ('/prepare-delivery', '/execute'):
            self.assertEqual(self.client.post(self.url + path, headers=self.auth, json=self.command(self.id)).status_code, 409)
        with patch('core.outgoing_dispatch.dispatch_day', return_value=today() + timedelta(days=5)):
            self.submit(command)
            self.assertFalse(self.actions()['action'])
            self.assertFalse(mailbox_actions.process_one())
            self.deliver()
        msg = BytesParser(policy=policy.default).parsebytes(self.sent[1])
        self.assertEqual(msg['To'], 'new@example.org')
        self.assertEqual(tuple(p.get_payload(decode=True) for p in msg.iter_attachments()), (self.files[1], self.files[0]))
        self.ingest(raw)
        self.assertEqual([i['resolution'] for i in self.actions()['delivery_failures']], ['email'])
        second = self.ingest(report(self.sent[1], '5.2.2', 'Quota exceeded'))
        self.assertIn('voll', self.actions()['delivery_failures'][1]['reason'])
        with self.sessions() as db:
            invoice = db.get(Invoice, self.id)
            self.assertEqual((invoice.file_blob, invoice.xml_blob, invoice.invoice_date, invoice.due_date), self.files)
            self.assertEqual(invoice.dispatch_data['deliveries']['SENT2CUSTOMER'], self.first)
            self.assertEqual(db.get(InboxMailboxAction, key).target, 'Unzustellbar')
            self.assertIsNone(db.get(InboxMailboxAction, second))
            db.get(MailboxConfiguration, 1).active = None
            db.commit()
        retry = dict(self.command(self.id), failure_id=second)
        self.submit(retry, 409, mail=self.content)
        self.submit(retry, manual_delivery={'confirmed': True, 'method': 'post', 'note': 'Per Post'})
        with self.sessions() as db:
            self.assertEqual(db.get(InboxMailboxAction, second).state, 'queued')
            self.assertEqual(db.get(InboxMessage, second).status, 'processed')
            self.assertTrue(db.query(Workflows).filter_by(invoice_id=self.id, step_id='SENT2CUSTOMER').one().completed)

    def test_unmatched_delayed_and_closed_leave_process_and_remote_message_untouched(self):
        original = self.sent[0]
        forwarded = BytesParser(policy=policy.SMTP).parsebytes(original)
        del forwarded['X-DRK-Outbox-ID']
        forwarded.replace_header('Message-ID', '<other@example.org>')
        samples = [report(original, recipient='other@example.org'), report(original, action='delayed', status='4.2.2'),
            report(original, reply='<other@example.org>'), report(forwarded.as_bytes()),
            report(original).replace(b'invoices@example.org', b'other@example.org')]
        for raw in samples:
            self.assertEqual(parse_incoming(raw)['documents'], [])
            self.ingest(raw)
        self.assertFalse(self.actions()['delivery_failures'])
        with self.sessions() as db:
            db.get(Invoice, self.id).is_archived = True
            db.commit()
        self.ingest(report(original))
        with self.sessions() as db:
            self.assertEqual(db.query(InboxDocument).count(), 0)
            self.assertEqual(db.query(InboxMailboxAction).count(), 0)
            self.assertFalse(db.get(Invoice, self.id).dispatch_data.get('failures'))

    def test_graph_marker_and_short_smtp_reports_reject_conflicts(self):
        original = BytesParser(policy=policy.SMTP).parsebytes(self.sent[0])
        marker = str(original['X-DRK-Outbox-ID'])
        raw = report(self.sent[0])
        short = raw.split(b'--boundary\r\nContent-Type: message/rfc822')[0] + b'--boundary--\r\n'
        self.assertEqual(parse_incoming(short)['delivery_report']['outbox_id'], marker)
        self.assertFalse(parse_incoming(short.replace(b'@example.org>', b'@elsewhere.org>'))['delivery_report'])
        conflict = self.sent[0].replace(b'X-DRK-Outbox-ID: ' + marker.encode(),
                                        b'X-DRK-Outbox-ID: ' + str(uuid4()).encode())
        self.assertFalse(parse_incoming(report(conflict))['delivery_report'])
        original.replace_header('Message-ID', '<replaced-by-provider@example.org>')
        graph = report(original.as_bytes())
        headers = graph.replace(b'message/rfc822', b'text/rfc822-headers')
        for message in (graph, headers):
            self.assertEqual(parse_incoming(message)['delivery_report']['outbox_id'], marker)
        self.ingest(graph)
        self.assertEqual(len(self.actions()['delivery_failures']), 1)

    def test_late_report_withdraws_unsent_reminder_and_preserves_original_evidence(self):
        with self.sessions() as db:
            invoice = db.get(Invoice, self.id)
            invoice.dispatch_data = None  # pre-existing outbox entry
            reminder = db.query(Workflows).filter_by(invoice_id=self.id, step_id='REMINDER_1_SENT').one()
            reminder.completed = True
            db.add(MailOutbox(invoice_id=self.id, sender='invoices@example.org', recipients=['test@example.org'],
                              purpose=reminder.step_id, state='queued', message=b'test'))
            db.commit()
        self.ingest(report(self.sent[0]))
        with self.sessions() as db:
            invoice = db.get(Invoice, self.id)
            self.assertEqual(invoice.dispatch_data['deliveries']['SENT2CUSTOMER']['note'], self.first['note'])
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=self.id, purpose='REMINDER_1_SENT').one().state,
                             'cancelled')
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=self.id, step_id='REMINDER_1_SENT').one().completed)
        self.assertEqual(self.actions()['current_step_action'], 'Rechnung erneut versenden')

    def test_unchanged_address_and_ambiguous_transport_leave_report_open(self):
        key = self.ingest(report(self.sent[0], status='5.2.2'))
        self.submit(dict(self.command(self.id), failure_id=key, mail=self.content))
        with self.sessions() as db:
            retry = db.query(MailOutbox).filter_by(invoice_id=self.id, purpose='CUSTOMER_RESEND').one()
            self.assertEqual(retry.recipients, [self.preview['recipient']])
        with patch('workflows.mail.deliver_smtp', side_effect=AssertionError('No real SMTP')):
            self.assertTrue(deliver_one(lambda *args: (_ for _ in ()).throw(TimeoutError())))
        with self.sessions() as db:
            self.assertEqual(db.get(MailOutbox, retry.id).state, 'uncertain')
            self.assertEqual(db.get(InboxMessage, key).status, 'delivery_failure')
            self.assertFalse(db.get(InboxMailboxAction, key))
        self.assertFalse(self.actions()['action'])
