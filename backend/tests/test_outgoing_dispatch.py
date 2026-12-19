"""Real HTTP boundaries for delayed drafts, explicit dates and offline delivery."""
from copy import deepcopy
from datetime import date, timedelta
from email import policy
from email.parser import BytesParser
import unittest
from unittest.mock import patch

import test_api as fixture
from core.config import settings
from core.einvoice_extract import extract_xml
from core.invoice_balance import today
from models.audit import AuditEvent
from models.invoice import Invoice, InvoiceStatus
from models.mailbox import MailboxConfiguration
from models.mail_outbox import MailOutbox
from models.notifications import OutgoingCompletionNotice
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from tests.invoice_samples import enable_test_mailbox, mock_generated


class OutgoingDispatchTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(fixture.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.APIRegressionTests.tearDownClass.__func__)
    setUp = fixture.APIRegressionTests.setUp
    headers = fixture.APIRegressionTests.headers
    reserve_number = fixture.APIRegressionTests.reserve_number
    prepare_generated_invoice = fixture.APIRegressionTests.prepare_generated_invoice

    def enable_mailbox(self):
        with fixture.database.SessionLocal() as db:
            enable_test_mailbox(db)
            db.commit()

    def create(self, username='treasurer', **changes):
        value = deepcopy(self._payload) if hasattr(self, '_payload') else self.prepare_generated_invoice()
        value['document']['rechnungsnummer'] = self.reserve_number(username=username)
        value.update(payment_days=30, **changes)
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            result = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(username), json=value)
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()['id']

    def command(self, id):
        result = self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.headers('treasurer'))
        self.assertEqual(result.status_code, 200, result.text)
        return {k: v for k, v in result.json().items() if k.startswith('expected_')}

    def prepare(self, id, day):
        command = self.command(id)
        with patch('core.outgoing_dispatch.dispatch_day', return_value=day), patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            result = self.client.post(f'/api/v1/workflows/invoice/{id}/prepare-delivery', headers=self.headers('treasurer'), json=command)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def manual(self, id, day, command=None):
        command = command or self.command(id)
        with patch('core.outgoing_dispatch.dispatch_day', return_value=day):
            return self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'), json={**command,
                'manual_delivery': {'method': 'post', 'note': 'An die Buchhaltung übergeben', 'confirmed': True,
                                    'content': {'subject': 'Rechnung', 'body': 'Hier die Unterlagen.'}}})

    def test_old_draft_has_no_due_date_and_final_dates_follow_dispatch_in_both_files(self):
        id = self.create()
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertIsNone(invoice.invoice_date)
            self.assertIsNone(invoice.due_date)
            amount = invoice.amount
        day = date(2027, 1, 31)
        prepared = self.prepare(id, day)
        self.assertEqual(prepared['invoice_date'][:10], '2027-01-31')
        self.assertEqual(prepared['due_date'][:10], '2027-03-02')
        self.assertTrue(prepared['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
        self.assertIn('bis zum 02.03.2027', prepared['body'])
        self.assertTrue(prepared['body'].endswith('Mit freundlichen Grüßen\nBeispielverein e.V.'))
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.amount, amount)
            self.assertEqual(extract_xml(invoice.xml_blob)['metadaten']['rechnungsdatum'], '2027-01-31')
            self.assertEqual(extract_xml(invoice.xml_blob)['metadaten']['faelligkeitsdatum'], '2027-03-02')
            self.assertFalse(invoice.is_overdue)
        stale = self.manual(id, day + timedelta(days=1))
        self.assertEqual(stale.status_code, 409, stale.text)
        regenerated = self.prepare(id, day + timedelta(days=1))
        self.assertNotEqual(prepared['expected_invoice_version'], regenerated['expected_invoice_version'])
        self.assertEqual(self.client.get(f'/api/v1/invoices/{id}/file', headers=self.headers('treasurer'),
            params={'expected_version': prepared['expected_invoice_version']}).status_code, 409)
        self.assertEqual(self.manual(id, day + timedelta(days=1)).status_code, 200)

    @patch.object(settings, 'LOCAL_MAILPIT_DELIVERY', False)
    def test_offline_send_and_both_reminders_need_no_mailbox_and_preserve_original(self):
        id = self.create()
        day = date(2026, 11, 15)
        self.prepare(id, day)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            original = (invoice.xml_blob, invoice.file_blob, invoice.invoice_date, invoice.due_date)
        # A local SMTP capture service is running, but no mailbox is active.
        with patch.object(settings, 'MAIL_ENABLED', True), patch('core.outgoing_dispatch.dispatch_day', return_value=day):
            url = f'/api/v1/workflows/invoice/{id}'
            headers = self.headers('treasurer')
            for step_id in ['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT']:
                draft = self.client.get(url + '/mail-draft', headers=headers).json()
                self.assertEqual(draft['expected_step_id'], step_id)
                self.assertTrue(draft['recipient'])
                self.assertFalse(draft['email_available'])
                self.assertFalse(draft['email_transport_available'])
                self.assertIn('kein Rechnungspostfach aktiv', draft['email_unavailable_reason'])
                command = {k: v for k, v in draft.items() if k.startswith('expected_')}
                for extra in [{}, {'mail': {'subject': 'Test', 'body': 'Test'}}]:
                    result = self.client.post(url + '/execute', headers=headers, json=command | extra)
                    self.assertEqual(result.status_code, 409, result.text)
                    self.assertEqual(result.json()['detail'], draft['email_unavailable_reason'])
                result = self.manual(id, day)
                self.assertEqual(result.status_code, 200, result.text)
                with fixture.database.SessionLocal() as db:
                    invoice = db.get(Invoice, id)
                    evidence = invoice.dispatch_data['deliveries'][step_id]
                    self.assertEqual(evidence['method'], 'post')
                    self.assertEqual(evidence['actor_id'], 2)
                    self.assertIn('pdf_sha256', evidence)
                    self.assertEqual((invoice.xml_blob, invoice.file_blob, invoice.invoice_date, invoice.due_date), original)
                    self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id, purpose=step_id).count(), 0)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, id).status, InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT)

    def test_reminders_include_all_partial_payments_and_use_the_current_balance(self):
        self.enable_mailbox()
        invoice_id = self.create()
        day = today()
        self.prepare(invoice_id, day)
        sent = self.manual(invoice_id, day)
        self.assertEqual(sent.status_code, 200, sent.text)

        workflow_url = f'/api/v1/workflows/invoice/{invoice_id}'
        settlement_url = f'/api/v1/invoice-corrections/invoice/{invoice_id}/settle'
        headers = self.headers('treasurer')
        no_payment = self.client.get(f'{workflow_url}/mail-draft', headers=headers).json()
        self.assertTrue(no_payment['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
        self.assertIn('bisher keinen Zahlungseingang festgestellt', no_payment['body'])
        stale = {key: value for key, value in no_payment.items() if key.startswith('expected_')}
        self.assertEqual(stale['expected_step_id'], 'REMINDER_1_SENT')

        for amount in ('12.00', '18.50'):
            payment = self.client.post(settlement_url, headers=headers, json={
                'expected_invoice_version': self.command(invoice_id)['expected_invoice_version'],
                'kind': 'payment', 'amount': amount, 'booking_date': day.isoformat(),
                'evidence': 'Bankreferenz zum Test-Zahlungseingang',
            })
            self.assertEqual(payment.status_code, 200, payment.text)

        old_reminder = self.manual(invoice_id, day, stale)
        self.assertEqual(old_reminder.status_code, 409, old_reminder.text)
        first = self.client.get(f'{workflow_url}/mail-draft', headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        draft = first.json()
        self.assertEqual(draft['expected_step_id'], 'REMINDER_1_SENT')
        self.assertTrue(draft['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
        self.assertNotIn('keinen Zahlungseingang', draft['body'])
        self.assertIn('insgesamt 30,50 EUR erhalten', draft['body'])
        self.assertIn('88,50 EUR offen', draft['body'])

        first_sent = self.client.post(f'{workflow_url}/execute', headers=headers, json={
            **self.command(invoice_id), 'manual_delivery': {
                'method': 'post', 'note': 'Zahlungserinnerung weitergegeben', 'confirmed': True,
                'content': {'subject': draft['subject'], 'body': draft['body']},
            },
        })
        self.assertEqual(first_sent.status_code, 200, first_sent.text)
        second = self.command(invoice_id)
        self.assertEqual(second['expected_step_id'], 'REMINDER_2_SENT')
        second_sent = self.client.post(f'{workflow_url}/execute', headers=headers, json=second)
        self.assertEqual(second_sent.status_code, 200, second_sent.text)
        with fixture.database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='REMINDER_2_SENT').one()
            body = BytesParser().parsebytes(mail.message).get_payload()[0].get_payload(decode=True).decode('utf-8')
            self.assertTrue(body.startswith('Sehr geehrte Damen und Herren,'))
            self.assertIn('insgesamt 30,50 EUR erhalten', body)
            self.assertIn('88,50 EUR offen', body)

    def test_second_reminder_exposes_actual_delivery_and_calendar_holds(self):
        from app.mail_worker import accepted
        from core.browser_sessions import utcnow
        self.enable_mailbox()
        invoice_id, day = self.create(), today()
        self.prepare(invoice_id, day)
        self.assertEqual(self.manual(invoice_id, day).status_code, 200)
        url = f'/api/v1/workflows/invoice/{invoice_id}'
        headers = self.headers('treasurer')

        def actions():
            response = self.client.get(url + '/actionrequired/', headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        self.assertEqual(self.client.post(url + '/execute', headers=headers, json=self.command(invoice_id)).status_code, 200)
        for state, wait in [('queued', 'delivery'), ('sending', 'delivery'), ('uncertain', 'outbox')]:
            with fixture.database.SessionLocal() as db:
                db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='REMINDER_1_SENT').one().state = state
                db.commit()
            waiting = actions()
            self.assertFalse(waiting['action'])
            self.assertEqual(waiting['reminder_wait'], wait)
            self.assertIsNone(waiting['reminder_available_from'])
        with fixture.database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='REMINDER_1_SENT').one()
            mail.state, mail.sent_at = 'sent', utcnow()
            accepted(db, mail)
            db.commit()
        ready = actions()
        self.assertTrue(ready['action'])
        self.assertIsNone(ready['reminder_wait'])
        self.assertGreater(ready['invoice_version'], waiting['invoice_version'])
        self.assertEqual(self.command(invoice_id)['expected_step_id'], 'REMINDER_2_SENT')
        until = day + timedelta(days=7)
        with fixture.database.SessionLocal() as db:
            db.get(Invoice, invoice_id).return_review = {'pending':False, 'pause_until':until.isoformat()}
            db.commit()
        paused = actions()
        self.assertFalse(paused['action'])
        self.assertEqual(paused['reminder_wait'], 'hold')
        self.assertEqual(paused['reminder_available_from'], until.isoformat())
        with patch('core.invoice_balance.today', return_value=until):
            self.assertTrue(actions()['action'])
            self.assertIsNone(actions()['reminder_wait'])

    def test_recorded_payments_withdraw_queued_reminders_before_delivery(self):
        self.enable_mailbox()
        invoice_id = self.create()
        day = today()
        self.prepare(invoice_id, day)
        self.assertEqual(self.manual(invoice_id, day).status_code, 200)
        with fixture.database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()
        workflow_url = f'/api/v1/workflows/invoice/{invoice_id}'
        corrections_url = f'/api/v1/invoice-corrections/invoice/{invoice_id}'
        headers = self.headers('treasurer')

        def queue_reminder():
            response = self.client.post(f'{workflow_url}/execute', headers=headers, json=self.command(invoice_id))
            self.assertEqual(response.status_code, 200, response.text)
            with fixture.database.SessionLocal() as db:
                return db.query(MailOutbox.id).filter_by(invoice_id=invoice_id, purpose='REMINDER_1_SENT', state='queued').scalar()

        def record_payment(amount):
            with fixture.database.SessionLocal() as db:
                version = db.get(Invoice, invoice_id).version
            return self.client.post(f'{corrections_url}/settle', headers=headers, json={
                'expected_invoice_version': version, 'kind': 'payment', 'amount': amount, 'booking_date': day.isoformat(),
            })

        first_mail_id = queue_reminder()
        details = self.client.get(corrections_url, headers=headers)
        self.assertEqual(details.status_code, 200, details.text)
        self.assertTrue(details.json()['can_record_payment'])
        partial = record_payment('30.50')
        self.assertEqual(partial.status_code, 200, partial.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, first_mail_id).state, 'cancelled')
            self.assertIsNone(db.get(OutgoingCompletionNotice, (invoice_id, 1)))
        draft = self.client.get(f'{workflow_url}/mail-draft', headers=headers).json()
        self.assertEqual(draft['expected_step_id'], 'REMINDER_1_SENT')
        self.assertIn('88,50 EUR offen', draft['body'])

        second_mail_id = queue_reminder()
        for state in ('sending', 'uncertain'):
            with self.subTest(state=state):
                with fixture.database.SessionLocal() as db:
                    db.get(MailOutbox, second_mail_id).state = state
                    db.commit()
                details = self.client.get(corrections_url, headers=headers)
                self.assertFalse(details.json()['can_record_payment'])
                self.assertEqual(record_payment('88.50').status_code, 409)
        # A retry returns the reminder to the queue after manual reconciliation.
        with fixture.database.SessionLocal() as db:
            db.get(MailOutbox, second_mail_id).state = 'queued'
            db.commit()

        full = record_payment('88.50')
        self.assertEqual(full.status_code, 200, full.text)
        self.assertFalse(self.client.get(corrections_url, headers=headers).json()['can_record_payment'])
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(MailOutbox, second_mail_id).state, 'cancelled')
            self.assertEqual(db.get(Invoice, invoice_id).status, InvoiceStatus.PAID)
            self.assertIsNotNone(db.get(OutgoingCompletionNotice, (invoice_id, 1)))
        self.assertEqual(self.client.get(f'{workflow_url}/mail-draft', headers=headers).status_code, 409)

    def test_unconfirmed_manual_date_and_unprepared_delivery_are_rejected(self):
        value = self.prepare_generated_invoice()
        self._payload = deepcopy(value)
        value.update(manual_invoice_date=True, manual_date_confirmed=False)
        result = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=value)
        self.assertEqual(result.status_code, 422)
        id = self.create()
        self.assertEqual(self.manual(id, date(2026, 11, 15)).status_code, 409)
        self.prepare(id, date(2026, 11, 15))
        command = self.command(id)
        result = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'), json={**command,
            'manual_delivery': {'method': 'post', 'note': 'Nicht versandt', 'confirmed': False}})
        self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.post(f'/api/v1/workflows/invoice/{id}/prepare-delivery', headers=self.headers('outsider'), json=command).status_code, 403)

    def test_explicit_manual_invoice_date_keeps_payment_deadline_relative_to_dispatch(self):
        id = self.create(manual_invoice_date=True, manual_date_confirmed=True)
        prepared = self.prepare(id, date(2027, 2, 1))
        self.assertEqual(prepared['invoice_date'][:10], '2026-10-20')
        self.assertEqual(prepared['due_date'][:10], '2027-03-03')
        self.assertEqual(prepared['dispatch_data']['manual_date_confirmed_by'], 2)

    def test_payment_text_and_edit_mode_survive_final_document_generation(self):
        self._payload = self.prepare_generated_invoice()
        cases = [
            (False, 'Bitte überweisen Sie den Rechnungsbetrag innerhalb von 30 Tagen nach Rechnungsdatum unter Angabe der Rechnungsnummer.'),
            (True, 'Bitte verwenden Sie bei der Überweisung die vereinbarte Buchungsreferenz.'),
        ]
        for custom, text in cases:
            with self.subTest(custom=custom):
                self._payload['document']['zahlungsbedingung_text'] = text
                id = self.create(custom_payment_terms=custom)
                prepared = self.prepare(id, date(2027, 2, 1))
                self.assertIs(prepared['dispatch_data']['custom_payment_terms'], custom)
                self.assertEqual(prepared['due_date'][:10], '2027-03-03')
                with fixture.database.SessionLocal() as db:
                    invoice = db.get(Invoice, id)
                    self.assertEqual(invoice.document_data['zahlungsbedingung_text'], text)
                    self.assertEqual(extract_xml(invoice.xml_blob)['metadaten']['zahlungsbedingung_text'], text)

    def test_attachment_defaults_overrides_and_queued_files_match_graph(self):
        from core.mailbox_mime import outgoing_graph_message
        from core.outgoing_dispatch import refresh_queued_document

        self.enable_mailbox()
        day = date(2026, 11, 15)
        self._payload = self.prepare_generated_invoice()
        for format_, preference, override in [
            ('zugferd', False, None), ('xrechnung', False, None),
            ('zugferd', True, None), ('xrechnung', True, False),
            ('zugferd', False, True), ('xrechnung', False, True),
        ]:
            with self.subTest(format=format_, preference=preference, override=override):
                id = self.create(format=format_, include_additional_file=preference)
                draft = self.prepare(id, day)
                pair = [draft['file_name'], draft['xml_name']]
                if format_ == 'xrechnung':
                    pair.reverse()
                self.assertEqual(draft['attachments'], pair if preference else pair[:1])
                self.assertEqual(draft['attachment_options']['additional'], pair[1:])
                mail = {'subject': 'Test', 'body': 'Rechnung im Anhang'}
                if override is not None:
                    mail['include_additional_file'] = override
                command = {k: v for k, v in draft.items() if k.startswith('expected_')}
                with patch('core.outgoing_dispatch.dispatch_day', return_value=day):
                    result = self.client.post(f'/api/v1/workflows/invoice/{id}/execute',
                        headers=self.headers('treasurer'), json=command | {'mail': mail})
                self.assertEqual(result.status_code, 200, result.text)
                both = preference if override is None else override
                with fixture.database.SessionLocal() as db:
                    invoice = db.get(Invoice, id)
                    row = db.query(MailOutbox).filter_by(invoice_id=id, purpose='SENT2CUSTOMER').one()
                    for shift in (0, 1):
                        with patch('core.outgoing_dispatch.dispatch_day', return_value=day + timedelta(days=shift)), patch(
                                'api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
                            refresh_queued_document(db, row)
                        expected = {invoice.file_name: invoice.file_blob, invoice.xml_name: invoice.xml_blob}
                        message = BytesParser(policy=policy.default).parsebytes(row.message)
                        parts = list(message.iter_attachments())
                        self.assertEqual([p.get_filename() for p in parts], pair if both else pair[:1])
                        self.assertTrue(all(p.get_content_type() == 'application/' + p.get_filename().split('.')[-1]
                                            for p in parts))
                        self.assertEqual([p.get_payload(decode=True) for p in parts], [expected[p.get_filename()] for p in parts])
                        _, graph = outgoing_graph_message(row.sender, row.recipients, row.message, row.id)
                        self.assertEqual([p['content'] for p in graph], [p.get_payload(decode=True) for p in parts])
                    frozen = row.message
                    row.attempt_count = 1
                    with patch('core.outgoing_dispatch.dispatch_day', return_value=day + timedelta(days=2)):
                        refresh_queued_document(db, row)
                    self.assertEqual(row.message, frozen)

    def test_mailpit_preview_requires_explicit_local_opt_in_and_isolated_transport(self):
        from api.workflows import local_mailpit_delivery
        with patch.multiple(settings, LOCAL_MAILPIT_DELIVERY=True, LOCAL_DEMO_MODE=True,
                            KEYCLOAK_REALM='DRK-local', MAIL_ENABLED=True, SMTP_HOST='mailpit',
                            SMTP_PORT=1025, SMTP_USER='', SMTP_STARTTLS=False):
            self.assertTrue(local_mailpit_delivery())
            for key, value in [('LOCAL_MAILPIT_DELIVERY', False), ('LOCAL_DEMO_MODE', False),
                               ('KEYCLOAK_REALM', 'other'), ('SMTP_HOST', 'smtp.example.org'), ('SMTP_PORT', 25)]:
                with patch.object(settings, key, value):
                    self.assertFalse(local_mailpit_delivery())

    def test_unattempted_queue_crossing_midnight_gets_fresh_attachments(self):
        from core.outgoing_dispatch import refresh_queued_document
        from workflows.mail import Mail
        id = self.create()
        self.prepare(id, date(2026, 11, 15))
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            mail = Mail('Rechnung', text_body='Zahlbar bis 15.12.2026', db=db, invoice_id=id, purpose='SENT2CUSTOMER')
            mail.add_address('to', invoice.customer_email)
            mail.add_document(invoice.file_name, invoice.file_blob)
            mail.add_document(invoice.xml_name, invoice.xml_blob)
            mail.send()
            row = db.get(MailOutbox, mail.outbox_id)
            with patch('core.outgoing_dispatch.dispatch_day', return_value=date(2026, 11, 16)), patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
                refresh_queued_document(db, row)
            self.assertEqual(invoice.invoice_date.date(), date(2026, 11, 16))
            self.assertEqual(invoice.due_date.date(), date(2026, 12, 16))
            message = BytesParser().parsebytes(row.message)
            attachments = {part.get_filename(): part.get_payload(decode=True) for part in message.walk() if part.get_filename()}
            self.assertEqual(attachments[invoice.xml_name], invoice.xml_blob)
            self.assertIn(b'16.12.2026', message.get_payload(0).get_payload(decode=True))
            frozen = (row.message, invoice.xml_blob)
            row.attempt_count = 1
            with patch('core.outgoing_dispatch.dispatch_day', return_value=date(2026, 11, 17)):
                refresh_queued_document(db, row)
            self.assertEqual((row.message, invoice.xml_blob), frozen)

    def test_manual_delivery_works_without_a_customer_mail_address(self):
        value = self.prepare_generated_invoice()
        value['document'].update(kunde_email=None, kunde_endpoint='customer@example.org', kunde_endpoint_scheme='EM')
        self._payload = value
        id = self.create()
        draft = self.prepare(id, date(2026, 11, 15))
        self.assertFalse(draft['email_available'])
        self.assertIsNone(draft['recipient'])
        self.assertEqual(self.manual(id, date(2026, 11, 15)).status_code, 200)

    def distributed_invoice(self, *, missing_email=False):
        self.enterContext(patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated))
        with fixture.database.SessionLocal() as db:
            db.add(fixture.OrganizationalUnit(id=3, name='Leitung', voted=True))
            db.flush()
            db.get(fixture.OrganizationalUnit, 1).parent_id = 3
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = True
            db.add(UserOrgUnit(user_id=3, org_unit_id=3, responsible=True))
            db.commit()
        payload = self.prepare_generated_invoice()
        payload['document']['posten'][0]['menge'] = '25'
        payload.update(payment_days=14, budget_distribution=[{
            'position': '1', 'description': 'Sanitätsdienst', 'amount': '1190.00',
            'shares': [{'budget_id': 1, 'amount': '1190.00'}]}])
        if missing_email:
            payload['document']['kunde_email'] = None
            payload['format'] = 'zugferd'
        result = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.headers(), json=payload)
        self.assertEqual(result.status_code, 201, result.text)
        id = result.json()['id']
        return id, payload

    def approve_distribution(self, id):
        owner, leader = self.headers(), self.headers('admin', [])
        url = f'/api/v1/workflows/invoice/{id}'
        for position, (step, headers) in enumerate([('BUDGET_ALLOCATION_APPROVAL', owner), ('LEAD_APPROVAL', leader)], 1):
            with fixture.database.SessionLocal() as db:
                version = db.get(Invoice, id).version
            result = self.client.post(url + '/execute', headers=headers, json={
                'expected_invoice_version': version, 'expected_step_id': step, 'expected_step_position': position})
            self.assertEqual(result.status_code, 200, result.text)

    def test_leader_can_prepare_and_send_after_budget_and_lead_approval_across_midnight(self):
        from app.mail_worker import deliver_one
        self.enable_mailbox()
        id, _ = self.distributed_invoice(missing_email=True)
        self.approve_distribution(id)
        url = f'/api/v1/workflows/invoice/{id}'
        leader = self.headers('admin', [])
        with fixture.database.SessionLocal() as db:
            self.assertIsNone(db.get(Invoice, id).invoice_date)
        draft = self.client.get(url + '/mail-draft', headers=leader)
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertTrue(draft.json()['email_transport_available'])
        self.assertFalse(draft.json()['email_available'])
        command = {k: v for k, v in draft.json().items() if k.startswith('expected_')}
        day = date(2026, 11, 15)
        with patch('core.outgoing_dispatch.dispatch_day', return_value=day):
            result = self.client.post(url + '/prepare-delivery', headers=leader, json=command)
            self.assertEqual(result.status_code, 200, result.text)
            preview = result.json()
            self.assertIsNone(preview['recipient'])
            self.assertNotIn('deliveries', preview['dispatch_data'])
            command = {k: v for k, v in preview.items() if k.startswith('expected_')}
            command.update(mail={'subject': preview['subject'], 'body': preview['body']},
                           recipient_email='buchhaltung@example.org')
            result = self.client.post(url + '/execute', headers=leader, json=command)
            self.assertEqual(result.status_code, 200, result.text)
        messages = []
        with patch('core.outgoing_dispatch.dispatch_day', return_value=day + timedelta(days=1)):
            self.assertTrue(deliver_one(lambda sender, recipients, raw: messages.append((recipients, raw))))
        recipients, raw = messages[0]
        self.assertEqual(recipients, ['buchhaltung@example.org'])
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertIn('30.11.2026', parsed.get_body().get_content())
        files = {part.get_filename(): part.get_payload(decode=True) for part in parsed.iter_attachments()}
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(files, {invoice.file_name: invoice.file_blob})
            self.assertTrue(invoice.xml_blob)
            event = db.query(AuditEvent).filter_by(entity_id=str(id), action='mail.accepted_by_server').one()
            self.assertEqual(event.data['sent_attachments'], [invoice.file_name])
            data = extract_xml(invoice.xml_blob)['metadaten']
            self.assertEqual((data['rechnungsdatum'], data['faelligkeitsdatum']), ('2026-11-16', '2026-11-30'))
            self.assertEqual(invoice.customer_email, 'buchhaltung@example.org')
            self.assertIsNone(invoice.document_data['kunde_email'])
            self.assertEqual(invoice.dispatch_data['deliveries']['SENT2CUSTOMER']['actor_id'], 3)
            self.assertEqual(invoice.status, InvoiceStatus.OUT_SENT_AWAITING_PAYMENT)

    def test_missing_address_can_only_be_filled_when_queueing_the_first_email(self):
        self.enable_mailbox()
        with fixture.database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1).one().responsible = True
            db.commit()
        self._payload = self.prepare_generated_invoice()
        self._payload['document']['kunde_email'] = None
        id = self.create(username='member', format='zugferd')
        url = f'/api/v1/workflows/invoice/{id}'
        headers = self.headers()
        self.prepare(id, today())
        command = dict(self.command(id), mail={'subject': 'Rechnung', 'body': 'Anbei die Rechnung.'})

        def send(**extra):
            return self.client.post(url + '/execute', headers=headers, json=command | extra)

        missing = send()
        self.assertEqual(missing.status_code, 422)
        self.assertIn('Keine E-Mail-Adresse', missing.json()['detail'])
        for invalid in [' ', 'ungueltig', 'ü@example.org', 'a@example.org,b@example.org', 'a@example.org\r\nBcc: b@example.org']:
            self.assertEqual(send(recipient_email=invalid).status_code, 422)
        address = 'rechnung@bücher.example.org'
        denied = self.client.post(url + '/execute', headers=self.headers('outsider'),
                                  json=dict(command, recipient_email=address))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(send(recipient_email=address, expected_invoice_version=1).status_code, 409)
        self.assertEqual(send(recipient_email=address, mail=None, manual_delivery={
            'method': 'post', 'note': 'Per Post', 'confirmed': True}).status_code, 422)
        with patch('core.role_recipients.keycloak_treasurers', return_value=[]):
            self.assertEqual(send(recipient_email=address).status_code, 422)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertIsNone(invoice.customer_email)
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).count(), 0)
            files = invoice.file_blob, invoice.xml_blob
            db.get(MailboxConfiguration, 1).active = {'outgoing_enabled': False}
            db.commit()
        draft = self.client.get(url + '/mail-draft', headers=headers).json()
        self.assertFalse(draft['email_transport_available'])
        self.assertIn('deaktiviert', draft['email_unavailable_reason'])
        self.assertEqual(send(recipient_email=address).status_code, 409)
        self.enable_mailbox()
        result = send(recipient_email=address)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(send(recipient_email=address).status_code, 409)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual((invoice.file_blob, invoice.xml_blob), files)
            event = db.query(AuditEvent).filter_by(entity_id=id, action='workflow.SENT2CUSTOMER').one()
            self.assertEqual(event.actor_id, 1)
            self.assertEqual(event.data['customer_email'], 'rechnung@xn--bcher-kva.example.org')
            mail = db.query(MailOutbox).filter_by(invoice_id=id).one()
            mail.state = 'sent'
            db.commit()
        headers = self.headers('treasurer')
        command.update(self.command(id))
        self.assertEqual(send(recipient_email='other@example.org').status_code, 422)

    def test_unactivated_mailbox_cannot_send_from_an_older_preview(self):
        self.enable_mailbox()
        id = self.create()
        preview = self.prepare(id, today())
        self.assertTrue(preview['email_available'])
        self.assertIsNone(preview['email_unavailable_reason'])
        with fixture.database.SessionLocal() as db:
            row = db.get(MailboxConfiguration, 1)
            row.candidate, row.active = row.active, None
            db.commit()
        command = {k: v for k, v in preview.items() if k.startswith('expected_')}
        for extra in [{}, {'expected_recipient_email': preview['recipient'], 'recipient_email': 'neu@example.org'}]:
            result = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'),
                json={**command, **extra, 'mail': {'subject': preview['subject'], 'body': preview['body']}})
            self.assertEqual(result.status_code, 409, result.text)
            self.assertIn('kein Rechnungspostfach aktiv', result.json()['detail'])
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, id).customer_email, preview['recipient'])
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).count(), 0)
        self.assertEqual(self.manual(id, today(), command).status_code, 200)

    def test_existing_recipient_correction_requires_matching_preview(self):
        self.enable_mailbox()
        id = self.create()
        self.prepare(id, today())
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'),
            json=dict(self.command(id), mail={'subject': 'Rechnung', 'body': 'Anbei.'}, recipient_email='other@example.org'))
        self.assertEqual(response.status_code, 409, response.text)
        with fixture.database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, id).customer_email, 'kunde@example.org')
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).count(), 0)
        result = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'),
            json=dict(self.command(id), mail={'subject': 'Rechnung', 'body': 'Anbei.'},
                      expected_recipient_email='kunde@example.org', recipient_email='kunden@example.org'))
        self.assertEqual(result.status_code, 200, result.text)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.customer_email, 'kunden@example.org')
            self.assertEqual(invoice.document_data['kunde_email'], 'kunde@example.org')
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id).one().recipients, ['kunden@example.org'])

    def test_resubmission_requeues_initial_unit_information_only_once(self):
        from models.notifications import NotificationEvent
        from test_process_editor import configure, plan

        with fixture.database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=4).one().responsible = True
            db.commit()
        configure(plan('OUTGOING_DIRECT', relations=[], approvers=[2], inform=True))
        payload = self.prepare_generated_invoice()
        headers = self.headers()
        path = '/api/v1/outgoing-e-invoices/invoice'
        self.enterContext(patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated))
        created = self.client.post(path, headers=headers, json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']

        def check_pending(count):
            with fixture.database.SessionLocal() as db:
                events = db.query(NotificationEvent).filter_by(
                    invoice_id=invoice_id, kind='process_info', processed_at=None).all()
                self.assertEqual([e.recipient for e in events], ['outsider@example.org'] * count)

        def save(version):
            response = self.client.put(f'{path}/{invoice_id}',
                headers=headers | {'If-Match': str(version)}, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()['version']

        check_pending(1)
        version = created.json()['version']
        for field in ('betreff', 'kunde_email', 'menge'):
            with self.subTest(field=field):
                reset = self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/return-to-draft',
                    headers=headers, json={'expected_invoice_version': version, 'confirmed': True})
                self.assertEqual(reset.status_code, 200, reset.text)
                check_pending(0)
                if field == 'menge':
                    payload['document']['posten'][0]['menge'] = '3'
                else:
                    payload['document'][field] = 'Geänderter Betreff' if field == 'betreff' else 'neu@example.org'
                version = save(reset.json()['version'])
                check_pending(1)
                version = save(version)
                check_pending(1)

    def test_return_to_draft_restarts_all_approvals_even_for_a_text_change(self):
        from workflows.notification_dispatch import open_tasks
        id, payload = self.distributed_invoice()
        self.approve_distribution(id)
        owner, leader = self.headers(), self.headers('admin', [])
        url = f'/api/v1/workflows/invoice/{id}'
        preview = self.prepare(id, today())
        version = preview['expected_invoice_version']
        reset = {'expected_invoice_version': version, 'confirmed': True}
        self.assertEqual(self.client.post(url + '/return-to-draft', headers=owner,
                                         json=reset | {'confirmed': False}).status_code, 422)
        self.assertEqual(self.client.post(url + '/return-to-draft', headers=self.headers('outsider'), json=reset).status_code, 403)
        result = self.client.post(url + '/return-to-draft', headers=owner, json=reset)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.post(url + '/return-to-draft', headers=owner, json=reset).status_code, 409)
        self.assertFalse(self.client.get(url + '/actionrequired/', headers=owner).json()['action'])
        self.assertEqual(self.client.get(url + '/mail-draft', headers=leader).status_code, 409)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.status, InvoiceStatus.OUT_DRAFT_CREATED)
            self.assertFalse(any(s.completed for s in invoice.workflows))
            self.assertIsNone(invoice.budget_allocations[0].approved_by)
            self.assertIsNone(invoice.budget_allocations[0].lead_approved_by)
            self.assertIsNone(invoice.invoice_date)
            self.assertNotIn('finalized_on', invoice.dispatch_data)
            self.assertNotIn(id, [t.invoice.id for t in open_tasks(db)])
            self.assertEqual(db.query(AuditEvent).filter_by(entity_id=id, action='workflow.LEAD_APPROVAL').count(), 1)
            self.assertEqual(db.query(AuditEvent).filter_by(entity_id=id, action='invoice.returned_to_draft').count(), 1)
        payload['document']['betreff'] = 'Geänderter Betreff'
        changed = self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{id}',
            headers=owner | {'If-Match': str(result.json()['version'])}, json=payload)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(self.client.get(url + '/mail-draft', headers=owner).status_code, 409)
        self.approve_distribution(id)
        self.assertEqual(self.client.get(url + '/mail-draft', headers=leader).status_code, 200)

    def test_submitted_delivery_blocks_draft_reset_even_before_first_mail_attempt(self):
        self.enable_mailbox()
        headers = self.headers('treasurer')
        self._payload = self.prepare_generated_invoice()
        for manual in (True, False):
            id = self.create()
            url = f'/api/v1/workflows/invoice/{id}'
            self.prepare(id, today())
            sent = self.manual(id, today()) if manual else self.client.post(url + '/execute', headers=headers, json=self.command(id))
            self.assertEqual(sent.status_code, 200, sent.text)
            actions = self.client.get(url + '/actionrequired/', headers=headers).json()
            self.assertFalse(actions['return_to_draft'])
            self.assertNotIn('withdraw_queued', actions)
            command = {'expected_invoice_version': actions['invoice_version'], 'confirmed': True}
            self.assertEqual(self.client.post(url + '/return-to-draft', headers=headers, json=command).status_code, 409)
            if manual:
                continue
            self.assertEqual(self.client.post(url + '/return-to-draft', headers=headers,
                json={**command, 'withdraw_queued': True}).status_code, 422)
            with fixture.database.SessionLocal() as db:
                row = db.query(MailOutbox).filter_by(invoice_id=id).one()
                self.assertEqual((row.state, row.attempt_count), ('queued', 0))
                self.assertTrue(db.query(Workflows).filter_by(invoice_id=id, step_id='SENT2CUSTOMER').one().completed)
            for state in ['sending', 'uncertain', 'sent', 'queued', 'failed']:
                with fixture.database.SessionLocal() as db:
                    row = db.query(MailOutbox).filter_by(invoice_id=id).one()
                    row.state, row.attempt_count = state, 1
                    db.commit()
                self.assertEqual(self.client.post(url + '/return-to-draft', headers=headers, json=command).status_code, 409)

    def test_offline_delivery_cannot_skip_budget_approval(self):
        id = self.create(budget_distribution=[{'position': '1', 'description': 'Sanitätsdienst', 'amount': '119.00',
            'shares': [{'budget_id': 1, 'amount': '119.00'}]}])
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers('treasurer')).json()
        first = steps[0]
        command = {'expected_invoice_version': first['invoice_version'], 'expected_step_id': first['step_id'],
                   'expected_step_position': first['step_position']}
        self.assertEqual(first['step_id'], 'BUDGET_ALLOCATION_APPROVAL')
        self.assertEqual(self.client.post(f'/api/v1/workflows/invoice/{id}/prepare-delivery', headers=self.headers('treasurer'), json=command).status_code, 409)
        self.assertEqual(self.manual(id, date(2026, 11, 15), command).status_code, 422)
        with fixture.database.SessionLocal() as db:
            self.assertIsNone(db.get(Invoice, id).dispatch_data.get('finalized_on'))
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=id).first().completed)

    def test_failed_finalization_keeps_the_approved_draft_and_versions(self):
        from fastapi import HTTPException
        id = self.create()
        command = self.command(id)
        with fixture.database.SessionLocal() as db:
            original = db.get(Invoice, id).xml_blob
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=HTTPException(503, 'Dokumentdienst ausgelastet')):
            result = self.client.post(f'/api/v1/workflows/invoice/{id}/prepare-delivery', headers=self.headers('treasurer'), json=command)
        self.assertEqual(result.status_code, 503)
        with fixture.database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.xml_blob, original)
            self.assertEqual(invoice.version, command['expected_invoice_version'])
            self.assertIsNone(invoice.invoice_date)
            self.assertIsNone(invoice.due_date)

    def test_dispatch_day_uses_german_calendar_dates_at_utc_midnight_and_summer_time(self):
        from core.outgoing_dispatch import dispatch_day
        from datetime import datetime
        for now, expected in [(datetime(2026, 11, 15, 23, 30), date(2026, 11, 16)),
                              (datetime(2026, 7, 15, 22, 30), date(2026, 7, 16))]:
            with patch('core.outgoing_dispatch.utcnow', return_value=now):
                self.assertEqual(dispatch_day(), expected)
