"""Bounded query growth and event-loop responsiveness, using synthetic data only."""
import asyncio
from contextlib import contextmanager
from threading import Event
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from invoice_fixture_ids import invoice_fixture_id
from sqlalchemy import event, inspect

import test_api
import test_mailbox
import database
from models.invoice import Invoice
from models.budget import Budget
from models.user import User
from models.mailbox import InboxDocument
from models.user_org_unit import UserOrgUnit


@contextmanager
def metrics(engine, sessions):
    result = {'selects': 0, 'original_bytes': 0}
    def statement(conn, cursor, sql, parameters, context, executemany):
        if sql.lstrip().upper().startswith('SELECT'):
            result['selects'] += 1
    def loaded(session, row):
        if isinstance(row, Invoice):
            for field in ('file_blob', 'xml_blob'):
                if field not in inspect(row).unloaded:
                    result['original_bytes'] += len(getattr(row, field) or b'')
        if isinstance(row, InboxDocument) and 'content' not in inspect(row).unloaded:
            result['original_bytes'] += len(row.content or b'')
    event.listen(engine, 'before_cursor_execute', statement)
    event.listen(sessions, 'loaded_as_persistent', loaded)
    try:
        yield result
    finally:
        event.remove(engine, 'before_cursor_execute', statement)
        event.remove(sessions, 'loaded_as_persistent', loaded)


