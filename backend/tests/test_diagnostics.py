"""Operational trace across the API, committed domain changes and isolated delivery."""
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

import database
import test_api
from app.mail_worker import deliver_one
from core.config import settings
from core.mail_diagnostics import purge_expired
from core.operations import operation
from models.budget import Budget
from models.mail_outbox import MailDiagnostic, MailOutbox
from models.notifications import NotificationEvent
from models.user import User
from models.user_org_unit import UserOrgUnit
from workflows.escalation import BudgetEscalation
from workflows.mail import Mail

OUTBOX = '/api/v1/mail-outbox'
REASON = {'reason': 'Supportfall TEST-42'}
ADDRESS = 'synthetic-recipient@example.org'
NAME = 'SyntheticExampleName'


def queue(db):
    mail = Mail(NAME, text_body='SyntheticMessageBody', db=db)
    mail.add_address('to', ADDRESS)
    mail.send()
    return mail.outbox_id


class DiagnosticsTests(TestCase):
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        self.enterContext(patch.object(settings, 'MAIL_ENABLED', True))
        self.enterContext(patch('app.mail_worker.SessionLocal', database.SessionLocal))
        self.operator = self.headers('treasurer')

    def test_api_error_carries_the_same_reference_as_the_failure_event(self):
        with patch('api.dashboard.get_dashboard_accessible_org_ids', side_effect=RuntimeError(NAME)), \
                self.assertLogs('operations') as logs:
            response = self.client.get('/api/v1/dashboard/budgets-incoming-by-month', headers=self.operator)
        self.assertEqual(response.status_code, 500)
        reference = response.headers['x-request-id']
        self.assertEqual(str(UUID(reference)), response.json()['request_id'])
        events = [json.loads(row.getMessage()) for row in logs.records]
        failure, = [e for e in events if e['event'] == 'http.failure']
        self.assertEqual(failure['request_id'], reference)
        self.assertEqual(failure['exception'], 'RuntimeError')
        self.assertTrue(failure['location'])
        self.assertNotIn(NAME, response.text + str(logs.output))

    def test_rollback_and_savepoint_are_not_reported_as_success(self):
        with database.SessionLocal() as db, self.assertNoLogs('operations'):
            queue(db)
            with db.begin_nested():
                queue(db)
            db.rollback()
        with database.SessionLocal() as db, self.assertLogs('operations') as logs:
            kept = queue(db)
            savepoint = db.begin_nested()
            queue(db)
            savepoint.rollback()
            db.commit()
            self.assertEqual(db.query(MailOutbox).count(), 1)
        self.assertEqual([json.loads(r.getMessage())['mail_id'] for r in logs.records], [kept])

    def test_escalation_reports_effective_counts_and_reasons(self):
        stream = io.StringIO()
        with database.SessionLocal() as db, operation('api') as origin, self.assertLogs('operations') as logs, \
                redirect_stdout(stream), redirect_stderr(stream):
            budget = db.get(Budget, 1)
            budget.name = db.get(User, 2).first_name = NAME
            BudgetEscalation(db, budget, 2).notifyResponsible()
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = True
            db.get(User, 1).email = ADDRESS
            db.flush()
            BudgetEscalation(db, budget, 1).notifyResponsible()
            BudgetEscalation(db, budget, 2).notifyResponsible()
            db.commit()
            self.assertEqual(db.query(NotificationEvent).one().request_id, origin)
        events = [json.loads(row.getMessage()) for row in logs.records]
        self.assertEqual([(e['recipient_count'], e.get('error_code')) for e in events],
                         [(0, 'NO_RESPONSIBLE_USER'), (0, 'ACTOR_EXCLUDED'), (1, None)])
        for marker in (ADDRESS, NAME):
            self.assertNotIn(marker, stream.getvalue() + str(logs.output))

    def test_uncertain_transport_manual_retry_trace_and_audit(self):
        def timeout(*_args):
            raise TimeoutError(ADDRESS + ' ' + NAME)

        stream = io.StringIO()
        with self.assertLogs('operations') as logs, redirect_stdout(stream), redirect_stderr(stream):
            with operation('api') as origin, database.SessionLocal() as db:
                mail_id = queue(db)
                db.commit()
            base = f'{OUTBOX}/{mail_id}'
            enable = self.client.post(base + '/diagnostics/enable', headers=self.operator, json=REASON)
            self.assertEqual(enable.status_code, 200, enable.text)
            self.assertEqual(enable.json()['entries'], [])
            self.assertTrue(deliver_one(timeout))
            self.assertFalse(deliver_one(lambda *_: self.fail('unexpected automatic retry')))
            result = self.client.get(OUTBOX, headers=self.operator, params={'request_id': origin})
            item, = result.json()['items']
            self.assertEqual(item['id'], mail_id)
            self.assertEqual(item['diagnostic_until'], enable.json()['expires_at'])
            self.assertNotIn('entries', item)
            self.assertEqual(item['state'], 'uncertain')
            resolved = self.client.post(base + '/resolve', headers=self.operator, json={
                'attempt_id': item['attempt_id'], 'action': 'retry', 'confirmed_external_check': True, **REASON})
            self.assertEqual(resolved.status_code, 200, resolved.text)
            self.assertTrue(deliver_one(lambda *_: None))
            view = self.client.post(base + '/diagnostics/view', headers=self.operator, json=REASON)
            self.assertEqual(view.status_code, 200, view.text)
        entries = view.json()['entries']
        self.assertEqual([e['phase'] for e in entries],
                         ['preparation', 'transport', 'retry', 'preparation', 'transport'])
        failed, sent = entries[1], entries[-1]
        self.assertEqual(failed['exception'], 'TimeoutError')
        self.assertEqual(failed['error_code'], 'DELIVERY_NOT_CONFIRMED')
        self.assertTrue(failed['frames'][-1].endswith(':timeout'))
        self.assertGreaterEqual(failed['duration_ms'], 0)
        self.assertEqual(failed['attempt_id'], item['attempt_id'])
        self.assertNotEqual(sent['attempt_id'], item['attempt_id'])
        self.assertEqual(sent['attempt_count'], 2)
        events = [json.loads(row.getMessage()) for row in logs.records]
        deliveries = [e for e in events if e['event'] == 'mail.delivery' and e['mail_id'] == mail_id]
        self.assertEqual([e['state'] for e in deliveries],
                         ['queued', 'sending', 'uncertain', 'queued', 'sending', 'sent'])
        self.assertEqual(deliveries[0]['request_id'], origin)
        self.assertEqual(deliveries[-1]['origin_id'], origin)
        self.assertEqual(deliveries[-1]['attempt_id'], sent['attempt_id'])
        self.assertEqual(deliveries[2]['location'], failed['frames'][-1])
        self.assertNotIn('frames', deliveries[2])
        for marker in (NAME, ADDRESS, 'SyntheticMessageBody', REASON['reason']):
            self.assertNotIn(marker, stream.getvalue() + str(logs.output) + view.text)
        found = self.client.get(OUTBOX, headers=self.operator, params={'mail_id': mail_id, 'state': 'all'})
        self.assertEqual(found.json()['items'][0]['state'], 'sent')
        audit = self.client.get('/api/v1/audit', headers=self.headers('admin'), params={'q': mail_id})
        records = audit.json()['items']
        self.assertCountEqual([e['action'] for e in records],
                              ['mail.diagnostics_enabled', 'mail.delivery_resolved', 'mail.diagnostics_viewed'])
        for event in records:
            self.assertEqual(event['actor_id'], '2')
            self.assertEqual(event['entity_id'], mail_id)
            self.assertTrue(event['occurred_at'])
            self.assertEqual(event['details']['reason'], REASON['reason'])
            if event['action'] == 'mail.delivery_resolved':
                self.assertEqual(event['details']['attempt_id'], failed['attempt_id'])
                self.assertEqual(event['details']['resolution'], 'retry')
                self.assertNotIn('provider_reference', event['details'])

    def test_diagnostics_expire_even_before_worker_cleanup_and_do_not_restart(self):
        with database.SessionLocal() as db:
            mail_id = queue(db)
            db.commit()
        base = f'{OUTBOX}/{mail_id}/diagnostics/'
        now = datetime(2026, 12, 13, 14)
        with patch('api.mail_outbox.utcnow', return_value=now):
            enabled = self.client.post(base + 'enable', headers=self.operator, json=REASON)
            self.assertEqual(datetime.fromisoformat(enabled.json()['expires_at']),
                             (now + timedelta(minutes=15)).replace(tzinfo=timezone.utc))
            self.assertEqual(self.client.post(base + 'enable', headers=self.operator, json=REASON).status_code, 409)
        expiry = now + timedelta(minutes=15)
        with patch('api.mail_outbox.utcnow', return_value=expiry), patch('core.mail_diagnostics.utcnow', return_value=expiry):
            self.assertEqual(self.client.post(base + 'view', headers=self.operator, json=REASON).status_code, 410)
            self.assertIsNone(self.client.get(OUTBOX, headers=self.operator).json()['items'][0]['diagnostic_until'])
            self.assertTrue(deliver_one(lambda *_: None))
            with database.SessionLocal() as db:
                self.assertEqual(db.get(MailDiagnostic, mail_id).entries, [])
                purge_expired(db)
                db.commit()
                self.assertEqual(db.query(MailDiagnostic).count(), 0)
                self.assertEqual(db.get(MailOutbox, mail_id).state, 'sent')
