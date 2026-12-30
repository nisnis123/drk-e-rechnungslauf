"""Credit, payment and settlement regressions through the authenticated endpoints."""
from datetime import datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations

import database
import test_incoming_cancellation as incoming
import test_outgoing_cancellation as outgoing_fixtures
from app.mail_worker import accepted
from core.budget_income import budget_income_totals
from core.config import settings
from core.invoice_document import InvoiceDocument
from core.invoice_balance import today
from models.audit import BudgetEntry
from models.invoice import Invoice, InvoiceStatus
from models.invoice_correction import InvoiceSettlement
from models.mail_outbox import MailOutbox
from models.workflows import Workflows
from tests.invoice_samples import mock_generated


class InvoiceCorrectionTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(outgoing_fixtures.OutgoingCancellationTests.setUpClass.__func__)
    tearDownClass = classmethod(outgoing_fixtures.OutgoingCancellationTests.tearDownClass.__func__)
    setUp = outgoing_fixtures.OutgoingCancellationTests.setUp
    headers = outgoing_fixtures.OutgoingCancellationTests.headers
    make_invoice = outgoing_fixtures.OutgoingCancellationTests.make_invoice
    outgoing = outgoing_fixtures.OutgoingCancellationTests.outgoing
    version = outgoing_fixtures.OutgoingCancellationTests.version
    execute = outgoing_fixtures.OutgoingCancellationTests.execute
    actions = outgoing_fixtures.OutgoingCancellationTests.actions
    cancel = outgoing_fixtures.OutgoingCancellationTests.cancel
    original = incoming.IncomingCancellationTests.original
    receive = incoming.IncomingCancellationTests.receive
    read = incoming.IncomingCancellationTests.read
    remaining = incoming.IncomingCancellationTests.remaining

    def base(self, invoice_id):
        return f'/api/v1/invoice-corrections/invoice/{invoice_id}'

    def get_balance(self, invoice_id):
        response = self.client.get(self.base(invoice_id), headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['balance']

    def budget_journal(self, budget_id=1):
        response = self.client.get(f'/api/v1/budgets/{budget_id}/journal', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def request_credit(self, invoice_id, username='member', **kwargs):
        command = dict(expected_invoice_version=self.version(invoice_id), reservation=str(uuid4()),
                       position='1', quantity='1.25', reason='Retoure')
        command.update(kwargs)
        if 'positions' in command or command.get('kind') == 'storno':
            command.pop('position')
            command.pop('quantity')
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            return self.client.post(self.base(invoice_id) + '/draft', headers=self.headers(username), json=command)

    def dispatch_credit(self, invoice_id, draft, method='email', username='member', **kwargs):
        return self.client.post(self.base(invoice_id) + f'/credit/{draft["id"]}/dispatch', headers=self.headers(username),
            json=dict(expected_invoice_version=draft['expected_invoice_version'], method=method, **kwargs))

    def test_multi_position_credit_uses_cash_received_and_allows_internal_abort(self):
        source = outgoing_fixtures.invoice_data()['posten'][0]
        invoice_id = self.outgoing(posten=[
            {**source, 'menge': '2', 'einzelpreis_netto': '50'},
            {**source, 'positionsnummer': '2', 'menge': '1', 'einzelpreis_netto': '80'},
            {**source, 'positionsnummer': '3', 'menge': '1', 'einzelpreis_netto': '50'},
        ])
        self.assertEqual(self.settle(invoice_id, 'payment', '80.00', username='member').status_code, 403)
        self.assertEqual(self.settle(invoice_id, 'payment', '80.00').status_code, 200)
        first = self.request_credit(invoice_id, quantity='0.5')
        self.assertEqual(first.status_code, 200, first.text)
        sent = self.dispatch_credit(invoice_id, first.json(), method='manual', evidence='Geprüften Beleg übergeben.')
        self.assertEqual(sent.status_code, 200, sent.text)

        selected = [{'position': '1', 'quantity': '0.5'}, {'position': '2', 'quantity': '0.5'}]
        self.assertEqual(self.request_credit(invoice_id, positions=[selected[0], selected[0]]).status_code, 422)
        draft = self.request_credit(invoice_id, positions=selected, intro='Guten Tag,\n\nanbei Ihre Teilgutschrift.')
        self.assertEqual(draft.status_code, 200, draft.text)
        data = draft.json()
        self.assertEqual(Decimal(data['amount']), Decimal('77.35'))
        self.assertEqual(Decimal(data['residual']), Decimal('86.60'))
        self.assertIn('86,60 EUR', data['mail']['body'])
        draft_pdf = self.client.get(self.base(invoice_id) + f"/credit/{data['id']}/xml", headers=self.headers())
        self.assertEqual(draft_pdf.status_code, 200)
        self.assertIn('Noch zu zahlen: 86.60 EUR', draft_pdf.text)
        self.assertIn('Erfasste Zahlungen: -80.00 EUR', draft_pdf.text)
        self.assertIn('anbei Ihre Teilgutschrift.', draft_pdf.text)
        self.assertEqual(draft_pdf.text.count('<cac:CreditNoteLine>'), 2)

        sent = self.dispatch_credit(invoice_id, data, mail={'subject': 'Ihre korrigierte Abrechnung', 'body': 'Guten Tag, anbei der geprüfte Beleg.'})
        self.assertEqual(sent.status_code, 200, sent.text)
        pending = self.client.get(self.base(invoice_id), headers=self.headers()).json()
        self.assertEqual(len([event for event in pending['timeline'] if event['kind'] == 'credit']), 1)
        self.assertEqual(pending['events'], [])
        self.assertEqual(pending['timeline'][1]['kind'], 'payment')
        self.assertFalse(self.actions(invoice_id, username='member')['cancel'])
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='CREDIT').one()
            message = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual(message['Subject'], 'Ihre korrigierte Abrechnung')
            self.assertIn('anbei der geprüfte Beleg.', message.get_body().get_content())
            mail.state, mail.sent_at = 'sent', datetime(2026, 12, 1)
            accepted(db, mail)
            db.commit()
        self.assertTrue(self.actions(invoice_id, username='member')['cancel'])
        self.assertFalse(self.actions(invoice_id, username='member')['cancellation_available'])
        self.assertEqual(Decimal(self.get_balance(invoice_id)['outstanding']), Decimal('86.60'))
        issued = self.client.get(self.base(invoice_id), headers=self.headers()).json()
        self.assertEqual(len([event for event in issued['timeline'] if event['kind'] == 'credit']), 2)
        aborted = self.cancel(invoice_id)
        self.assertEqual(aborted.status_code, 200, aborted.text)
        with database.SessionLocal() as db:
            from models.budget import Budget
            self.assertEqual(db.get(Budget, 1).outgoing_amount, Decimal(0))
            self.assertEqual(db.get(Invoice, invoice_id).cash_paid_amount, Decimal('80.00'))

    def test_partial_credit_updates_balance_only_after_delivery_and_withdraws_stale_reminder(self):
        invoice_id = self.outgoing()
        with database.SessionLocal() as db:
            original = db.get(Invoice, invoice_id)
            original_bytes = original.file_blob, original.xml_blob
            db.add(MailOutbox(invoice_id=invoice_id, purpose='REMINDER_1_SENT', state='queued',
                sender='billing@example.org', recipients=['recipient@example.org'], message=b'old reminder'))
            step = db.query(Workflows).filter_by(invoice_id=invoice_id, step_id='REMINDER_1_SENT').one()
            step.completed, step.completed_by = True, 2
            db.commit()
        response = self.request_credit(invoice_id)
        self.assertEqual(response.status_code, 200, response.text)
        draft = response.json()
        self.assertEqual(Decimal(draft['amount']), Decimal('59.50'))
        self.assertTrue(draft['file_name'].startswith('Teilgutschrift_'))
        self.assertEqual(draft['attachments'], [draft['xml_name']])
        response = self.dispatch_credit(invoice_id, draft)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['state'], 'queued')
        pending = self.get_balance(invoice_id)
        self.assertTrue(pending['correction_pending'])
        self.assertEqual(Decimal(pending['outstanding']), Decimal('119'))
        self.assertEqual(self.budget_journal()['open_income_total'], 119.0)
        detail_url = f'/api/v1/invoices/{invoice_id}'
        self.assertIsNone(self.client.get(detail_url, headers=self.headers()).json()['current_amounts'])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='REMINDER_1_SENT').one().state, 'cancelled')
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=invoice_id, step_id='REMINDER_1_SENT').one().completed)
            mail = db.query(MailOutbox).filter_by(invoice_id=invoice_id, purpose='CREDIT').one()
            from core.invoice_attachments import sent_files
            self.assertEqual(sent_files(mail), [draft['xml_name']])
            mail.state, mail.sent_at = 'sent', datetime(2026, 12, 1)
            accepted(db, mail)
            accepted(db, mail)
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=invoice_id, reason='invoice.customer_credit').count(), 1)
            original = db.get(Invoice, invoice_id)
            self.assertEqual((original.file_blob, original.xml_blob), original_bytes)
            db.commit()
        state = self.get_balance(invoice_id)
        self.assertFalse(state['correction_pending'])
        self.assertEqual(Decimal(state['outstanding']), Decimal('59.50'))
        details = self.client.get(detail_url, headers=self.headers()).json()
        self.assertEqual(details['amount'], 119.0)
        self.assertEqual(details['current_amounts'], {'gross': 59.5, 'outstanding': 59.5, 'refundable': 0.0})
        journal = self.budget_journal()
        self.assertEqual(journal['open_income_total'], 59.5)
        booked = next(row for row in journal['items'] if row['id'] == invoice_id)
        self.assertEqual((booked['amount'], booked['income_reduction'], booked['income_outstanding']), (59.5, 59.5, 59.5))
        overview = self.client.get('/api/v1/dashboard/budgets/overview?filter_specific_org_unit_id=1', headers=self.headers('treasurer')).json()
        self.assertEqual(next(row for row in overview if row['id'] == 1)['outstanding_income_amount'], 59.5)
        listed = self.client.get('/api/v1/invoices', headers=self.headers(), params={
            'is_outgoing': True, 'search': details['invoice_number'], 'max_amount': '59.50'}).json()['items']
        self.assertEqual(listed[0]['current_amounts'], details['current_amounts'])
        correction = self.client.get(self.base(invoice_id), headers=self.headers()).json()
        self.assertEqual(correction['budget_adjustments'], [{'budget_id': 1, 'reduction': '59.50', 'gross': '59.50'}])
        self.assertEqual(correction['credits'][0]['positions']['groups'][0]['positions'][0]['quantity'], '1.25')
        pdf = self.client.get(self.base(invoice_id) + f"/credit/{draft['id']}/pdf", headers=self.headers())
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        settlements = self.client.get('/api/v1/invoice-corrections/settlements', headers=self.headers('treasurer')).json()
        self.assertNotIn(invoice_id, [item['id'] for item in settlements['items']])
        self.assertEqual(self.dispatch_credit(invoice_id, draft).status_code, 409)
        # Each issued credit remains a separate document, even in single-file mode.
        with database.SessionLocal() as db:
            from core.invoice_attachments import workflow_documents, attachment_options, attach_documents
            from workflows.mail import Mail
            invoice = db.get(Invoice, invoice_id)
            docs = workflow_documents(db, invoice, 'REMINDER_1_SENT')
            self.assertEqual(len(docs), 2)
            for extra in (False, True):
                mail = Mail('Erinnerung', text_body='Test')
                attach_documents(mail, docs, extra)
                expected = [invoice.xml_name, draft['xml_name']]
                if extra:
                    expected += [invoice.file_name, draft['file_name']]
                self.assertEqual([name for name, _ in mail.attachments], expected)
                self.assertEqual(attachment_options(docs, extra)['attachments'], expected)

    def partial_supplier_credit(self, doc, number, quantity):
        data = doc.model_dump(mode='json')
        data.update(rechnungsnummer=number, dokumenttyp='381', bezugsrechnung=doc.rechnungsnummer,
                    bezugsrechnungsdatum=doc.rechnungsdatum, posten=[data['posten'][0] | {'menge': quantity}],
                    korrekturart='teilgutschrift')
        return self.receive(incoming.checked_document(InvoiceDocument.model_validate(data)))

    def assign_supplier_credit(self, case_id, invoice_id):
        case = self.read(case_id)
        return self.client.post(f'/api/v1/incoming-cancellations/{case_id}/assign', headers=self.headers('treasurer'),
            json=dict(version=case['version'], original_invoice_id=invoice_id, expected_invoice_version=self.version(invoice_id),
                      kind='partial', confirmed_full=True, review_reason='Original und Retourenbeleg geprüft.'))

    def settle(self, invoice_id, kind, amount, *, version=None, username='treasurer',
               evidence='Kontoauszug oder schriftliche Verrechnung geprüft.', **kwargs):
        return self.client.post(self.base(invoice_id) + '/settle', headers=self.headers(username), json=dict(
            kind=kind, amount=amount, booking_date=today().isoformat(),
            expected_invoice_version=version if version is not None else self.version(invoice_id),
            evidence=evidence, **kwargs))

    def discounted_invoice(self):
        key = self.outgoing(rechnungsdatum='2026-12-16', faelligkeitsdatum='2027-01-15', skonto_prozent='2', skonto_tage=14)
        with database.SessionLocal() as db:
            row = db.get(Invoice, key)
            row.invoice_date = datetime(2026, 12, 16)
            row.discount_percentage, row.discount_days = Decimal('2'), 14
            row.payment_amount = row.amount
            db.commit()
        return key

    def test_discount_on_deadline_reports_only_received_cash_and_limits_later_refund(self):
        invoice_id = self.discounted_invoice()
        url = self.base(invoice_id)
        info = self.client.get(url, headers=self.headers('treasurer')).json()
        self.assertEqual(info['receipt_discount']['deadline'], '2026-12-30')
        self.assertEqual(info['receipt_discount']['amount'], '116.62')
        self.assertIsNone(self.client.get(url, headers=self.headers()).json()['receipt_discount'])
        payload = dict(kind='payment', amount='116.62', booking_date='2026-12-30',
                       expected_invoice_version=self.version(invoice_id), close_with='discount')
        response = self.client.post(url + '/settle', headers=self.headers('treasurer'), json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.post(url + '/settle', headers=self.headers('treasurer'), json=payload).status_code, 409)
        result = response.json()['balance']
        self.assertEqual(Decimal(result['discount']), Decimal('2.38'))
        self.assertEqual(Decimal(result['outstanding']), 0)
        self.assertEqual(Decimal(result['refundable']), 0)
        with database.SessionLocal() as db:
            from models.budget import Budget
            row = db.get(Invoice, invoice_id)
            self.assertTrue(row.is_paid and row.is_archived)
            self.assertEqual(row.payment_date.isoformat(), '2026-12-30')
            self.assertEqual(row.amount, Decimal('119.00'))
            self.assertEqual(row.cash_paid_amount, Decimal('116.62'))
            self.assertEqual(db.get(Budget, 1).outgoing_amount, Decimal('116.62'))
        journal = self.budget_journal()
        self.assertEqual(journal['paid_income_total'], 116.62)
        self.assertEqual(journal['open_income_total'], 0)
        entry = next(item for item in journal['items'] if item['id'] == invoice_id)
        self.assertEqual((entry['income_received'], entry['income_reduction']), (116.62, 2.38))
        credit = self.request_credit(invoice_id, kind='storno', username='treasurer')
        self.assertEqual(credit.status_code, 200, credit.text)
        self.assertEqual(Decimal(credit.json()['approval_amount']), Decimal('116.62'))

    def test_late_discount_needs_explicit_goodwill_and_reason(self):
        key = self.discounted_invoice()
        with database.SessionLocal() as db:
            db.add(MailOutbox(invoice_id=key, purpose='REMINDER_1_SENT', state='queued',
                sender='billing@example.org', recipients=['recipient@example.org'], message=b'Synthetic reminder'))
            db.commit()
        for kwargs in [dict(close_with='discount'), dict(close_with='goodwill', evidence=''),
                       dict(close_with='goodwill', confirm_overpayment=True)]:
            self.assertEqual(self.settle(key, 'payment', '116.62', **kwargs).status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '68.99', close_with='goodwill').status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '116.62', close_with='goodwill', username='member').status_code, 403)
        self.assertEqual(Decimal(self.get_balance(key)['paid']), 0)
        response = self.settle(key, 'payment', '116.62', close_with='goodwill', evidence='Nur einen Tag verspätet.')
        self.assertEqual(response.status_code, 200, response.text)
        value = self.get_balance(key)
        self.assertEqual((Decimal(value['goodwill']), Decimal(value['discount']), Decimal(value['outstanding'])),
                         (Decimal('2.38'), 0, 0))
        self.assertEqual(self.budget_journal()['paid_income_total'], 116.62)
        with database.SessionLocal() as db:
            self.assertTrue(db.get(Invoice, key).is_paid)
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=key, purpose='REMINDER_1_SENT').one().state, 'cancelled')
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=key, kind='goodwill').one().evidence,
                             'Nur einen Tag verspätet.')
        self.assertFalse(self.actions(key, username='treasurer')['action'])

    def test_remainder_can_stay_open_or_be_waived_without_second_payment(self):
        key = self.discounted_invoice()
        entry = self.settle(key, 'payment', '116.62')
        self.assertEqual(entry.status_code, 200, entry.text)
        self.assertEqual(Decimal(self.get_balance(key)['outstanding']), Decimal('2.38'))
        self.assertEqual(self.budget_journal()['open_income_total'], 2.38)
        self.assertEqual(self.settle(key, 'remainder', '2.38', close_with='discount').status_code, 422)
        self.assertEqual(self.settle(key, 'remainder', '2.37', close_with='goodwill').status_code, 422)
        closed = self.settle(key, 'remainder', '2.38', close_with='goodwill', evidence='Kulanz wegen Banklaufzeit.')
        self.assertEqual(closed.status_code, 200, closed.text)
        self.assertEqual(Decimal(closed.json()['balance']['paid']), Decimal('116.62'))
        self.assertEqual(self.budget_journal()['open_income_total'], 0)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=key, kind='payment').count(), 1)
        regular = self.outgoing()
        self.assertEqual(self.settle(regular, 'payment', '116.62', close_with='discount').status_code, 422)

    def decide(self, key, decision, actor='admin', version=None, **extra):
        return self.client.post(self.base(key) + '/waiver', headers=self.headers(actor), json=dict(
            decision=decision, expected_invoice_version=version or self.version(key), **extra))

    def test_payment_and_direct_waiver_timeline_names_recording_times_and_partial_action(self):
        key = self.outgoing()
        def info(user='treasurer'):
            response = self.client.get(self.base(key), headers=self.headers(user))
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        self.assertIsNone(info()['remainder_action'])
        recorded = datetime(2026, 12, 31, 10, 15, 16)
        with patch('core.invoice_balance.utcnow', return_value=recorded):
            result = self.client.post(self.base(key) + '/settle', headers=self.headers('treasurer'), json=dict(
                expected_invoice_version=self.version(key), kind='payment', amount='68.99', booking_date='2026-12-29',
                evidence='Private Bankreferenz'))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(info()['remainder_action'], 'request_waiver')
        visible = info('member')
        self.assertIsNone(visible['remainder_action'])
        self.assertEqual(visible['events'], [])
        self.assertNotIn('Private Bankreferenz', str(visible))
        payment = visible['timeline'][0]
        self.assertEqual(payment['actor_name'], 'Test treasurer (treasurer)')
        self.assertEqual(payment['date'], '2026-12-29')
        self.assertEqual(payment['recorded_at'], recorded.isoformat())
        self.assertEqual(self.settle(key, 'payment', '0.01').status_code, 200)
        self.assertEqual(info()['remainder_action'], 'goodwill')
        reason = 'Differenz nach Rücksprache erlassen.'
        self.assertEqual(self.settle(key, 'remainder', '50', close_with='goodwill', evidence=reason).status_code, 200)
        closed = info()
        self.assertIsNone(closed['remainder_action'])
        waiver = next(row for row in closed['timeline'] if row['kind'] == 'goodwill')
        self.assertEqual(waiver['waiver_reason'], reason)
        self.assertNotIn('Private Bankreferenz', str(closed['timeline']))
        self.assertNotIn(reason, str(info('member')))
        self.assertEqual(waiver['actor_name'], 'Test treasurer (treasurer)')
        self.assertNotIn('decisions', waiver)
        self.assertTrue(waiver['recorded_at'])

    def test_remaining_timely_discount_uses_last_payment_date_for_menu(self):
        key = self.discounted_invoice()
        result = self.client.post(self.base(key) + '/settle', headers=self.headers('treasurer'), json=dict(
            expected_invoice_version=self.version(key), kind='payment', amount='116.62', booking_date='2026-12-30'))
        self.assertEqual(result.status_code, 200, result.text)
        info = self.client.get(self.base(key), headers=self.headers('treasurer')).json()
        self.assertEqual(info['remainder_action'], 'discount')

    def test_general_waiver_exact_limit_after_partial_payment(self):
        key = self.outgoing()
        self.assertEqual(self.settle(key, 'remainder', '119', close_with='goodwill').status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '69', close_with='request_waiver').status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '69', close_with='goodwill', evidence='kurz').status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '69').status_code, 200)
        response = self.settle(key, 'remainder', '50', close_with='goodwill')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(Decimal(response.json()['balance']['goodwill']), 50)
        self.assertEqual(self.budget_journal()['paid_income_total'], 69)
        self.assertEqual(self.budget_journal()['open_income_total'], 0)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=key, kind='payment').count(), 1)

    def test_above_limit_requires_leadership_keeps_cash_and_suspends_reminders(self):
        key = self.outgoing()
        self.assertEqual(self.settle(key, 'payment', '68.99', close_with='goodwill').status_code, 422)
        result = self.settle(key, 'payment', '68.99', close_with='request_waiver')
        self.assertEqual(result.status_code, 200, result.text)
        current = self.version(key)
        self.assertEqual(Decimal(self.get_balance(key)['outstanding']), Decimal('50.01'))
        self.assertEqual(self.budget_journal()['open_income_total'], 50.01)
        self.assertEqual(self.budget_journal()['paid_income_total'], 68.99)
        self.assertEqual(self.decide(key, 'approve', 'member').status_code, 403)
        self.assertEqual(self.decide(key, 'approve', 'treasurer').status_code, 403)
        self.assertFalse(self.actions(key, username='treasurer')['action'])
        self.assertEqual(self.settle(key, 'remainder', '50.01', close_with='request_waiver').status_code, 409)
        info = self.client.get(self.base(key), headers=self.headers('admin')).json()
        self.assertTrue(info['waiver_request']['can_review'])
        self.assertEqual(info['waiver_request']['decisions'][0]['actor_name'], 'Test treasurer (treasurer)')
        self.assertIsNone(self.client.get(self.base(key), headers=self.headers('treasurer')).json()['remainder_action'])
        tasks = self.client.get('/api/v1/workspace?task_filter=approval', headers=self.headers('admin')).json()
        self.assertIn(key, [item['id'] for item in tasks['tasks']['items']])
        with database.SessionLocal() as db:
            from workflows.notification_dispatch import open_tasks
            self.assertEqual(next(t.step.step_id for t in open_tasks(db) if t.invoice.id == key), 'WAIVER_APPROVAL')
        approved = self.decide(key, 'approve')
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(self.decide(key, 'approve', version=current).status_code, 409)
        public = self.client.get(self.base(key), headers=self.headers('member')).json()
        waiver = next(row for row in public['timeline'] if row['kind'] == 'goodwill')
        self.assertEqual(waiver['actor_name'], 'Test admin (admin)')
        self.assertEqual([(row['action'], row['actor_name']) for row in waiver['decisions']],
                         [('requested', 'Test treasurer (treasurer)'), ('approved', 'Test admin (admin)')])
        self.assertTrue(all(row['recorded_at'] for row in waiver['decisions']))
        self.assertNotIn('Kontoauszug', str(public))
        internal = self.client.get(self.base(key), headers=self.headers('treasurer')).json()['timeline']
        self.assertEqual([row.get('waiver_reason') for row in internal if row['kind'] == 'goodwill'],
                         [info['waiver_request']['reason']])
        self.assertNotIn('waiver_reason', next(row for row in internal if row['kind'] == 'payment'))
        balance = approved.json()['balance']
        self.assertEqual(Decimal(balance['paid']), Decimal('68.99'))
        self.assertEqual(Decimal(balance['goodwill']), Decimal('50.01'))
        self.assertEqual(Decimal(balance['outstanding']), 0)
        self.assertEqual(self.budget_journal()['open_income_total'], 0)
        self.assertEqual(self.budget_journal()['paid_income_total'], 68.99)

    def test_waiver_requires_another_active_leader_and_fresh_responsibility(self):
        from models.user_org_unit import UserOrgUnit
        key = self.outgoing()
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=2, org_unit_id=3, responsible=True))
            db.commit()
        self.assertEqual(self.settle(key, 'payment', '1', close_with='request_waiver').status_code, 200)
        self.assertEqual(self.decide(key, 'approve', 'treasurer').status_code, 403)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=3, org_unit_id=3).one().responsible = False
            db.commit()
        self.assertEqual(self.decide(key, 'approve', 'admin').status_code, 403)
        self.assertEqual(self.decide(key, 'withdraw', 'treasurer').status_code, 200)
        self.assertEqual(self.settle(key, 'remainder', '118', close_with='request_waiver').status_code, 422)
        self.assertEqual(Decimal(self.get_balance(key)['outstanding']), 118)

    def test_optional_rejection_comment_survives_new_request_and_payment_without_mixing_reasons(self):
        key = self.outgoing()

        def rejections(user='treasurer'):
            response = self.client.get(self.base(key), headers=self.headers(user))
            self.assertEqual(response.status_code, 200, response.text)
            return [row for row in response.json()['timeline'] if row['kind'] == 'waiver_rejected']

        reason = 'Bitte die vereinbarte Rate weiter einfordern.'
        self.assertEqual(self.settle(key, 'payment', '60', close_with='request_waiver',
                                     evidence='Erster Kulanzantrag').status_code, 200)
        version = self.version(key)
        self.assertEqual(self.decide(key, 'reject', 'member', reason=reason).status_code, 403)
        self.assertEqual(self.decide(key, 'reject', reason='x' * 1001).status_code, 422)
        self.assertEqual(self.decide(key, 'reject', version=version, reason='  ' + reason + '  ').status_code, 200)
        self.assertEqual(self.decide(key, 'reject', version=version, reason='Ersetzen').status_code, 409)
        self.assertEqual(Decimal(self.get_balance(key)['outstanding']), 59)
        first, = rejections()
        self.assertEqual(first['waiver_reason'], 'Erster Kulanzantrag')
        self.assertEqual([row['action'] for row in first['decisions']], ['requested', 'rejected'])
        self.assertNotIn('rejection_reason', first['decisions'][0])
        self.assertEqual(first['decisions'][1]['rejection_reason'], reason)
        self.assertEqual(first['decisions'][1]['actor_name'], 'Test admin (admin)')
        self.assertEqual(rejections('admin'), [first])
        self.assertEqual(rejections('member'), [])
        for index, extra in enumerate([{}, {'reason': ''}, {'reason': '   '}, {'reason': None}], 1):
            proposal = f'Neuer Kulanzantrag {index}'
            self.assertEqual(self.settle(key, 'remainder', '59', close_with='request_waiver',
                                         evidence=proposal).status_code, 200)
            self.assertEqual(self.decide(key, 'reject', **extra).status_code, 200)
            latest = rejections()[-1]
            self.assertEqual(latest['waiver_reason'], proposal)
            self.assertNotIn('rejection_reason', latest['decisions'][-1])
        self.assertEqual(self.settle(key, 'payment', '59').status_code, 200)
        self.assertEqual(rejections()[0], first)
        self.assertEqual(len(rejections()), 5)
        self.assertEqual(Decimal(self.get_balance(key)['goodwill']), 0)
        self.assertEqual(Decimal(self.get_balance(key)['paid']), 119)

    def test_invalid_control_characters_cannot_enter_settlements_or_waiver_history(self):
        key = self.outgoing()
        version = self.version(key)
        self.assertEqual(self.settle(key, 'payment', '60', close_with='request_waiver',
                                    evidence='Verzicht\x00auf Restbetrag').status_code, 422)
        self.assertEqual(self.version(key), version)
        self.assertEqual(self.settle(key, 'payment', '60', close_with='request_waiver',
                                    evidence='Verzicht\nauf Restbetrag').status_code, 200)
        version = self.version(key)
        self.assertEqual(self.decide(key, 'reject', reason='Ablehnung\x00mit Grund').status_code, 422)
        self.assertEqual(self.version(key), version)
        self.assertEqual(self.decide(key, 'reject').status_code, 200)

    def test_history_protects_payment_notes_and_waiver_evidence_across_revisions(self):
        key = self.outgoing()
        path = f'/api/v1/invoices/{key}/history'
        bank = 'Interne Kontoreferenz TEST-987'
        proposal = 'Synthetische Kulanzbegründung'
        refusal = 'Synthetischer Ablehnungsgrund'
        self.assertEqual(self.settle(key, 'payment', '30', evidence=bank).status_code, 200)
        self.assertEqual(self.settle(key, 'remainder', '89', close_with='request_waiver',
                                     evidence=proposal).status_code, 200)
        self.assertEqual(self.decide(key, 'reject', reason=refusal).status_code, 200)
        # A later snapshot also contains the previous decision in the database.
        self.assertEqual(self.settle(key, 'payment', '89', evidence=bank).status_code, 200)
        for headers in (self.headers('member'), self.headers('outsider', ['secretary'])):
            response = self.client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            for entry in response.json()['items']:
                self.assertNotIn('waiver_request', entry['data'])
                self.assertNotIn('correction', entry['data'])
            for text in (bank, proposal, refusal):
                self.assertNotIn(text, str(response.json()))
        internal = self.client.get(path, headers=self.headers('treasurer')).json()['items']
        comments = [item['data'].get('action_comment') for item in internal]
        for text in (bank, proposal, refusal):
            self.assertIn(text, comments)
        leadership = self.client.get(self.base(key), headers=self.headers('admin')).json()
        self.assertIn(refusal, str(leadership))
        self.assertNotIn(bank, str(leadership))

    def test_history_does_not_repeat_waiver_reasons_in_balance_snapshots(self):
        key = self.outgoing()
        reason = 'Vertraulicher Kulanzverzicht'
        self.assertEqual(self.settle(key, 'payment', '99', close_with='goodwill', evidence=reason).status_code, 200)
        path = f'/api/v1/invoices/{key}/history'
        response = self.client.get(path, headers=self.headers('member'), params={'limit': 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['items'][0]['action'], 'invoice.balance_settled')
        self.assertNotIn(reason, str(response.json()))
        older = self.client.get(path, headers=self.headers('member'), params={'before': response.json()['next_before']})
        self.assertEqual(older.status_code, 200)
        self.assertNotIn(reason, str(older.json()))

    def test_rejection_withdrawal_and_new_payment_preserve_balance_and_invalidate_request(self):
        key = self.outgoing()
        self.assertEqual(self.settle(key, 'payment', '40').status_code, 200)
        for decision, actor in [('reject', 'admin'), ('withdraw', 'treasurer'), (None, None)]:
            result = self.settle(key, 'remainder', '79', close_with='request_waiver')
            self.assertEqual(result.status_code, 200, result.text)
            if decision:
                self.assertEqual(self.decide(key, decision, actor).status_code, 200)
                self.assertEqual(self.decide(key, 'approve').status_code, 409)
                self.assertEqual(Decimal(self.get_balance(key)['outstanding']), 79)
        self.assertEqual(self.settle(key, 'payment', '78').status_code, 200)
        self.assertEqual(self.decide(key, 'approve').status_code, 409)
        self.assertEqual(Decimal(self.get_balance(key)['outstanding']), 1)

    def test_waiver_cap_pinned_to_signed_process_includes_late_but_not_timely_discount(self):
        import time
        from processes import store
        from models.identity import UserIdentity
        old = self.outgoing()
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            store.save_draft(db, draft, {**draft.document, 'waiver_limit_eur': '0.00'}, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            db.commit()
        self.assertEqual(self.settle(old, 'payment', '69', close_with='goodwill').status_code, 200)
        key = self.discounted_invoice()
        self.assertEqual(self.settle(key, 'payment', '116.62', close_with='goodwill').status_code, 422)
        self.assertEqual(self.settle(key, 'payment', '116.62', close_with='request_waiver').status_code, 200)
        self.assertEqual(self.decide(key, 'approve').status_code, 200)
        key = self.discounted_invoice()
        payload = dict(kind='payment', amount='116.62', booking_date='2026-12-30',
                       expected_invoice_version=self.version(key), close_with='discount')
        result = self.client.post(self.base(key) + '/settle', headers=self.headers('treasurer'), json=payload)
        self.assertEqual(result.status_code, 200, result.text)

    def test_outgoing_payment_is_shown_as_paid_once_the_rest_is_received(self):
        invoice_id = self.outgoing()
        headers = self.headers('treasurer')
        path = f'/api/v1/invoices/{invoice_id}'
        paid_dashboard = '/api/v1/workspace?info_filter=paid'
        partial = self.settle(invoice_id, 'payment', '20.00')
        self.assertEqual(partial.status_code, 200, partial.text)
        current = self.client.get(path, headers=headers).json()
        self.assertFalse(current['is_paid'])
        self.assertFalse(current['is_archived'])
        self.assertEqual(current['current_amounts']['outstanding'], 99.0)
        dashboard = self.client.get(paid_dashboard, headers=headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        self.assertEqual(dashboard.json()['outgoing_info']['items'], [])
        rest = self.settle(invoice_id, 'payment', '99.00')
        self.assertEqual(rest.status_code, 200, rest.text)

        dashboard = self.client.get(paid_dashboard, headers=headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        self.assertEqual([(row['id'], row['info_status']) for row in dashboard.json()['outgoing_info']['items']],
                         [(invoice_id, 'paid')])
        response = self.client.get('/api/v1/invoices/', headers=headers, params={
            'is_outgoing': True, 'view': 'bezahlt', 'search': current['invoice_number'],
        })
        self.assertEqual(response.status_code, 200, response.text)
        paid = next(item for item in response.json()['items'] if item['id'] == invoice_id)
        self.assertEqual(paid['status'], 'PAID')
        self.assertTrue(paid['is_paid'])
        self.assertTrue(paid['is_archived'])
        self.assertEqual(paid['current_amounts']['outstanding'], 0.0)
        self.assertEqual(self.settle(invoice_id, 'payment', '1.00').status_code, 409)

    def test_outgoing_overpayment_requires_confirmation_and_remains_available_for_refund(self):
        invoice_id = self.outgoing()
        first = self.settle(invoice_id, 'payment', '20.00', evidence='A17')
        self.assertEqual(first.status_code, 200, first.text)
        version = self.version(invoice_id)
        unconfirmed = self.settle(invoice_id, 'payment', '109.00', evidence='')
        self.assertEqual(unconfirmed.status_code, 422, unconfirmed.text)
        self.assertEqual(self.version(invoice_id), version)
        self.assertEqual(Decimal(self.get_balance(invoice_id)['outstanding']), Decimal('99.00'))

        headers = self.headers('treasurer')
        confirmed = self.client.post(self.base(invoice_id) + '/settle', headers=headers, json=dict(
            kind='payment', amount='109.00', booking_date=today().isoformat(),
            expected_invoice_version=version, confirm_overpayment=True))
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        value = confirmed.json()['balance']
        self.assertEqual(Decimal(value['paid']), Decimal('129.00'))
        self.assertEqual(Decimal(value['outstanding']), Decimal(0))
        self.assertEqual(Decimal(value['refundable']), Decimal('10.00'))
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            self.assertEqual(invoice.status, InvoiceStatus.PAID)
            self.assertTrue(invoice.is_archived)
            self.assertEqual(budget_income_totals(db, [1])[1].paid, Decimal('119.00'))

        url = '/api/v1/invoice-corrections/settlements?direction=outgoing'
        self.assertIn(invoice_id, [item['id'] for item in self.client.get(url, headers=headers).json()['items']])
        self.assertEqual(self.settle(invoice_id, 'refund', '10.00', evidence='').status_code, 422)
        refunded = self.settle(invoice_id, 'refund', '10.00')
        self.assertEqual(refunded.status_code, 200, refunded.text)
        self.assertEqual(Decimal(refunded.json()['balance']['refundable']), Decimal(0))
        self.assertNotIn(invoice_id, [item['id'] for item in self.client.get(url, headers=headers).json()['items']])
        with database.SessionLocal() as db:
            self.assertEqual(budget_income_totals(db, [1])[1].paid, Decimal('119.00'))

    def test_supplier_credit_and_offset_only_release_budget_after_confirmed_settlement(self):
        source_id, doc = self.original(closed=True)
        target_id, _ = self.original()
        self.assertEqual(self.execute(target_id).status_code, 200)
        before = self.remaining()
        case_id = self.partial_supplier_credit(doc, 'GS-RETOURE', '1.25')
        response = self.assign_supplier_credit(case_id, source_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['kind'], 'partial')
        self.assertEqual(self.remaining(), before)
        self.assertEqual(Decimal(self.get_balance(source_id)['refundable']), Decimal('59.50'))
        response = self.client.get('/api/v1/invoice-corrections/settlements', headers=self.headers('treasurer'))
        self.assertIn(source_id, [item['id'] for item in response.json()['items']])
        response = self.settle(source_id, 'refund', '10.00', username='member')
        self.assertEqual(response.status_code, 403, response.text)
        version = self.version(source_id)
        response = self.settle(source_id, 'offset', '59.50', version=version, offset_invoice_id=target_id,
                               offset_invoice_version=self.version(target_id))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.remaining() - before, Decimal('59.50'))
        self.assertEqual(Decimal(self.get_balance(target_id)['outstanding']), Decimal('59.50'))
        self.assertEqual(Decimal(self.get_balance(target_id)['paid']), Decimal(0))
        self.assertEqual(Decimal(self.get_balance(source_id)['refundable']), Decimal(0))
        self.assertEqual(self.settle(source_id, 'refund', '59.50', version=version).status_code, 409)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(InvoiceSettlement).filter_by(invoice_id=source_id).count(), 1)

    def test_partial_payment_and_multiple_supplier_credits_preserve_original_amount(self):
        invoice_id, doc = self.original()
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        self.assertEqual(self.settle(invoice_id, 'payment', '107.10', evidence='').status_code, 422)
        self.assertEqual(self.settle(invoice_id, 'payment', '120.00', confirm_overpayment=True).status_code, 422)
        self.assertEqual(self.settle(invoice_id, 'payment', '107.10').status_code, 200)
        before = self.remaining()
        for number in ('GS-1', 'GS-2'):
            response = self.assign_supplier_credit(self.partial_supplier_credit(doc, number, '0.5'), invoice_id)
            self.assertEqual(response.status_code, 200, response.text)
        state = self.get_balance(invoice_id)
        self.assertEqual(Decimal(state['credit']), Decimal('47.60'))
        self.assertEqual(Decimal(state['refundable']), Decimal('35.70'))
        self.assertEqual(self.remaining() - before, Decimal('11.90'))
        response = self.settle(invoice_id, 'refund', '35.70')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.remaining() - before, Decimal('47.60'))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_id).amount, Decimal('119.00'))

    def test_customer_refund_is_recorded_separately_and_reduces_confirmed_cash(self):
        invoice_id = self.outgoing()
        response = self.request_credit(invoice_id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['mail']['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
        response = self.dispatch_credit(invoice_id, response.json(), method='manual', evidence='Geprüften Beleg über Kundenportal zugestellt.')
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, invoice_id)
            row.status, row.is_archived = InvoiceStatus.OUT_PROCESS_CLOSED, True
            db.commit()
        self.assertEqual(response.json()['state'], 'issued')
        self.assertEqual(Decimal(self.get_balance(invoice_id)['refundable']), Decimal('59.50'))
        with database.SessionLocal() as db:
            before = budget_income_totals(db, [1])[1].paid
        response = self.settle(invoice_id, 'refund', '59.50')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(Decimal(response.json()['balance']['paid']), Decimal('119'))
        self.assertEqual(Decimal(response.json()['balance']['refundable']), Decimal(0))
        with database.SessionLocal() as db:
            self.assertEqual(budget_income_totals(db, [1])[1].paid, before - Decimal('59.50'))

    def test_partial_credit_keeps_the_reviewed_introduction_after_default_changes(self):
        invoice_id = self.outgoing()
        old_intro = 'Bereits geprüfter Standardtext des Belegs.'
        with patch('core.outgoing_credit.default_intro', return_value=old_intro):
            preview = self.request_credit(invoice_id)
        self.assertEqual(preview.status_code, 200, preview.text)
        sent = self.dispatch_credit(invoice_id, preview.json(), method='manual',
                                    evidence='Geprüften Beleg übergeben.')
        self.assertEqual(sent.status_code, 200, sent.text)
        url = self.base(invoice_id) + f"/credit/{preview.json()['id']}/xml"
        self.assertIn(old_intro, self.client.get(url, headers=self.headers()).text)

    def pending_partial_refund(self, format_='xrechnung'):
        original_id = self.outgoing(format_=format_)
        paid = self.settle(original_id, 'payment', '119.00')
        self.assertEqual(paid.status_code, 200, paid.text)
        preview = self.request_credit(original_id, username='treasurer')
        self.assertEqual(preview.status_code, 200, preview.text)
        submitted = self.dispatch_credit(original_id, preview.json(), method='approval', username='treasurer')
        self.assertEqual(submitted.status_code, 200, submitted.text)
        return original_id, submitted.json()['refund_invoice_id']

    def test_revision_preserves_links_and_number_and_requires_fresh_unapproved_preview(self):
        from models.invoice_correction import OutgoingCredit
        original_id, refund_id = self.pending_partial_refund()
        headers = self.headers('treasurer')
        def editor(user):
            return self.client.get(self.base(refund_id), headers=self.headers(user)).json()['refund_edit']
        self.assertIsNone(editor('member'))
        data = editor('treasurer')
        self.assertEqual(data['reason'], 'Retoure')
        self.assertEqual(Decimal(data['selected'][0]['quantity']), Decimal('1.25'))
        url = self.base(original_id) + '/refund/' + refund_id
        command = dict(reservation=data['reservation'], expected_invoice_version=data['original_version'],
            expected_refund_version=self.version(refund_id), positions=[dict(position='1', quantity='1')],
            reason='Falsche Menge', intro='Guten Tag, hier ist Ihre Korrektur.')
        with database.SessionLocal() as db:
            row = db.get(Invoice, refund_id)
            number, first, process = row.invoice_number, row.file_blob, row.process_version_id
        self.assertEqual(self.client.post(url + '/preview', headers=self.headers(), json=command).status_code, 403)
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post(url + '/preview', headers=headers, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertEqual(preview['number'], number)
        self.assertEqual(Decimal(preview['approval_amount']), Decimal('47.60'))
        self.assertIn('47,60 EUR', preview['mail']['body'])
        save = command | {key: preview[key] for key in ('pdf_sha256', 'xml_sha256', 'mail')}
        self.assertEqual(self.client.put(url, headers=headers, json=save | {'intro': 'Ungeprüft'}).status_code, 409)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, refund_id).file_blob, first)
        response = self.client.put(url, headers=headers, json=save)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.put(url, headers=headers, json=save).status_code, 409)
        self.assertEqual(editor('treasurer')['reason'], 'Falsche Menge')
        with database.SessionLocal() as db:
            refund = db.get(Invoice, refund_id)
            credit = db.query(OutgoingCredit).filter_by(invoice_id=original_id).one()
            self.assertEqual((refund.invoice_number, refund.process_version_id), (number, process))
            self.assertEqual((refund.amount, credit.amount), (Decimal('47.60'), Decimal('47.60')))
            self.assertEqual((refund.file_blob, refund.xml_blob), (credit.file_blob, credit.xml_blob))
            self.assertNotEqual(refund.file_blob, first)
        self.assertEqual(self.execute(refund_id).status_code, 200)
        self.assertIsNone(editor('treasurer'))
        save.update(expected_invoice_version=self.version(original_id), expected_refund_version=self.version(refund_id))
        self.assertEqual(self.client.put(url, headers=headers, json=save).status_code, 409)
        response = self.client.post(f'/api/v1/self-billing/invoices/{refund_id}/delivery', headers=headers,
            json=dict(version=self.version(refund_id), method='manual', evidence='Im Portal zugestellt.'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.execute(refund_id, username='treasurer').status_code, 200)
        self.assertEqual(Decimal(self.get_balance(original_id)['credit']), Decimal('47.60'))

    def test_budget_owner_can_send_approved_refund_but_cannot_pay_it(self):
        from core.notification_recipients import Recipient
        from models.user_org_unit import UserOrgUnit
        from workflows.notification_dispatch import open_tasks, task_recipients
        original_id, refund_id = self.pending_partial_refund('zugferd')
        url = f'/api/v1/self-billing/invoices/{refund_id}/delivery'
        def send(username):
            return self.client.post(url, headers=self.headers(username), json={
                'version': self.version(refund_id), 'method': 'email'})

        with patch.object(settings, 'MAIL_ENABLED', True):
            self.assertEqual(send('member').status_code, 409)
            self.assertEqual(self.execute(refund_id).status_code, 200)
            with database.SessionLocal() as db:
                db.add(UserOrgUnit(user_id=4, org_unit_id=1, responsible=False))
                db.commit()
                people = [Recipient(1, 'owner@example.org', set(), {1}),
                          Recipient(2, 'cashier@example.org', {'treasurer'}, set()),
                          Recipient(4, 'reader@example.org', set(), {1})]
                task = next(t for t in open_tasks(db) if t.invoice.id == refund_id)
                self.assertEqual(task.step.action, 'Teilgutschrift versenden')
                self.assertEqual(task_recipients(db, task, people), people[:2])
            self.assertEqual(self.actions(refund_id)['current_step_action'], 'Teilgutschrift versenden')
            self.assertEqual(send('outsider').status_code, 403)
            for user in ['member', 'treasurer']:
                view = self.client.get(url, headers=self.headers(user)).json()
                self.assertTrue(view['can_email'], view)
                tasks = self.client.get('/api/v1/workspace', headers=self.headers(user)).json()['tasks']['items']
                self.assertEqual([row['category'] for row in tasks if row['id'] == refund_id], ['send'])
            self.assertEqual(self.execute(refund_id, username='treasurer').status_code, 403)
            response = send('member')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(send('treasurer').status_code, 409)
            self.assertEqual(self.execute(refund_id, username='treasurer').status_code, 409)
        with database.SessionLocal() as db:
            refund = db.get(Invoice, refund_id)
            mail = db.query(MailOutbox).filter_by(invoice_id=refund_id, purpose='SELF_BILLING').one()
            mime = BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual([(p.get_content_type(), p.get_payload(decode=True)) for p in mime.iter_attachments()],
                             [('application/pdf', refund.file_blob)])
            self.assertIn('recipient@example.org', mime['To'])
            mail.state, mail.sent_at = 'sent', datetime(2026, 12, 1)
            accepted(db, mail)
            db.commit()
            task = next(t for t in open_tasks(db) if t.invoice.id == refund_id)
            self.assertEqual(task.step.step_id, 'MARK_AS_PAID')
            self.assertEqual(task_recipients(db, task, people), [people[1]])
        self.assertEqual(self.execute(refund_id, username='member').status_code, 403)
        self.assertEqual(self.execute(refund_id, username='treasurer').status_code, 200)
        self.assertEqual(Decimal(self.get_balance(original_id)['refundable']), 0)
        journal = self.budget_journal()
        booked = next(item for item in journal['items'] if item['id'] == original_id)
        self.assertEqual((booked['income_received'], booked['income_reduction'], booked['income_refunded']),
                         (59.5, 59.5, 59.5))

    def test_paid_invoice_corrections_reduce_income_only_after_approved_payout(self):
        def overview():
            rows = self.client.get('/api/v1/dashboard/budgets/overview', headers=self.headers('treasurer')).json()
            return next(row for row in rows if row['id'] == 1)
        for kind, expected in [('partial', 59.50), ('storno', 119.00)]:
            with self.subTest(kind=kind):
                if kind == 'partial':
                    line = outgoing_fixtures.invoice_data()['posten'][0]
                    original_id = self.outgoing(posten=[line, {**line, 'positionsnummer': '2'}])
                else:
                    original_id = self.outgoing()
                with database.SessionLocal() as db:
                    original = db.get(Invoice, original_id)
                    if kind == 'partial':
                        from core.budget_distribution import replace
                        replace(db, original, [dict(position=str(key), description='Leistung', amount='119.00',
                            shares=[dict(budget_id=key, amount='119.00')]) for key in (1, 2)], 2, True)
                    original.status, original.is_archived = InvoiceStatus.OUT_PROCESS_CLOSED, True
                    db.commit()
                before_remaining = self.remaining()
                before_journal = self.budget_journal()
                before_overview = overview()
                self.assertEqual(before_overview['outgoing_amount'], before_journal['paid_income_total'])
                before_other_income = self.budget_journal(2)['paid_income_total']
                self.assertEqual(self.request_credit(original_id, kind=kind).status_code, 403)
                self.assertFalse(self.client.get(self.base(original_id), headers=self.headers()).json()['can_create_credit'])
                preview = self.request_credit(original_id, kind=kind, username='treasurer')
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(Decimal(preview.json()['approval_amount']), Decimal(str(expected)))
                self.assertTrue(preview.json()['mail']['body'].startswith('Sehr geehrte Damen und Herren,\n\n'))
                self.assertIn(f'{expected:.2f}'.replace('.', ',') + ' EUR', preview.json()['mail']['body'])
                self.assertEqual(self.dispatch_credit(original_id, preview.json(), username='treasurer').status_code, 409)
                submitted = self.dispatch_credit(original_id, preview.json(), method='approval', username='treasurer',
                    refund_iban='DE79000000001234567890', mail={'subject': 'Ihre Korrektur',
                        'body': 'Guten Tag, anbei Ihr Beleg.', 'include_additional_file': True})
                self.assertEqual(submitted.status_code, 200, submitted.text)
                self.assertEqual(submitted.json()['state'], 'review')
                refund_id = submitted.json()['refund_invoice_id']
                response = self.client.get('/api/v1/invoices/' + refund_id, headers=self.headers('treasurer'))
                self.assertEqual(response.status_code, 200, response.text)
                refund = response.json()
                self.assertFalse(refund['is_outgoing'])
                self.assertEqual(refund['amount'], expected)
                self.assertEqual(refund['refund_reference']['original_id'], original_id)
                self.assertEqual(self.remaining(), before_remaining)
                submitted_journal = self.budget_journal()
                self.assertNotIn(refund_id, {item['id'] for item in submitted_journal['items']})
                self.assertEqual(submitted_journal['open_expense_total'], before_journal['open_expense_total'])
                correction = self.client.get(self.base(original_id), headers=self.headers('treasurer')).json()
                self.assertEqual(correction['credits'][0]['refund_invoice_id'], refund_id)
                self.assertEqual(correction['timeline'][0]['id'], submitted.json()['id'])
                self.assertFalse(correction['can_create_credit'])
                self.assertEqual(Decimal(correction['balance']['credit']), Decimal(0))

                def deliver(method='manual'):
                    return self.client.post(f'/api/v1/self-billing/invoices/{refund_id}/delivery', headers=self.headers('treasurer'),
                        json={'version': self.version(refund_id), 'method': method,
                            'evidence': 'Dokument persönlich zugestellt.' if method == 'manual' else ''})

                self.assertEqual(deliver().status_code, 409)
                approved = self.execute(refund_id)
                self.assertEqual(approved.status_code, 200, approved.text)
                self.assertEqual(self.execute(refund_id, username='treasurer').status_code, 403)
                with patch.object(settings, 'MAIL_ENABLED', True):
                    delivered = deliver('email' if kind == 'storno' else 'manual')
                self.assertEqual(delivered.status_code, 200, delivered.text)
                if kind == 'storno':
                    self.assertEqual(delivered.json()['mail_state'], 'queued')
                    self.assertEqual(Decimal(self.get_balance(original_id)['credit']), Decimal(0))
                    with database.SessionLocal() as db:
                        mail = db.query(MailOutbox).filter_by(invoice_id=refund_id, purpose='SELF_BILLING').one()
                        mime = BytesParser(policy=policy.default).parsebytes(mail.message)
                        self.assertEqual(mime['Subject'], 'Ihre Korrektur')
                        self.assertEqual([p.get_content_type() for p in mime.iter_attachments()],
                                         ['application/xml', 'application/pdf'])
                        mail.state, mail.sent_at = 'sent', datetime(2026, 12, 1)
                        accepted(db, mail)
                        accepted(db, mail)
                        db.commit()
                self.assertEqual(Decimal(self.get_balance(original_id)['refundable']), Decimal(str(expected)))
                delivered_journal = self.budget_journal()
                issued = next(row for row in delivered_journal['items'] if row['id'] == original_id)
                self.assertEqual((issued['income_reduction'], issued['income_refunded']), (expected, 0))
                self.assertEqual(delivered_journal['paid_income_total'], before_journal['paid_income_total'])
                self.assertEqual(overview()['outgoing_amount'], before_overview['outgoing_amount'])
                self.assertEqual(self.settle(original_id, 'refund', str(expected)).status_code, 422)
                payout = self.execute(refund_id, username='treasurer')
                self.assertEqual(payout.status_code, 200, payout.text)
                self.assertEqual(Decimal(self.get_balance(original_id)['refundable']), Decimal(0))
                self.assertEqual(self.remaining(), before_remaining)
                paid_journal = self.budget_journal()
                self.assertEqual(paid_journal['paid_expense_total'], before_journal['paid_expense_total'])
                self.assertEqual(paid_journal['paid_income_total'], before_journal['paid_income_total'] - expected)
                paid_overview = overview()
                self.assertEqual(paid_overview['outgoing_amount'], paid_journal['paid_income_total'])
                for field in ('paid_expense_total', 'open_expense_total', 'remaining_amount'):
                    self.assertEqual(paid_overview[field], before_overview[field])
                self.assertEqual(self.budget_journal(2)['paid_income_total'], before_other_income)
                booked = next(row for row in paid_journal['items'] if row['id'] == original_id)
                self.assertEqual((booked['amount'], booked['income_refunded']), (119.0 - expected, expected))
                with database.SessionLocal() as db:
                    self.assertEqual(db.get(Invoice, original_id).status, InvoiceStatus.OUT_PROCESS_CLOSED)
                    self.assertEqual(db.get(Invoice, refund_id).status, InvoiceStatus.PAID)

    def test_migration_releases_only_existing_refund_reservations_once(self):
        from api.invoices import update_budget_remaining_amount

        original_id = self.outgoing()
        with database.SessionLocal() as db:
            db.get(Invoice, original_id).status = InvoiceStatus.OUT_PROCESS_CLOSED
            db.commit()
        draft = self.request_credit(original_id, username='treasurer')
        self.assertEqual(draft.status_code, 200, draft.text)
        submitted = self.dispatch_credit(original_id, draft.json(), method='approval', username='treasurer')
        self.assertEqual(submitted.status_code, 200, submitted.text)
        refund_id = submitted.json()['refund_invoice_id']
        before = self.remaining()
        with database.SessionLocal() as db:
            update_budget_remaining_amount(db, 1, Decimal('59.50'), refund_id)
            db.commit()
        self.assertEqual(self.remaining(), before - Decimal('59.50'))

        spec = spec_from_file_location('refund_budget_migration', Path(__file__).parents[1] / 'alembic/versions/0040_refunds_reduce_income.py')
        migration = module_from_spec(spec)
        spec.loader.exec_module(migration)
        for _ in range(2):
            with database.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
            self.assertEqual(self.remaining(), before)
        with database.SessionLocal() as db:
            released = db.query(BudgetEntry).filter_by(invoice_id=refund_id, reason='invoice.customer_refund_release').one()
            self.assertEqual(released.incoming_delta, Decimal('-59.50'))
