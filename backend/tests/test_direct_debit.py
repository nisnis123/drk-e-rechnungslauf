"""Synthetic direct-debit detection, corrected source data and treasury follow-ups."""
import json
import runpy
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import database
import test_api
from test_document_processing import ubl
from test_incoming_documents import worker_response
from core.einvoice_extract import extract_xml
from core.payment_detection import direct_debit_hint
from core.notification_recipients import Recipient
from models.invoice import Invoice, InvoiceStatus
from models.budget import Budget
from models.audit import AuditEvent
from models.notifications import NotificationEvent
from models.user_org_unit import UserOrgUnit
from workflows.notification_dispatch import open_tasks, task_recipients, actionable_assignments, task_assignments


def repair_discounts():
    repair = runpy.run_path(str(Path(__file__).parents[1] / 'alembic/versions/0046a_discount_payment_method.py'))['repair']
    with database.engine.begin() as conn:
        repair(conn)


class DetectionTests(unittest.TestCase):
    def test_expired_discount_also_takes_precedence_over_structured_debit_code(self):
        self.assertIsNone(direct_debit_hint({'zahlungsart_codes': ['59'], 'rechnungsdatum': '2020-01-01',
            'zahlungsbedingung_text': '#SKONTO#TAGE=14#PROZENT=2.00#'}))

    def test_codes_and_payment_announcement_with_dates_and_umlauts(self):
        for code in ['49', '59']:
            data = ubl(extra=f'<cac:PaymentMeans><cbc:PaymentMeansCode>{code}</cbc:PaymentMeansCode></cac:PaymentMeans>')
            self.assertTrue(direct_debit_hint(extract_xml(data)['metadaten']))
        for phrase in ['Der Rechnungsbetrag wird frühestens am 18.11.2026 von Ihrem Konto abgebucht.',
                       'Der Betrag wird am 18.11.2026 per SEPA-Lastschrift eingezogen.',
                       'Zahlungsart: SEPA-Lastschrift', 'Wir ziehen den Rechnungsbetrag von Ihrem Konto ein.']:
            self.assertTrue(direct_debit_hint({'zahlungsbedingung_text': phrase}), phrase)
        for phrase in ['Es erfolgt keine Lastschrift.', 'Der Betrag wird nicht abgebucht.',
                       'Gläubiger-ID und Mandatsreferenz sind vorhanden.', 'Sie können per Lastschrift zahlen.',
                       'Bitte überweisen Sie den Betrag.']:
            self.assertIsNone(direct_debit_hint({'zahlungsbedingung_text': phrase}), phrase)

    def test_cii_header_payment_code_is_extracted(self):
        xml = b'''<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
          xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100">
          <rsm:ExchangedDocument><ram:ID>SYNTHETIC</ram:ID></rsm:ExchangedDocument>
          <rsm:SupplyChainTradeTransaction><ram:ApplicableHeaderTradeSettlement>
          <ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>59</ram:TypeCode></ram:SpecifiedTradeSettlementPaymentMeans>
          </ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>'''
        metadata = extract_xml(xml)['metadaten']
        self.assertEqual(metadata['zahlungsart_codes'], ['59'])
        self.assertTrue(direct_debit_hint(metadata))


