"""Synthetic direct-debit detection, corrected source data and treasury follow-ups."""
import json
import unittest
from decimal import Decimal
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
from workflows.notification_dispatch import open_tasks, task_recipients


class DetectionTests(unittest.TestCase):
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