class InvoiceListPerformanceTests(TestCase):
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    setUp = test_api.APIRegressionTests.setUp
    headers = test_api.APIRegressionTests.headers

    def test_invoice_lists_do_not_load_originals_or_query_positions_per_invoice(self):
        with database.SessionLocal() as db:
            for index in range(3, 28):
                db.add(Invoice(id=invoice_fixture_id(index), invoice_number=f'PERF-{index}', description='Synthetic',
                    amount=100, budget_id=1, creator_id=2, currency='EUR',
                    file_blob=b'%PDF-' + b'0' * 131072, xml_blob=b'<synthetic/>',
                    document_data={'metadata': {'private': 'detail only'}}))
            db.commit()
        counts = []
        for size in (1, 25):
            with metrics(database.engine, database.SessionLocal) as measured:
                response = self.client.get('/api/v1/invoices/', params={'page_size': size}, headers=self.headers())
                self.assertEqual(response.status_code, 200, response.text)
            counts.append(measured)
            self.assertEqual(len(response.json()['items']), size)
            for row in response.json()['items']:
                self.assertTrue(row['has_pdf'])
                self.assertTrue(row['has_file'])
                self.assertTrue(row['has_xml'])
                self.assertEqual(row['budget_id'], 1)
                self.assertNotIn('document_data', row)
        print('PERFORMANCE invoices 1/25:', counts, flush=True)
        self.assertEqual(counts[1]['original_bytes'], 0)
        self.assertLessEqual(counts[1]['selects'], counts[0]['selects'] + 1)
        # Originals remain available via the authorized detail/download paths.
        self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(27)}/file', headers=self.headers()).content[:5], b'%PDF-')
        self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(27)}/file', headers=self.headers('outsider')).status_code, 403)

    def test_attachment_flags_distinguish_absent_empty_image_and_pdf(self):
        with database.SessionLocal() as db:
            row = db.get(Invoice, invoice_fixture_id(1))
            row.file_blob, row.xml_blob = b'\x89PNG synthetic', b''
            db.commit()
        rows = self.client.get('/api/v1/invoices/', headers=self.headers()).json()['items']
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['has_file'])
        self.assertFalse(rows[0]['has_pdf'])
        self.assertFalse(rows[0]['has_xml'])

    def test_workspace_does_not_read_invoice_originals(self):
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).file_blob = b'%PDF-' + b'0' * 131072
            db.commit()
        with metrics(database.engine, database.SessionLocal) as measured:
            response = self.client.get('/api/v1/workspace', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('recent', response.json())
        self.assertIn('tasks', response.json())
        self.assertEqual(measured['original_bytes'], 0)


class InboxListPerformanceTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    setUp = test_mailbox.MailboxTests.setUp
    local_session = test_mailbox.MailboxTests.local_session
    source = test_mailbox.MailboxTests.source
    imported = test_mailbox.MailboxTests.imported

    def test_conversion_rechecks_revoked_access(self):
        self.check_changed_conversion('access')

    def test_conversion_rechecks_original_bytes(self):
        self.check_changed_conversion('original')

    def test_conversion_rechecks_document_version(self):
        self.check_changed_conversion('version')

    def check_changed_conversion(self, change):
        _, document_id = self.imported(remote='SYNTHETIC-' + change)
        user_id = self.local_session(roles=['secretary'], username=change, subject=change)
        async def altered(data, filename):
            checked = await test_mailbox.synthetic_document_check(data, filename)
            with self.sessions() as db:
                row = db.get(InboxDocument, document_id)
                if change == 'access':
                    db.get(User, user_id).is_active = False
                elif change == 'original':
                    row.content = b'%PDF-changed-without-updating-hash'
                else:
                    row.version += 1
                db.commit()
            return checked
        body = {'version': 1, 'reviewed': True, 'review_reason': 'Synthetic original reviewed.',
            'invoice': {'invoice_number': 'PERF-' + change, 'supplier_name': 'Synthetic',
                'description': 'Synthetic', 'amount': '100.00', 'budget_id': 1,
                'is_outgoing': False, 'currency': 'EUR'}}
        with patch('core.incoming_check_cache.read', return_value=None), patch('api.inbox.check_incoming', side_effect=altered):
            response = self.client.post(test_mailbox.INBOX + f'/documents/{document_id}/invoice',
                                        headers=self.origin, json=body)
        self.assertIn(response.status_code, {401, 403} if change == 'access' else {409}, response.text)
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 1000)

    def test_batch_counts_are_scoped_and_independent_of_page_size(self):
        message_id, original_id = self.imported()
        user_id = self.local_session(roles=[], username='member', subject='member')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=user_id, org_unit_id=1, responsible=True))
            original = db.get(InboxDocument, original_id)
            original.budget_id = 1
            for index in range(30):
                db.add(InboxDocument(id=str(uuid4()), message_id=message_id, filename='synthetic.pdf',
                    media_type=original.media_type, sha256=original.sha256, content=original.content,
                    created_at=original.created_at, modified_at=original.modified_at,
                    status='ignored' if index == 0 else 'assigned', budget_id=1 if index < 25 else 2))
            db.commit()
        counts = []
        for size in (1, 25):
            with metrics(self.engine, self.sessions) as measured:
                response = self.client.get(test_mailbox.INBOX + '/documents', params={'limit': size})
            self.assertEqual(response.status_code, 200, response.text)
            counts.append(measured)
            self.assertEqual(response.json()['total'], 25)
            for row in response.json()['items']:
                # Exclude the dismissed copy and the five in another budget.
                self.assertEqual(row['duplicate_count'], 24)
                self.assertEqual(len(row['duplicate_documents']), 24)
                self.assertTrue(all(hit['status'] in {'new', 'assigned'} for hit in row['duplicate_documents']))
                self.assertEqual(row['budget_name'], 'Budget 1')
                self.assertTrue(row['can_reassign'])
                self.assertIsNone(row['message_id'])
        print('PERFORMANCE inbox 1/25:', counts, flush=True)
        self.assertEqual(counts[1]['original_bytes'], 0)
        self.assertLessEqual(counts[1]['selects'], counts[0]['selects'] + 1)
        with self.sessions() as db:
            db.query(UserOrgUnit).filter_by(user_id=user_id).delete()
            db.commit()
        self.assertEqual(self.client.get(test_mailbox.INBOX + '/documents').status_code, 403)


class IntakeResponsivenessTests(IsolatedAsyncioTestCase):
    async def test_database_wait_does_not_block_other_coroutines(self):
        from api.inbox import convert
        entered, release = Event(), Event()
        resumed_by_loop = []
        def prepare(*args):
            entered.set()
            resumed_by_loop.append(release.wait(2))
            return b'original', 'invoice.pdf', 'hash'
        with patch('api.inbox.prepare_conversion', side_effect=prepare), \
             patch('api.inbox.check_incoming', new=AsyncMock(return_value=Mock())), \
             patch('api.inbox.persist_conversion', return_value={'invoice_id': invoice_fixture_id(1)}):
            task = asyncio.create_task(convert('id', Mock(), Mock(), Mock(), {}))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                release.set()
                self.assertEqual(await task, {'invoice_id': invoice_fixture_id(1)})
                self.assertEqual(resumed_by_loop, [True])
            finally:
                release.set()
                await task