class DirectDebitTests(unittest.TestCase):
    PROCESS_POLICY = 3
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        self.enterContext(patch('core.incoming_documents.process_document', side_effect=worker_response))
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()
        self.data = ubl(extra='''<cac:AccountingSupplierParty><cac:Party><cac:PartyName><cbc:Name>Synthetic Supplier</cbc:Name></cac:PartyName></cac:Party></cac:AccountingSupplierParty>
          <cac:PaymentMeans><cbc:PaymentMeansCode>1</cbc:PaymentMeansCode><cac:PayeeFinancialAccount><cbc:ID>DE00ZZZ00000000000</cbc:ID></cac:PayeeFinancialAccount></cac:PaymentMeans>
          <cac:PaymentTerms><cbc:Note>Der Betrag wird am 18.11.2026 von Ihrem Konto abgebucht.</cbc:Note></cac:PaymentTerms>''')
        self.value = {'reviewed': True, 'invoice': {'invoice_number': 'SYNTHETIC', 'supplier_name': 'Synthetic Supplier',
            'amount': '119.00', 'currency': 'EUR', 'invoice_date': '2026-10-20', 'description': 'Synthetic test',
            'budget_id': 1, 'is_outgoing': False, 'iban': None, 'payment_method': 'direct_debit'}}

    def create(self, method='direct_debit'):
        value = {**self.value, 'invoice': {**self.value['invoice'], 'payment_method': method}}
        response = self.client.post('/api/v1/incoming-e-invoices/invoice', headers=self.headers(),
            files={'datei': ('synthetic.xml', self.data)}, data={'data': json.dumps(value)})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    def get(self, id):
        response = self.client.get(f'/api/v1/invoices/{id}', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def approve(self, id):
        step = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers()).json()[0]
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers(), json={
            'expected_invoice_version': self.get(id)['version'], 'expected_step_id': step['step_id'],
            'expected_step_position': step['step_position']})
        self.assertEqual(response.status_code, 200, response.text)

    def workspace(self):
        response = self.client.get('/api/v1/workspace', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def change(self, id, method, user='treasurer', version=None):
        return self.client.put(f'/api/v1/workflows/invoice/{id}/payment-method',
            headers={**self.headers(user), 'If-Match': str(version or self.get(id)['version'])},
            json={'payment_method': method})

    def target(self, id, user='treasurer'):
        response = self.client.get(f'/api/v1/workflows/invoice/{id}/actionrequired/', headers=self.headers(user))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['payment_method_target']

    def test_xml_discount_overrides_debit_announcement_and_prevents_api_bypass(self):
        self.data = self.data.replace(b'</cbc:Note>', b'\n#SKONTO#TAGE=14#PROZENT=2.00#</cbc:Note>')
        files = {'datei': ('synthetic.xml', self.data)}
        preview = self.client.post('/api/v1/incoming-e-invoices/preview', headers=self.headers(), files=files).json()
        self.assertIsNone(preview['direct_debit_hint'])
        self.assertTrue(preview['metadata']['skontostaffeln'])
        response = self.client.post('/api/v1/incoming-e-invoices/invoice', headers=self.headers(),
            files=files, data={'data': json.dumps(self.value)})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn('payment_method', response.json()['detail']['field_errors'])
        id = self.create('transfer')
        self.assertIsNone(self.target(id, 'member'))
        self.approve(id)
        self.assertIsNone(self.target(id))
        self.assertEqual(self.change(id, 'direct_debit').status_code, 409)
        self.assertEqual(self.get(id)['payment_method'], 'transfer')

    def test_current_reviewer_can_change_payment_before_approval(self):
        id = self.create('transfer')
        self.assertEqual(self.target(id, 'member'), 'direct_debit')
        response = self.change(id, 'direct_debit', 'member')
        self.assertEqual(response.status_code, 200, response.text)
        with database.SessionLocal() as db:
            self.assertFalse(db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info').count())
        self.approve(id)
        self.assertIsNone(self.target(id, 'member'))
        self.assertEqual(self.change(id, 'transfer', 'member').status_code, 403)
        self.assertEqual(self.change(id, 'transfer', 'outsider').status_code, 403)
        self.assertEqual(self.get(id)['payment_method'], 'direct_debit')

    def test_treasury_can_correct_after_approval_without_changing_original_or_budget(self):
        id = self.create()
        self.approve(id)
        version = self.get(id)['version']
        self.assertEqual(self.target(id), 'transfer')
        headers = self.headers('treasurer')
        headers.pop('If-Match')
        response = self.client.put(f'/api/v1/workflows/invoice/{id}/payment-method',
            headers=headers, json={'payment_method': 'transfer'})
        self.assertEqual(response.status_code, 428)
        with database.SessionLocal() as db:
            remaining = db.get(Budget, 1).remaining_amount
            revision = db.get(Invoice, id).budget_control_revision
        response = self.change(id, 'transfer', version=version)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['version'], version + 1)
        self.assertEqual(self.change(id, 'direct_debit', version=version).status_code, 409)
        self.assertEqual(self.change(id, 'transfer').status_code, 409)
        self.assertIn(id, [row['id'] for row in self.workspace()['tasks']['items']])
        self.assertNotIn(id, [row['id'] for row in self.workspace()['direct_debit_info']['items']])
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            self.assertEqual(invoice.xml_blob, self.data)
            self.assertEqual(invoice.budget_control_revision, revision)
            self.assertEqual(db.get(Budget, 1).remaining_amount, remaining)
            notice = db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info').one()
            self.assertIsNotNone(notice.processed_at)
            event = db.query(AuditEvent).filter_by(entity_id=id, action='payment.method_changed').one()
            self.assertEqual(event.actor_id, 2)
            treasury = Recipient(2, 'treasurer@example.org', {'treasurer'}, set())
            assigned = actionable_assignments(db, task_assignments(db, open_tasks(db), [treasury]))
            task = assigned[treasury.key][id]
            self.assertEqual(task.step.step_id, 'MARK_AS_PAID')
            self.assertIn('von Lastschrift auf Überweisung', task.detail(datetime(2026, 12, 31)))
        self.assertEqual(self.change(id, 'direct_debit').status_code, 200)
        self.assertNotIn(id, [row['id'] for row in self.workspace()['tasks']['items']])
        with database.SessionLocal() as db:
            notice = db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info', processed_at=None).one()
            self.assertIn('auf Lastschrift geändert', notice.detail)
            self.assertIn('Keine Überweisung', notice.detail)

    def test_only_open_unpaid_discounted_incoming_debits_are_migrated(self):
        terms = '#SKONTO#TAGE=14#PROZENT=2.00#'
        eligible = [{'payment_terms': terms}, {'discount_percentage': Decimal('2')},
                    {'document_data': {'manual_discount': [{'percent': '2.50', 'days': 7}, {'percent': '1.50', 'days': 14}]}}]
        protected = [{'payment_terms': 'Zahlung innerhalb von 14 Tagen'}, {'is_archived': True},
                     {'payment_method': 'transfer'}, {'is_self_billed': True}, {'is_outgoing': True},
                     {'payment_amount': 0},
                     {'cash_paid_amount': 1}, {'status': InvoiceStatus.PAID}, {'status': InvoiceStatus.REJECTED},
                     {'document_data': {'_customer_refund': {'credit_id': 'test'}}}]
        for field in ('bank_review', 'return_review'):
            if hasattr(Invoice, field):
                protected.append({field: {'review': True}})
        with database.SessionLocal() as db:
            ids = []
            for n, case in enumerate(eligible + protected):
                values = dict(invoice_number=f'SYN-DISCOUNT-{n}', amount=100, currency='EUR', payment_method='direct_debit',
                              payment_terms=terms if n >= len(eligible) else None)
                item = Invoice(**(values | case))
                db.add(item)
                db.flush()
                ids.append(item.id)
            db.commit()
        repair_discounts()
        with database.SessionLocal() as db:
            events = db.query(AuditEvent).filter_by(action='payment.method_migrated').all()
            self.assertCountEqual([event.entity_id for event in events], ids[:len(eligible)])
            for n, id in enumerate(ids):
                row = db.get(Invoice, id)
                case = (eligible + protected)[n]
                self.assertEqual(row.version, 2 if n < len(eligible) else 1, case)
                self.assertEqual(row.payment_method, 'transfer' if n < len(eligible) else case.get('payment_method', 'direct_debit'), case)

    def test_repair_legacy_bt20_preserves_approval_and_reinstates_payment_once(self):
        from core.audit_display import history_entry
        from workflows.notification_dispatch import current_invoice_event
        id = self.create()
        self.approve(id)
        before = self.get(id)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, id)
            data = invoice.document_data
            invoice.document_data = {**data, 'metadata': {**data['metadata'],
                'zahlungsbedingung_text': '#SKONTO#TAGE=14#PROZENT=2.00#'}}
            db.commit()
        repair_discounts()
        repair_discounts()
        after = self.get(id)
        self.assertEqual(after['payment_method'], 'transfer')
        self.assertEqual(after['version'], before['version'] + 1)
        self.assertEqual(after['status'], before['status'])
        self.assertIsNone(self.target(id))
        actions = self.client.get(f'/api/v1/workflows/invoice/{id}/actionrequired/', headers=self.headers('treasurer')).json()
        self.assertTrue(actions['transfer_restored'])
        self.assertFalse(actions['informational'])
        self.assertEqual(actions['discount_options'][0]['amount'], '67.62')
        self.assertIn(id, [row['id'] for row in self.workspace()['tasks']['items']])
        with database.SessionLocal() as db:
            audit = db.query(AuditEvent).filter_by(entity_id=id, action='payment.method_migrated').one()
            entry = history_entry(db, audit)
            self.assertEqual(entry['actor_name'], 'System')
            self.assertEqual([c['field'] for c in entry['changes']], ['payment_method'])
            task = next(t for t in open_tasks(db) if t.invoice.id == id)
            self.assertEqual(task.step.step_id, 'MARK_AS_PAID')
            detail = task.detail(datetime(2026, 10, 30))
            self.assertIn('automatisch von Lastschrift auf Überweisung', detail)
            self.assertIn('2 % Skonto bis 03.11.2026', detail)
            self.assertIn('67,62 EUR', detail)  # BT-115 is 69.00, not the gross 119.00.
            self.assertIn('abgelaufen', task.detail(datetime(2026, 11, 3, 23)))
            notice = db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info').one()
            self.assertFalse(current_invoice_event(db, notice, db.get(Invoice, id), {}))

    def test_preview_and_correction_of_creditor_id_in_iban(self):
        preview = self.client.post('/api/v1/incoming-e-invoices/preview', headers=self.headers(), files={'datei': ('synthetic.xml', self.data)})
        self.assertTrue(preview.json()['direct_debit_hint'])
        id = self.create()
        invoice = self.get(id)
        self.assertIsNone(invoice['iban'])
        self.assertEqual(invoice['source_corrections']['iban'], {'original': 'DE00ZZZ00000000000', 'value': None})
        self.assertNotIn('invoice_date', invoice['source_corrections'])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, id).xml_blob, self.data)
            event = db.query(AuditEvent).filter_by(entity_id=str(id)).first()
            self.assertEqual(event.data['document_data']['corrections']['iban']['original'], 'DE00ZZZ00000000000')

    def test_approved_debit_is_information_without_payment_task_or_premature_paid_state(self):
        id = self.create()
        self.approve(id)
        workspace = self.workspace()
        self.assertIn(id, [row['id'] for row in workspace['direct_debit_info']['items']])
        self.assertNotIn(id, [row['id'] for row in workspace['tasks']['items']])
        self.assertFalse(self.get(id)['is_paid'])
        with database.SessionLocal() as db:
            self.assertNotIn(id, [task.invoice.id for task in open_tasks(db)])
            notice = db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info').one()
            self.assertIn('Keine Überweisung', notice.detail)
        actions = self.client.get(f'/api/v1/workflows/invoice/{id}/actionrequired/', headers=self.headers('treasurer')).json()
        self.assertEqual(actions['current_step_action'], 'Lastschrifteinzug bestätigen')
        self.assertTrue(actions['action'])
        self.assertTrue(actions['informational'])
        self.assertFalse(actions['decline'])
        current = self.client.get(f'/api/v1/workflows/invoice/{id}/current-action', headers=self.headers('treasurer'))
        self.assertIn('keine Überweisung', current.json())
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.headers()).json()
        step = next(step for step in steps if not step['completed'])
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.headers('treasurer'), json={
            'expected_invoice_version': self.get(id)['version'], 'expected_step_id': step['step_id'], 'expected_step_position': step['step_position']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(self.get(id)['is_paid'])
        self.assertIsNone(self.target(id))
        self.assertEqual(self.change(id, 'transfer').status_code, 409)
        self.assertNotIn(id, [row['id'] for row in self.workspace()['direct_debit_info']['items']])
        with database.SessionLocal() as db:
            self.assertIsNotNone(db.query(NotificationEvent).filter_by(invoice_id=id, kind='direct_debit_info').one().processed_at)

    def test_corrected_iban_survives_edit_and_original_is_never_rewritten(self):
        id = self.create()
        value = {**self.value, 'invoice': {**self.value['invoice'], 'iban': 'DE89370400440532013000'}}
        response = self.client.put(f'/api/v1/incoming-e-invoices/invoice/{id}',
            headers={**self.headers(), 'If-Match': str(self.get(id)['version'])}, json=value)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.get(id)['iban'], 'DE89370400440532013000')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, id).xml_blob, self.data)
        self.approve(id)
        response = self.client.put(f'/api/v1/incoming-e-invoices/invoice/{id}',
            headers={**self.headers(), 'If-Match': str(self.get(id)['version'])}, json=self.value)
        self.assertEqual(response.status_code, 409, response.text)

    def test_manual_override_keeps_normal_transfer_task(self):
        id = self.create('transfer')
        self.approve(id)
        workspace = self.workspace()
        self.assertIn(id, [row['id'] for row in workspace['tasks']['items']])
        self.assertNotIn(id, [row['id'] for row in workspace['direct_debit_info']['items']])

    def test_rejected_debit_requires_treasury_block_with_revision_and_audit(self):
        id = self.create()
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/decline', headers={**self.headers(), 'If-Match': str(self.get(id)['version'])})
        self.assertEqual(response.status_code, 200, response.text)
        invoice = self.get(id)
        row = next(row for row in self.workspace()['tasks']['items'] if row['id'] == id)
        self.assertEqual(row['next_action'], 'Lastschrift blockieren')
        with database.SessionLocal() as db:
            task = next(task for task in open_tasks(db) if task.invoice.id == id)
            treasury = Recipient(2, 'treasury@example.org', {'treasurer'}, set())
            owner = Recipient(1, 'owner@example.org', set(), {1})
            self.assertEqual(task_recipients(db, task, [treasury, owner]), [treasury])
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9900.00'))
        path = f'/api/v1/workflows/invoice/{id}/direct-debit-blocked'
        self.assertEqual(self.client.post(path, headers=self.headers()).status_code, 403)
        self.assertEqual(self.client.post(path, headers=self.headers('treasurer')).status_code, 409)
        response = self.client.post(path, headers={**self.headers('treasurer'), 'If-Match': str(invoice['version'])})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(self.get(id)['direct_debit_blocked_at'])
        self.assertNotIn(id, [row['id'] for row in self.workspace()['tasks']['items']])
        with database.SessionLocal() as db:
            self.assertTrue(db.query(AuditEvent).filter_by(entity_id=str(id), action='workflow.direct_debit_blocked').first())
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9900.00'))
