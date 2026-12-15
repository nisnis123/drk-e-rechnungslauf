"""Optional action comments are tied to successful, authorized audit events."""
import unittest
from email import policy
from email.parser import BytesParser

from invoice_fixture_ids import invoice_fixture_id
import database
import test_workflow_policy_v2 as fixture
from models.audit import AuditEvent
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.workflows import Workflows


class WorkflowCommentTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.WorkflowPolicyV2Tests.tearDownClass.__func__)
    setUp = fixture.WorkflowPolicyV2Tests.setUp
    headers = fixture.WorkflowPolicyV2Tests.headers
    make_invoice = fixture.WorkflowPolicyV2Tests.make_invoice

    def command(self, invoice_id=invoice_fixture_id(1), **extra):
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            step = db.query(Workflows).filter_by(invoice_id=invoice_id, completed=False).order_by(Workflows.step_position).first()
            return dict(expected_invoice_version=invoice.version, expected_step_id=step.step_id,
                        expected_step_position=step.step_position, **extra)

    def audit(self, invoice_id=invoice_fixture_id(1)):
        with database.SessionLocal() as db:
            return db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(invoice_id)).order_by(AuditEvent.id.desc()).first().data

    def test_execute_and_payment_store_separate_comments_with_the_actor_and_history(self):
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(),
                                   json=self.command(comment='  Fachlich geprüft.\nBeleg passt zur Bestellung.  '))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit()['action_comment'], 'Fachlich geprüft.\nBeleg passt zur Bestellung.')
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers('treasurer'),
                                   json=self.command(comment='Überweisung im Konto geprüft.'))
        self.assertEqual(response.status_code, 200, response.text)
        history = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/history', headers=self.headers()).json()['items']
        self.assertEqual([e['data']['action_comment'] for e in history[:2]],
                         ['Überweisung im Konto geprüft.', 'Fachlich geprüft.\nBeleg passt zur Bestellung.'])
        self.assertNotEqual(history[0]['actor_id'], history[1]['actor_id'])
        steps = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertEqual([[c['comment'] for c in step['comments']] for step in steps],
            [['Fachlich geprüft.\nBeleg passt zur Bestellung.'], ['Überweisung im Konto geprüft.']])
        self.assertTrue(all(step['comments'][0]['completed_at'] for step in steps))
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers('outsider')).status_code, 403)
        with database.SessionLocal() as db:
            self.assertNotIn('Fachlich geprüft', db.get(Invoice, invoice_fixture_id(1)).notes or '')

    def test_comments_are_optional_and_blank_comments_do_not_propagate(self):
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(),
                                   json=self.command(comment='Prüfung abgeschlossen.'))
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers('treasurer'),
                                   json=self.command(comment=' \n\t '))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('action_comment', self.audit())

    def test_invalid_comments_and_forbidden_or_stale_actions_leave_no_comment(self):
        for comment in ['x' * 2001, 'Text\x00', 42]:
            response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(), json=self.command(comment=comment))
            self.assertEqual(response.status_code, 422, response.text)
        command = self.command(comment='Darf nicht gespeichert werden.')
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers('outsider'), json=command)
        self.assertEqual(response.status_code, 403, response.text)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(), json=self.command())
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers('treasurer'), json=command)
        self.assertEqual(response.status_code, 409, response.text)
        with database.SessionLocal() as db:
            self.assertFalse(any('action_comment' in (event.data or {}) for event in db.query(AuditEvent)))

    def test_decline_stores_comment_and_keeps_body_optional(self):
        version = self.command()['expected_invoice_version']
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline',
            headers={**self.headers(), 'If-Match': str(version)}, json={'comment': 'Lieferung stimmt nicht mit dem Beleg überein.'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit()['action_comment'], 'Lieferung stimmt nicht mit dem Beleg überein.')

    def test_customer_mail_never_includes_the_internal_action_comment(self):
        invoice_id = self.make_invoice(outgoing=True)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/execute', headers=self.headers(),
            json=self.command(invoice_id, comment='Interne Abstimmung bleibt intern.',
                              mail={'subject': 'Ihre Rechnung', 'body': 'Vielen Dank für die Zusammenarbeit.'}))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit(invoice_id)['action_comment'], 'Interne Abstimmung bleibt intern.')
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='SENT2CUSTOMER').one()
            message = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertIn('Vielen Dank', message.get_body().get_content())
            self.assertNotIn('Interne Abstimmung', message.get_body().get_content())

    def test_manual_delivery_and_later_payment_both_accept_internal_comments(self):
        invoice_id = self.make_invoice(outgoing=True)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/execute', headers=self.headers(),
            json=self.command(invoice_id, comment='Vor Ort mit der Kundin abgestimmt.', manual_delivery={
                'method': 'personal', 'note': 'Persönlich übergeben', 'confirmed': True}))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit(invoice_id)['action_comment'], 'Vor Ort mit der Kundin abgestimmt.')
        with database.SessionLocal() as db:
            version = db.get(Invoice, invoice_id).version
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/paid',
            headers={**self.headers('treasurer'), 'If-Match': str(version)}, json={'comment': 'Eingang auf dem Konto geprüft.'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit(invoice_id)['action_comment'], 'Eingang auf dem Konto geprüft.')

    def test_outgoing_cancellation_keeps_the_action_comment(self):
        invoice_id = self.make_invoice(outgoing=True)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/cancel', headers=self.headers(),
            json={'expected_invoice_version': self.command(invoice_id)['expected_invoice_version'],
                  'send_cancellation': False, 'confirmed': True, 'comment': 'Auftrag wurde vor Versand zurückgenommen.'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.audit(invoice_id)['action_comment'], 'Auftrag wurde vor Versand zurückgenommen.')
        steps = self.client.get(f'/api/v1/workflows/invoice/{invoice_id}', headers=self.headers()).json()
        self.assertEqual(next(s for s in steps if s['step_id'] == 'CANCELLED')['comments'][0]['comment'],
                         'Auftrag wurde vor Versand zurückgenommen.')

    def test_comments_from_before_step_metadata_and_actor_renames_remain_visible(self):
        from unittest.mock import patch
        from core.audit import record_invoice_change
        from models.user import User
        def old_record(*args, **kwargs):
            kwargs.pop('workflow_step', None)
            return record_invoice_change(*args, **kwargs)
        with patch('api.workflows.record_invoice_change', side_effect=old_record):
            response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(),
                json=self.command(comment='Kommentar vor der Timeline-Erweiterung.'))
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            snapshot = db.query(AuditEvent).filter_by(action='workflow.BUDGET_APPROVAL').one().actor_name
            db.get(User, 1).first_name = 'Neuer Profilname'
            db.commit()
        steps = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertEqual(steps[0]['comments'][0]['comment'], 'Kommentar vor der Timeline-Erweiterung.')
        self.assertEqual(steps[0]['comments'][0]['actor_name'], snapshot)
        self.assertEqual(steps[1]['comments'], [])

    def test_restarted_step_does_not_show_comments_from_its_previous_completion(self):
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(),
            json=self.command(comment='Kommentar zur früheren Freigabe.'))
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            step = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='BUDGET_APPROVAL').one()
            step.completed, step.completed_by, step.completed_at = False, None, None
            db.commit()
        steps = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertEqual(steps[0]['comments'], [])
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/execute', headers=self.headers(),
            json=self.command(comment='Kommentar zur neuen Freigabe.'))
        self.assertEqual(response.status_code, 200, response.text)
        steps = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertEqual([c['comment'] for c in steps[0]['comments']], ['Kommentar zur neuen Freigabe.'])
