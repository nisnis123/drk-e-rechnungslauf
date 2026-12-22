"""Atomic original/report intake, exact amounts, revocation and tampering."""
import base64
from decimal import Decimal
import hashlib
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import database
from models.audit import AuditEvent
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.mailbox import InboxRule
from models.user_org_unit import UserOrgUnit
from core.browser_sessions import utcnow
from models.audit import BudgetEntry
from models.user import User
from core.einvoice_extract import extract_pdf, extract_xml
import test_api
from test_document_processing import pdf_with_xml, ubl


async def worker_response(data, *, suffix, **kwargs):
    result = extract_pdf(data) if suffix == ".pdf" else extract_xml(data)
    if result.get("metadaten"):
        result["pruefbericht"] = {
            "status": "gueltig", "input_sha256": hashlib.sha256(data).hexdigest(),
            "report_sha256": "a" * 64, "validator_manifest_sha256": "b" * 64,
            "scope": "hybrid_pdf" if suffix == ".pdf" else "xml",
            "xml_valid": True, "pdfa_valid": suffix == ".pdf", "partial_profile": False,
        }
        result["validierungs_status"] = "gueltig"
    return result


class IncomingPersistenceTests(unittest.TestCase):
    headers = test_api.APIRegressionTests.headers
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        self.worker = self.enterContext(patch("core.incoming_documents.process_document", side_effect=worker_response))
        self.data = ubl(extra='<cac:AccountingSupplierParty><cac:Party><cac:PartyName><cbc:Name>Supplier</cbc:Name></cac:PartyName></cac:Party></cac:AccountingSupplierParty>')
        self.value = {"reviewed": True, "invoice": {
            "invoice_number": "SYNTHETIC", "amount": "119.00", "currency": "EUR",
            "supplier_name": "Supplier", "description": "Synthetic input", "budget_id": 1, "is_outgoing": False}}
        self.path = "/api/v1/incoming-e-invoices"

    def create(self, *, data=None, filename="invoice.xml", value=None):
        content = self.data if data is None else data
        return self.client.post(self.path + "/invoice", headers=self.headers(),
            files={"datei": (filename, content)}, data={"data": json.dumps(value or self.value)})

    def test_return_lines_reduce_each_reservation_and_survive_editing(self):
        xml = ubl(extra=''.join(f"""
          <cac:InvoiceLine><cbc:ID>{key}</cbc:ID><cbc:InvoicedQuantity>{quantity}</cbc:InvoicedQuantity>
            <cbc:LineExtensionAmount>{net}</cbc:LineExtensionAmount>
            <cac:Item><cac:ClassifiedTaxCategory><cbc:Percent>19</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
          </cac:InvoiceLine>""" for key, quantity, net in [('1', 2, '120.00'), ('2', -3, '-20.00')]))
        pdf = pdf_with_xml(xml.replace(b'>69.00<', b'>119.03<'))
        goods = dict(position='1', description='Ware', amount='142.80',
                     shares=[dict(budget_id=1, amount='71.40'), dict(budget_id=2, amount='71.40')])
        deposit = dict(position='2', description='Rückgabe', amount='-23.80', quantity='-3',
                       shares=[dict(budget_id=1, amount='-7.93', quantity='-1'),
                               dict(budget_id=2, amount='-15.87', quantity='-2')])
        self.value['invoice']['budget_distribution'] = [goods, deposit]
        headers = self.headers('treasurer')
        response = self.client.post(self.path + '/invoice', headers=headers,
            files={'datei': ('synthetic.pdf', pdf)}, data={'data': json.dumps(self.value)})
        self.assertEqual(response.status_code, 201, response.text)
        key = response.json()['id']
        saved = self.client.get(f'/api/v1/invoices/{key}', headers=headers).json()
        self.assertEqual((saved['amount'], saved['payment_amount']), (119, 119.03))
        self.assertEqual(saved['budget_distribution'][1]['shares'][1]['quantity'], '-2')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9836.53'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9844.47'))

        path = self.path + '/invoice/' + key
        goods['shares'] = [dict(budget_id=1, amount='142.80')]
        denied = self.client.put(path, headers=headers, json=self.value)
        self.assertEqual(denied.status_code, 422, denied.text)
        self.assertIn('Budget B2', denied.json()['detail'])
        deposit['shares'] = [dict(budget_id=1, amount='-23.80', quantity='-3')]
        changed = self.client.put(path, headers=headers, json=self.value)
        self.assertEqual(changed.status_code, 200, changed.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9900.00'))
            self.assertEqual(db.get(Invoice, key).file_blob, pdf)

    def add_rule(self, key, budget_id, **conditions):
        with database.SessionLocal() as db:
            db.add(InboxRule(id=key, budget_id=budget_id, label="Internal rule", created_at=utcnow(), **conditions))
            db.commit()

    def upload_preview(self, data, user="member", filename="invoice.xml"):
        result = self.client.post(self.path + "/preview", headers=self.headers(user), files={"datei": (filename, data)})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn("Internal rule", result.text)
        self.assertNotIn("budget_id", result.json()["suggested"])
        return result.json()

    def test_upload_suggests_only_accessible_budget_and_keeps_manual_override_on_save(self):
        self.add_rule("buyer", 2, buyer_reference="REF-42")
        content = self.data.replace(b'</Invoice>', b'<cbc:BuyerReference>REF-42</cbc:BuyerReference></Invoice>')
        self.assertNotIn("rule_budget_id", self.upload_preview(content))
        self.assertEqual(self.upload_preview(content, "treasurer")["rule_budget_id"], 2)
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=2, responsible=False))
            db.commit()
        self.assertEqual(self.upload_preview(content)["rule_budget_id"], 2)
        created = self.create(data=content)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["budget_id"], 1)

    def test_upload_requires_checked_xml_and_all_conditions_without_assuming_a_sender(self):
        self.add_rule("order", 1, order_reference="PO-7", seller_id="L7")
        self.add_rule("email", 2, buyer_reference="REF", sender="contact@example.org")
        self.add_rule("paused", 2, order_reference="PO-7", active=False)
        content = ubl(extra="""<cbc:BuyerReference>REF</cbc:BuyerReference>
          <cac:OrderReference><cbc:ID>PO-7</cbc:ID></cac:OrderReference>
          <cac:AccountingSupplierParty><cac:Party>
            <cac:PartyIdentification><cbc:ID>L7</cbc:ID></cac:PartyIdentification>
            <cac:Contact><cbc:ElectronicMail>contact@example.org</cbc:ElectronicMail></cac:Contact>
          </cac:Party></cac:AccountingSupplierParty>""")
        self.assertNotIn("rule_budget_id", self.upload_preview(content.replace(b">L7<", b">L8<"), "treasurer"))
        pdf = pdf_with_xml(content)
        self.assertEqual(self.upload_preview(pdf, "treasurer", "hybrid.pdf")["rule_budget_id"], 1)
        self.packaging_worker()
        self.assertNotIn("rule_budget_id", self.upload_preview(pdf, "treasurer", "hybrid.pdf"))

    def test_upload_detects_ambiguous_targets_before_filtering_by_access(self):
        data = ubl(extra="""<cbc:BuyerReference>REF</cbc:BuyerReference>
          <cac:OrderReference><cbc:ID>PO</cbc:ID></cac:OrderReference>""")
        self.add_rule("order", 1, order_reference="PO")
        self.add_rule("buyer", 1, buyer_reference="REF")
        self.assertEqual(self.upload_preview(data)["rule_budget_id"], 1)
        with database.SessionLocal() as db:
            db.get(InboxRule, "buyer").budget_id = 2
            db.commit()
        preview = self.upload_preview(data)
        self.assertNotIn("rule_budget_id", preview)
        self.assertTrue(preview["rule_conflict"])

    def test_same_number_from_different_suppliers_has_two_originals_and_reservations(self):
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        second = self.create(data=self.data.replace(b'>Supplier<', b'>Other Supplier<'), value={
            **self.value, 'invoice': {**self.value['invoice'], 'supplier_name': 'Other Supplier'}})
        self.assertEqual(second.status_code, 201, second.text)
        with database.SessionLocal() as db:
            invoices = db.query(Invoice).filter_by(invoice_number='SYNTHETIC').all()
            self.assertEqual(len(invoices), 2)
            self.assertNotEqual(invoices[0].xml_blob, invoices[1].xml_blob)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9662.00'))

    def test_active_duplicate_is_explained_and_does_not_reserve_again(self):
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        duplicate = self.create()
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertIn('für diesen Lieferanten bereits erfasst', duplicate.json()['detail'])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).filter_by(invoice_number='SYNTHETIC').count(), 1)
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=first.json()['id']).count(), 1)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))

    def test_withdrawn_original_allows_new_intake_without_losing_history_or_double_booking(self):
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        invoice_id = first.json()['id']
        withdrawn = self.client.delete(f'/api/v1/invoices/{invoice_id}', headers=self.headers())
        self.assertEqual(withdrawn.status_code, 204, withdrawn.text)
        self.assertEqual(self.create().status_code, 409)
        preview = self.upload_preview(self.data)
        report = self.client.post(self.path + '/duplicate-check', headers=self.headers(),
            json={**preview['suggested'], **self.value['invoice'], 'hashes': preview['original_hashes']}).json()['report']
        self.assertEqual(report['matches'][0]['status'], 'rejected')
        retried = self.create(value={**self.value, 'duplicate_decision': dict(kind='retry',
            fingerprint=report['fingerprint'], reason='Zurückgezogenen Beleg erneut geprüft.')})
        self.assertEqual(retried.status_code, 201, retried.text)
        self.assertNotEqual(retried.json()['id'], invoice_id)
        with database.SessionLocal() as db:
            original = db.get(Invoice, invoice_id)
            self.assertEqual(original.status, InvoiceStatus.REJECTED)
            self.assertTrue(original.is_archived)
            self.assertEqual(original.xml_blob, self.data)
            self.assertTrue(db.query(AuditEvent).filter_by(entity_id=str(invoice_id), action='invoice.delete_invoice').first())
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertEqual(db.query(Invoice).filter_by(invoice_number='SYNTHETIC').count(), 2)
        self.assertEqual(self.create().status_code, 409)

    def test_paid_archived_invoice_still_prevents_duplicate(self):
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, first.json()['id'])
            invoice.status, invoice.is_archived = InvoiceStatus.PAID, True
            db.commit()
        duplicate = self.create()
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

    def test_duplicate_cannot_be_moved_to_another_budget_or_renamed_in_edit(self):
        payload = {**self.value['invoice'], 'invoice_number': 'OTHER', 'supplier_name': ' Supplier  '}
        original = self.client.post('/api/v1/invoices/', headers=self.headers(), json=payload)
        self.assertEqual(original.status_code, 201, original.text)
        payload['invoice_number'] = 'SYNTHETIC'
        created = self.client.post('/api/v1/invoices/', headers=self.headers(), json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        edit = self.client.put(f"/api/v1/invoices/{original.json()['id']}", headers=self.headers(),
                               json={'invoice_number': 'SYNTHETIC'})
        self.assertEqual(edit.status_code, 409, edit.text)
        self.assertIn('für diesen Lieferanten', edit.json()['detail'])
        moved = self.client.post('/api/v1/invoices/', headers=self.headers('treasurer'),
                                 json={**payload, 'budget_id': 2})
        self.assertEqual(moved.status_code, 409, moved.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, original.json()['id']).invoice_number, 'OTHER')
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal('9900.00'))

    def test_fiscal_identity_distinguishes_suppliers_and_survives_name_changes(self):
        payload = {**self.value['invoice'], 'vat_id': 'DE123456789'}
        first = self.client.post('/api/v1/invoices/', headers=self.headers(), json=payload)
        self.assertEqual(first.status_code, 201, first.text)
        renamed = self.client.post('/api/v1/invoices/', headers=self.headers(), json={
            **payload, 'supplier_name': 'New supplier name', 'vat_id': 'de 123456789'})
        self.assertEqual(renamed.status_code, 409, renamed.text)
        independent = self.client.post('/api/v1/invoices/', headers=self.headers(), json={
            **payload, 'vat_id': 'DE987654321'})
        self.assertEqual(independent.status_code, 201, independent.text)

    def test_outgoing_number_can_equal_supplier_number_but_cannot_be_reused_after_rejection(self):
        from sqlalchemy.exc import IntegrityError
        first = self.create()
        self.assertEqual(first.status_code, 201, first.text)
        with database.SessionLocal() as db:
            db.add(Invoice(invoice_number='SYNTHETIC', is_outgoing=True, status=InvoiceStatus.REJECTED,
                           supplier_name='Own organization', amount=119, budget_id=1, creator_id=1))
            db.commit()
            db.add(Invoice(invoice_number='SYNTHETIC', is_outgoing=True, amount=119, budget_id=1, creator_id=1))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

    def test_signed_required_fields_cover_original_capture_and_recheck(self):
        from test_incoming_policy import publish, IBAN
        with database.SessionLocal() as db:
            publish(db, ['iban', 'notes'])
        result = self.create()
        self.assertEqual(result.status_code, 422, result.text)
        self.assertEqual(set(result.json()['detail']['field_errors']), {'iban', 'notes'})
        value = {**self.value, 'invoice': {**self.value['invoice'], 'iban': IBAN, 'notes': 'Original reviewed'}}
        result = self.create(value=value)
        self.assertEqual(result.status_code, 201, result.text)
        value['invoice']['notes'] = ''
        edit = self.client.put(self.path + '/invoice/' + str(result.json()['id']), headers=self.headers(), json=value)
        self.assertEqual(edit.status_code, 422, edit.text)
        self.assertIn('notes', edit.json()['detail']['field_errors'])

    def test_invalid_iban_reports_field_error_in_multipart_submission(self):
        value = {**self.value, 'invoice': {**self.value['invoice'], 'iban': 'DE89370400440532013001'}}
        result = self.create(value=value)
        self.assertEqual(result.status_code, 422, result.text)
        self.assertIn('Prüfsumme', result.json()['detail']['field_errors']['iban'])

    def test_original_report_source_and_budget_commit_together(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.text)
        invoice_id = response.json()["id"]
        with database.SessionLocal() as db:
            record = db.get(Invoice, invoice_id)
            self.assertEqual(record.xml_blob, self.data)
            self.assertIsNone(record.file_blob)
            self.assertEqual(record.amount, Decimal("119.00"))
            self.assertEqual(record.payment_amount, Decimal("69.00"))
            self.assertEqual(record.document_data["metadata"]["gesamtbetrag_brutto"], "119.00")
            self.assertEqual(record.validation_report["input_sha256"], hashlib.sha256(self.data).hexdigest())
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal("9781.00"))
            self.assertTrue(db.query(AuditEvent).filter_by(entity_id=str(invoice_id)).first())
        self.assertEqual(self.client.get(f"/api/v1/invoices/{invoice_id}/xml", headers=self.headers()).content, self.data)

    def test_discount_is_a_condition_and_never_reduces_the_amount_or_reservation(self):
        data = self.data.replace(b'</Invoice>', b'<cac:PaymentTerms><cbc:Note>'
            b'#SKONTO#TAGE=10#PROZENT=2.00#\n</cbc:Note></cac:PaymentTerms></Invoice>')
        preview = self.upload_preview(data)
        self.assertEqual(preview['suggested']['discount_percentage'], '2.00')
        self.assertEqual(preview['suggested']['discount_days'], 10)
        self.assertEqual(preview['suggested']['payment_amount'], '69.00')
        self.assertEqual(preview['metadata']['skontostaffeln'][0]['zahlbetrag'], '67.62')
        created = self.create(data=data)
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']
        with database.SessionLocal() as db:
            row = db.get(Invoice, invoice_id)
            self.assertEqual(row.discount_percentage, Decimal('2.00'))
            self.assertEqual(row.discount_days, 10)
            self.assertEqual(row.payment_amount, Decimal('69.00'))
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertEqual(row.xml_blob, data)
            # Simulate the original metadata shape before BT-20 was parsed.
            legacy = {k: v for k, v in row.document_data['metadata'].items() if not k.startswith('skonto')}
            row.document_data = {**row.document_data, 'metadata': legacy}
            row.discount_days = row.discount_percentage = None
            db.commit()
        detail = self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers()).json()
        source = self.client.get(f'{self.path}/invoice/{invoice_id}/source', headers=self.headers()).json()
        for metadata in (detail['source_metadata'], source['metadata']):
            self.assertEqual(metadata['skontostaffeln'], preview['metadata']['skontostaffeln'])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_id).document_data['metadata'], legacy)

    def test_all_invoice_notes_survive_preview_persistence_detail_and_recheck(self):
        data = self.data.replace(b'</Invoice>', '<cbc:Note>Sehr geehrte Damen und Herren,\n\nvielen Dank.</cbc:Note><cbc:Note>Zuordnung: Projekt A &amp; B</cbc:Note></Invoice>'.encode())
        expected = [{'text': 'Sehr geehrte Damen und Herren,\n\nvielen Dank.', 'betreff_code': None},
                    {'text': 'Zuordnung: Projekt A & B', 'betreff_code': None}]
        preview = self.client.post(self.path + '/preview', headers=self.headers(), files={'datei': ('invoice.xml', data)})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()['metadata']['rechnungstexte'], expected)
        created = self.create(data=data)
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']
        for _ in range(2):
            source = self.client.get(f'{self.path}/invoice/{invoice_id}/source', headers=self.headers())
            self.assertEqual(source.json()['metadata']['rechnungstexte'], expected)
            detail = self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers()).json()
            self.assertEqual(detail['source_metadata']['rechnungstexte'], expected)
            self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_id}/xml', headers=self.headers()).content, data)
            edit = self.client.put(f'{self.path}/invoice/{invoice_id}', headers={**self.headers(), 'If-Match': str(detail['version'])}, json=self.value)
            self.assertEqual(edit.status_code, 200, edit.text)

    def test_hybrid_preserves_both_exact_originals_and_public_preview_omits_bytes(self):
        content = pdf_with_xml(self.data)
        response = self.create(data=content, filename="invoice.pdf")
        self.assertEqual(response.status_code, 201, response.text)
        with database.SessionLocal() as db:
            record = db.get(Invoice, response.json()["id"])
            self.assertEqual(record.file_blob, content)
            self.assertEqual(record.xml_blob, self.data)
        response = self.client.post(self.path + "/preview", headers=self.headers(), files={"datei": ("invoice.pdf", content)})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["suggested"]["amount"], "119.00")
        self.assertNotIn(base64.b64encode(self.data).decode(), response.text)

    def test_confirmed_source_corrections_are_saved_and_originals_remain_intact(self):
        changed = {**self.value, 'invoice': {**self.value['invoice'], 'amount': '118.99',
                                           'invoice_number': 'CORRECTED', 'currency': 'USD'}}
        response = self.create(value=changed)
        self.assertEqual(response.status_code, 201, response.text)
        detail = self.client.get(f"/api/v1/invoices/{response.json()['id']}", headers=self.headers()).json()
        self.assertEqual(Decimal(str(detail['amount'])), Decimal('118.99'))
        self.assertEqual(detail['source_corrections']['amount'], {'original': '119.00', 'value': '118.99'})
        self.assertEqual(detail['source_metadata']['rechnungsnummer'], 'SYNTHETIC')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, response.json()['id']).xml_blob, self.data)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.01'))

    def test_missing_review_never_creates_record(self):
        self.assertEqual(self.create(value={**self.value, "reviewed": False}).status_code, 422)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal("9900.00"))

    def test_failure_rolls_back_files_record_workflow_and_budget(self):
        with patch("api.invoices.Workflow.init", side_effect=RuntimeError("simulated")):
            response = self.create()
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal("9900.00"))

    def test_permission_is_rechecked_after_processing(self):
        async def revoke(data, **options):
            result = await worker_response(data, **options)
            with database.SessionLocal() as db:
                db.get(User, 1).is_active = False
                db.commit()
            return result
        self.worker.side_effect = revoke
        self.assertIn(self.create().status_code, {401, 403})
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)

    def test_pdf_without_xml_needs_documented_manual_review(self):
        content = pdf_with_xml()
        self.assertEqual(self.create(data=content, filename="paper.pdf").status_code, 422)
        response = self.create(data=content, filename="paper.pdf",
                               value={**self.value, "review_reason": "All values checked against original."})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["validation_report"]["status"], "nicht_unterstuetzt")

    def test_manual_discount_rejects_invalid_terms_and_never_overrides_xml(self):
        self.value.update(review_reason='Alle Angaben abgeglichen.')
        self.value['invoice'].update(invoice_date='2026-10-20')
        pdf = pdf_with_xml()
        for terms in [dict(percent='2'), dict(days=10), dict(percent='2', days=-1),
                      dict(percent='100', days=10), dict(percent='0', days=10),
                      dict(percent='2.555', days=10), dict(percent='2', days=1, deadline='2026-10-30'),
                      dict(percent='2', deadline='2026-10-19'), dict(percent='2', days=1, deduction='20')]:
            with self.subTest(terms=terms):
                result = self.create(data=pdf, filename='paper.pdf', value={**self.value, 'manual_discount': terms})
                self.assertEqual(result.status_code, 422, result.text)
        self.value['manual_discount'] = dict(percent='2', days=10)
        self.assertEqual(self.create().status_code, 422)
        self.assertEqual(self.create(data=pdf_with_xml(self.data), filename='hybrid.pdf').status_code, 422)
        self.assertEqual(self.create(data=pdf, filename='paper.pdf',
            value={**self.value, 'is_supplier_credit': True}).status_code, 422)
        self.value['invoice'].pop('invoice_date')
        self.assertEqual(self.create(data=pdf, filename='paper.pdf').status_code, 422)

    def packaging_worker(self, *, technical_failure=False, wrong_xml_digest=False):
        async def response(data, **options):
            result = await worker_response(data, **options)
            report = result['pruefbericht']
            report.update(status='fehler' if technical_failure else 'ungueltig', xml_valid=True, pdfa_valid=False,
                issues=[{'severity': 'error', 'code': 'PDF_A_XMP_MISSING', 'message': 'Synthetic PDF format defect'}],
                embedded_xml_report={**report, 'status': 'gueltig', 'scope': 'xml', 'pdfa_valid': None,
                    'input_sha256': '0' * 64 if wrong_xml_digest else result['xml_sha256']})
            return result
        self.worker.side_effect = response

    def test_valid_embedded_xml_in_invalid_pdf_requires_review_and_preserves_both_originals(self):
        self.packaging_worker()
        content = pdf_with_xml(self.data)
        preview = self.client.post(self.path + '/preview', headers=self.headers(), files={'datei': ('hybrid.pdf', content)})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertFalse(preview.json()['structured'])
        self.assertEqual(preview.json()['suggested']['amount'], '119.00')
        self.assertTrue(preview.json()['pruefbericht']['xml_valid'])
        self.assertFalse(preview.json()['pruefbericht']['pdfa_valid'])
        self.assertEqual(self.create(data=content, filename='hybrid.pdf').status_code, 422)
        response = self.create(data=content, filename='hybrid.pdf',
            value={**self.value, 'review_reason': 'Synthetic original and XML checked manually.'})
        self.assertEqual(response.status_code, 201, response.text)
        invoice_id = response.json()['id']
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            self.assertEqual(invoice.file_blob, content)
            self.assertEqual(invoice.xml_blob, self.data)
            self.assertEqual(invoice.extraction_source, 'incoming_reviewed')
            self.assertEqual(invoice.validation_report['status'], 'ungueltig')
            self.assertEqual(invoice.validation_report['embedded_xml_report']['input_sha256'], hashlib.sha256(self.data).hexdigest())
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))

    def test_packaging_fallback_cannot_bypass_service_failures_or_bind_another_xml(self):
        content = pdf_with_xml(self.data)
        value = {**self.value, 'review_reason': 'Synthetic manual review cannot bypass service failure.'}
        self.packaging_worker(technical_failure=True)
        self.assertEqual(self.create(data=content, filename='hybrid.pdf', value=value).status_code, 503)
        self.packaging_worker(wrong_xml_digest=True)
        self.assertEqual(self.create(data=content, filename='hybrid.pdf', value=value).status_code, 502)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9900.00'))

    def test_worker_errors_and_credit_notes_cannot_become_invoices(self):
        credit = ubl(credit=True)
        self.assertEqual(self.create(data=credit).status_code, 422)
        self.worker.side_effect = HTTPException(503, "Unavailable")
        self.assertEqual(self.create().status_code, 503)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)

    def test_report_or_embedded_xml_hash_mismatch_fails_closed(self):
        async def corrupt(data, **options):
            result = await worker_response(data, **options)
            result["pruefbericht"]["input_sha256"] = "0" * 64
            return result
        self.worker.side_effect = corrupt
        self.assertEqual(self.create().status_code, 502)
        async def corrupt_xml(data, **options):
            result = await worker_response(data, **options)
            result["_xml_base64"] = base64.b64encode(b"<different/>").decode()
            return result
        self.worker.side_effect = corrupt_xml
        self.assertEqual(self.create().status_code, 502)
        async def missing_source(data, **options):
            result = await worker_response(data, **options)
            result["metadaten"] = None
            result.pop("_xml_base64", None)
            return result
        self.worker.side_effect = missing_source
        self.assertEqual(self.create(data=pdf_with_xml(self.data), filename="hybrid.pdf").status_code, 502)

    def test_atomic_edit_version_guard_and_individual_mutation_block(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.text)
        invoice_id = response.json()["id"]
        target = self.path + f"/invoice/{invoice_id}"
        edited = {**self.value, "invoice": {**self.value["invoice"], "description": "Reviewed again"}}
        result = self.client.put(target, headers=self.headers(), json=edited)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["version"], 2)
        self.assertEqual(self.client.put(target, headers=self.headers(), json=edited).status_code, 409)
        self.assertEqual(self.client.put(f"/api/v1/invoices/{invoice_id}", headers=self.headers(), json={"amount": "1.00"}).status_code, 409)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_id).xml_blob, self.data)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal("9781.00"))

    def test_tampered_stored_original_blocks_workflow(self):
        response = self.create()
        invoice_id = response.json()["id"]
        with database.SessionLocal() as db:
            record = db.get(Invoice, invoice_id)
            record.xml_blob = record.xml_blob.replace(b"SYNTHETIC", b"CHANGED")
            db.commit()
        result = self.client.post(f"/api/v1/workflows/invoice/{invoice_id}/execute", headers=self.headers("treasurer"),
                                  json={"expected_step_id": "SEND2CHECK", "expected_step_position": 1,
                                        "expected_invoice_version": 1})
        self.assertIn(result.status_code, {403, 409})
        self.assertIn("original", result.text.lower())

    def test_exact_large_amount_and_six_place_quantity_survive_worker_json(self):
        data = ubl(amount="999999999999.99", extra='<cac:InvoiceLine><cbc:InvoicedQuantity>123456789.123456</cbc:InvoicedQuantity></cac:InvoiceLine>')
        metadata = extract_xml(data)["metadaten"]
        self.assertEqual(metadata["gesamtbetrag_brutto"], "999999999999.99")
        self.assertEqual(metadata["posten"][0]["menge"], "123456789.123456")
