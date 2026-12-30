"""Cancellation permissions, immutable reversal artifacts and delivery transactions."""
import base64
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest
from unittest.mock import patch
from fastapi import HTTPException

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

import database
import test_workflow_policy_v2
from core.budget_income import budget_income_totals
from core.invoice_document import InvoiceDocument
from core.generated_invoices import document_fields
from core.outgoing_cancellation import reversal_document
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.identity import AppConfiguration
from models.mail_outbox import MailOutbox
from models.outgoing_cancellation import OutgoingCancellation
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from schema.e_invoice import DokumentPruefbericht
from tests.invoice_samples import invoice_data, mock_generated


class OutgoingCancellationTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.tearDownClass.__func__)
    headers = test_workflow_policy_v2.WorkflowPolicyV2Tests.headers
    setUp = test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp
    make_invoice = test_workflow_policy_v2.WorkflowPolicyV2Tests.make_invoice
    execute = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute
    actions = test_workflow_policy_v2.WorkflowPolicyV2Tests.actions

    def outgoing(self, *, sent=True, format_='xrechnung', **changes):
        doc = InvoiceDocument(**invoice_data(kunde_email='recipient@example.org', **changes))
        id = self.make_invoice(amount=str(doc.gross), outgoing=True)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            doc = doc.model_copy(update={'rechnungsnummer':invoice.invoice_number})
            result = mock_generated(doc, format_)
            fields = document_fields(doc, format_, DokumentPruefbericht.model_validate(result['pruefbericht']))
            fields['document_data']['_artifacts'] = {k:result[k] for k in ['pdf_sha256', 'xml_sha256']}
            for key, value in fields.items():
                setattr(invoice, key, value)
            invoice.file_blob, invoice.xml_blob = base64.b64decode(result['pdf_base64']), base64.b64decode(result['xml_base64'])
            invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT if sent else InvoiceStatus.OUT_AWAITING_APPROVAL
            db.get(Budget, 1).outgoing_amount += invoice.amount
            if sent:
                step = db.query(Workflows).filter_by(invoice_id=id, step_id='SENT2CUSTOMER').one()
                step.completed, step.completed_by, step.completed_at = True, 1, datetime(2026,10,20)
                db.add(MailOutbox(invoice_id=id, purpose='SENT2CUSTOMER', state='sent',
                    sender='invoices@example.org', recipients=[doc.kunde_email], message=b'Synthetic original mail', sent_at=datetime(2026,10,20)))
            db.commit()
        return id

    def version(self, id):
        with database.SessionLocal() as db:
            return db.get(Invoice, id).version

    def cancel(self, id, *, username='member', roles=None, **extra):
        return self.client.post(f'/api/v1/workflows/invoice/{id}/cancel', headers=self.headers(username, roles),
            json={'expected_invoice_version':self.version(id), 'confirmed':True, 'comment':'Auftrag zurückgenommen.', **extra})

    def draft(self, id):
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post(f'/api/v1/workflows/invoice/{id}/cancellation-draft', headers=self.headers(),
                json={'expected_invoice_version':self.version(id)})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_creator_can_abort_every_active_phase_without_becoming_treasurer(self):
        for phase in ['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED']:
            id = self.outgoing(sent=phase != 'SENT2CUSTOMER')
            with database.SessionLocal() as db:
                db.query(UserOrgUnit).filter_by(user_id=1).update({'responsible':False})
                steps = db.query(Workflows).filter_by(invoice_id=id).order_by(Workflows.step_position).all()
                for step in steps:
                    step.completed = step.step_position < next(s.step_position for s in steps if s.step_id == phase)
                    if step.completed:
                        step.completed_by, step.completed_at = 2, datetime(2026,10,20)
                db.commit()
            actions = self.actions(id, username='member', roles=[])
            self.assertTrue(actions['cancel'], (phase, actions))
            self.assertFalse(actions['paid'])
            response = self.cancel(id, roles=[])
            self.assertEqual(response.status_code, 200, response.text)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Invoice,id).status, InvoiceStatus.REJECTED)
                self.assertEqual(db.get(OutgoingCancellation,id).mode, 'internal')
                self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id,purpose='CANCELLATION').count(),0)
            self.assertEqual(self.cancel(id).status_code,403)

    def test_budget_owner_and_supervisor_can_abort_but_finance_role_alone_cannot(self):
        for username in ['member', 'admin']:
            id = self.outgoing()
            with database.SessionLocal() as db:
                db.get(Invoice,id).creator_id = 2
                db.commit()
            response = self.cancel(id, username=username, roles=[])
            self.assertEqual(response.status_code,200,response.text)
        for roles in [['treasurer'], ['admin'], ['secretary']]:
            id = self.outgoing()
            self.assertEqual(self.cancel(id,username='outsider',roles=roles).status_code,403)

    def test_optional_storno_reading_copy_is_not_part_of_the_default(self):
        id = self.outgoing()
        draft = self.draft(id)
        self.assertEqual(draft['attachments'], [draft['xml_name']])
        result = self.cancel(id, send_cancellation=True, cancellation_number=draft['cancellation_number'],
            mail={'subject': 'Test', 'body': 'Storno', 'include_additional_file': True})
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            mail = db.get(MailOutbox, db.get(OutgoingCancellation, id).mail_id)
            mime = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual([p.get_filename() for p in mime.iter_attachments()], [draft['xml_name'], draft['file_name']])

    def test_storno_keeps_original_and_queues_only_the_derived_document_with_edited_mail(self):
        id = self.outgoing()
        with database.SessionLocal() as db:
            original = db.get(Invoice,id)
            before = (original.file_blob,original.xml_blob,deepcopy(original.document_data),original.amount)
        d = self.draft(id)
        self.assertTrue(d['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
        self.assertIn(d['cancellation_number'], d['body'])
        self.assertNotEqual(d['cancellation_number'],d['original_invoice_number'])
        self.assertEqual(d['document']['dokumenttyp'],'384')
        self.assertEqual(Decimal(d['totals']['gross']),Decimal('-119'))
        self.assertEqual(d['document']['kunde_email'],'recipient@example.org')
        self.assertEqual(self.draft(id)['cancellation_number'],d['cancellation_number'])
        response = self.cancel(id,send_cancellation=True,cancellation_number=d['cancellation_number'],
            mail={'subject':'Individueller Betreff','body':'Bitte entschuldigen Sie den Rechnungsfehler.'})
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            original, cancellation = db.get(Invoice,id), db.get(OutgoingCancellation,id)
            self.assertEqual((original.file_blob,original.xml_blob,original.document_data,original.amount),before)
            self.assertEqual(db.get(Budget,1).outgoing_amount,0)
            mail = db.get(MailOutbox,cancellation.mail_id)
            self.assertEqual(mail.recipients,['recipient@example.org'])
            mime = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual(str(mime['Subject']),'Individueller Betreff')
            self.assertIn('Bitte entschuldigen',mime.get_body(preferencelist=('plain',)).get_content())
            self.assertEqual([part.get_payload(decode=True) for part in mime.iter_attachments()],
                [cancellation.xml_blob])
            self.assertEqual(mime.get('Bcc'),None)
            # A reserved cancellation number is never reusable for a new invoice.
            from core.outgoing import require_number, reserve_number
            candidate = InvoiceDocument.model_validate({k:v for k,v in original.document_data.items() if k != '_artifacts'})
            candidate = candidate.model_copy(update={'rechnungsnummer':cancellation.invoice_number,
                'rechnungsdatum':InvoiceDocument.model_validate(d['document']).rechnungsdatum})
            with self.assertRaises(HTTPException):
                require_number(db,candidate,1,1)
            with self.assertRaises(HTTPException):
                reserve_number(db,db.get(AppConfiguration,1),
                    1,1,candidate.rechnungsdatum,cancellation.number_key)
        for kind in ['pdf','xml']:
            self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{id}/cancellation-document/{kind}',headers=self.headers()).status_code,200)
        actions = self.actions(id,username='member')
        self.assertTrue(actions['cancelled']); self.assertFalse(actions['cancel'])
        self.assertEqual(actions['cancellation_delivery_state'],'queued')

    def test_cancellation_uses_corrected_delivery_address_without_changing_original_contact(self):
        id = self.outgoing()
        with database.SessionLocal() as db:
            db.get(Invoice, id).customer_email = 'corrected@example.org'
            db.commit()
        draft = self.draft(id)
        self.assertEqual(draft['recipient'], 'corrected@example.org')
        self.assertEqual(draft['document']['kunde_email'], 'recipient@example.org')
        response = self.cancel(id, send_cancellation=True, cancellation_number=draft['cancellation_number'],
                               mail={'subject': 'Stornorechnung', 'body': 'Anbei die Stornorechnung.'})
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=id, purpose='CANCELLATION').one()
            self.assertEqual(mail.recipients, ['corrected@example.org'])

    def test_cancel_requires_reason_and_explicit_confirmation(self):
        id = self.outgoing()
        for extra in ({'confirmed': False}, {'comment': None}, {'comment': '  '}):
            with self.subTest(extra=extra):
                self.assertEqual(self.cancel(id, **extra).status_code, 422)
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/decline', headers=self.headers(),
                                    json={'comment': 'Der Auftrag wurde zurückgenommen.'})
        self.assertEqual(response.status_code, 409)

    def test_no_storno_before_confirmed_send_and_internal_abort_cancels_queued_mail(self):
        id = self.outgoing(sent=False)
        with database.SessionLocal() as db:
            db.add(MailOutbox(invoice_id=id,purpose='SENT2CUSTOMER',state='queued',sender='invoices@example.org',
                recipients=['recipient@example.org'],message=b'Synthetic not yet sent'))
            db.commit()
        options = self.client.get(f'/api/v1/workflows/invoice/{id}/cancel-options',headers=self.headers()).json()
        self.assertTrue(options['cancel']); self.assertFalse(options['cancellation_available'])
        denied = self.client.post(f'/api/v1/workflows/invoice/{id}/cancellation-draft',headers=self.headers(),
            json={'expected_invoice_version':self.version(id)})
        self.assertEqual(denied.status_code,409)
        self.assertEqual(self.cancel(id).status_code,200)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id,purpose='SENT2CUSTOMER').one().state,'cancelled')

    def test_abort_withdraws_retried_reminders_and_prevents_retry_of_uncertain_reminders(self):
        id = self.outgoing()
        with database.SessionLocal() as db:
            queued = MailOutbox(invoice_id=id,purpose='REMINDER_1_SENT',state='queued',attempt_count=1,
                sender='invoices@example.org',recipients=['recipient@example.org'],message=b'Synthetic retry')
            uncertain = MailOutbox(invoice_id=id,purpose='REMINDER_2_SENT',state='uncertain',attempt_count=1,attempt_id='attempt',
                sender='invoices@example.org',recipients=['recipient@example.org'],message=b'Synthetic uncertain')
            db.add_all([queued,uncertain]); db.commit()
            queued_id,uncertain_id = queued.id,uncertain.id
        self.assertEqual(self.cancel(id).status_code,200)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox,queued_id).state,'cancelled')
            self.assertEqual(db.get(MailOutbox,uncertain_id).state,'uncertain')
        result = self.client.post(f'/api/v1/mail-outbox/{uncertain_id}/resolve',headers=self.headers('treasurer'),
            json={'action':'retry','attempt_id':'attempt','confirmed_external_check':True,'reason':'Synthetic external check confirmed no delivery.'})
        self.assertEqual(result.status_code,409,result.text)
        confirmed = self.client.post(f'/api/v1/mail-outbox/{uncertain_id}/resolve',headers=self.headers('treasurer'),
            json={'action':'confirm_sent','attempt_id':'attempt','confirmed_external_check':True,'reason':'Synthetic external delivery confirmation.'})
        self.assertEqual(confirmed.status_code,200,confirmed.text)

    def test_stale_version_and_document_tampering_and_permission_revocation_are_rejected(self):
        id = self.outgoing()
        d = self.draft(id)
        command = {'send_cancellation':True,'cancellation_number':d['cancellation_number'],
            'mail':{'subject':d['subject'],'body':d['body']}}
        for forbidden in [{'document':d['document']},{'recipient':'other@example.org'},{'format':'zugferd'}]:
            self.assertEqual(self.cancel(id,**command,**forbidden).status_code,422)
        with database.SessionLocal() as db:
            db.get(Invoice,id).version += 1
            db.commit()
        self.assertEqual(self.cancel(id,**command).status_code,409)
        self.assertEqual(self.client.post(f'/api/v1/workflows/invoice/{id}/cancel',headers=self.headers(),
            json={'expected_invoice_version':d['expected_invoice_version'], 'confirmed':True, 'comment':'Auftrag zurückgenommen.'}).status_code,409)
        d = self.draft(id)
        with database.SessionLocal() as db:
            cancellation = db.get(OutgoingCancellation,id)
            cancellation.xml_blob += b'changed'
            db.commit()
        self.assertEqual(self.cancel(id,**command).status_code,409)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id,purpose='CANCELLATION').count(),0)
            db.get(Invoice,id).creator_id = 2
            db.query(UserOrgUnit).filter_by(user_id=1).update({'responsible':False})
            db.commit()
        self.assertEqual(self.cancel(id).status_code,403)

    def test_failed_generation_or_mail_queue_never_aborts_the_workflow(self):
        id = self.outgoing()
        with patch('api.e_invoices_outgoing.generate_invoice_document',return_value={'generated':False,
                'pruefbericht':{'status':'fehler','scope':'xml'}}):
            result = self.client.post(f'/api/v1/workflows/invoice/{id}/cancellation-draft',headers=self.headers(),
                json={'expected_invoice_version':self.version(id)})
        self.assertEqual(result.status_code,503,result.text)
        d = self.draft(id)
        with patch('workflows.mail.Mail.send',side_effect=RuntimeError('Synthetic transport failure')):
            response = self.cancel(id,send_cancellation=True,cancellation_number=d['cancellation_number'],
                mail={'subject':d['subject'],'body':d['body']})
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice,id).is_archived)
            self.assertIsNone(db.get(OutgoingCancellation,id).completed_at)
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id,purpose='CANCELLATION').count(),0)

    def test_aborting_after_payment_is_unavailable_and_preserves_paid_income(self):
        id = self.outgoing()
        with database.SessionLocal() as db:
            invoice = db.get(Invoice,id)
            invoice.status, invoice.is_archived = InvoiceStatus.PAID,True
            db.add(Workflows(invoice_id=id,step_id='PAID',step_position=100,description='Zahlung erfasst',
                responsible='Kassier',action='',completed=True,completed_by=2,completed_at=datetime(2026,10,21)))
            db.commit()
            before = budget_income_totals(db,[1])[1].paid
        self.assertFalse(self.actions(id,username='member')['cancel'])
        self.assertFalse(self.actions(id,username='treasurer')['cancel'])
        self.assertEqual(self.cancel(id).status_code, 403)
        self.assertEqual(self.cancel(id, username='treasurer').status_code, 403)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).status,InvoiceStatus.PAID)
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=id,step_id='PAID').one().completed_by,2)
            self.assertEqual(budget_income_totals(db,[1])[1].paid,before)

    def test_reversal_exactly_inverts_discounts_tax_groups_prepayment_and_rounding(self):
        for discount in [{},{'rabatt_prozent':'12.5'},{'rabatt_betrag':'7.53'}]:
            data = invoice_data(vorausgezahlt='20',rundungsbetrag='0.01')
            data['posten'][0].update(discount)
            data['posten'].append({**data['posten'][0],'positionsnummer':'2','umsatzsteuersatz':'7'})
            id = self.outgoing(**{k:v for k,v in data.items() if k != 'kunde_email'})
            with database.SessionLocal() as db:
                invoice = db.get(Invoice,id)
                original = InvoiceDocument.model_validate({k:v for k,v in invoice.document_data.items() if k != '_artifacts'})
                reversal = reversal_document(invoice,'STORNO-TEST',datetime(2026,11,5).date())
                self.assertEqual((reversal.net,reversal.tax,reversal.gross,reversal.payable),
                    tuple(-v for v in (original.net,original.tax,original.gross,original.payable)))
                self.assertEqual(reversal.posten[0].einzelpreis_netto,original.posten[0].einzelpreis_netto)
                self.assertEqual(reversal.posten[0].menge,-original.posten[0].menge)

    def test_migration_adds_separate_artifacts_without_changing_existing_invoices(self):
        spec = spec_from_file_location('cancellation_migration',Path(__file__).resolve().parents[1] / 'alembic/versions/0025_outgoing_cancellation.py')
        migration = module_from_spec(spec); spec.loader.exec_module(migration)
        engine = create_engine('sqlite://')
        with engine.begin() as connection:
            for name in ['invoices','users']:
                connection.execute(text(f'CREATE TABLE {name} (id INTEGER PRIMARY KEY)'))
            connection.execute(text('CREATE TABLE outgoing_numbers (key VARCHAR(36) PRIMARY KEY)'))
            connection.execute(text('CREATE TABLE mail_outbox (id VARCHAR(36) PRIMARY KEY)'))
            connection.execute(text('INSERT INTO invoices VALUES (123)'))
            with patch.object(migration,'op',Operations(MigrationContext.configure(connection))):
                migration.upgrade()
            self.assertIn('outgoing_cancellations',inspect(connection).get_table_names())
            self.assertEqual(connection.execute(text('SELECT id FROM invoices')).scalar(),123)
        engine.dispose()
