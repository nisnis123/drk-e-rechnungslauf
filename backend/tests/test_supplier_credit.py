"""Supplier credit intake, approval, settlement and accounting across cash years."""
import json
import unittest
from decimal import Decimal
from unittest.mock import patch

import database
import test_budget_rollover_review as year
from core.budget_journal import budget_payment_totals, read_budget_journal
from core.invoice_balance import balance
from models.audit import BudgetEntry
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.invoice_correction import SupplierCreditShare
from models.workflows import Workflows
from test_incoming_documents import worker_response
from test_document_processing import pdf_with_xml, ubl


class SupplierCreditTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(year.BudgetRolloverReview.setUpClass.__func__)
    tearDownClass = classmethod(year.BudgetRolloverReview.tearDownClass.__func__)
    headers = year.BudgetRolloverReview.headers
    step = year.BudgetRolloverReview.step
    paid = year.BudgetRolloverReview.paid
    version = year.BudgetRolloverReview.version
    path = '/api/v1/incoming-e-invoices/invoice'

    def setUp(self):
        year.BudgetRolloverReview.setUp(self)
        self.day.return_value = year.OLD
        self.enterContext(patch('core.incoming_documents.process_document', side_effect=worker_response))
        self.fields = dict(invoice_number='GS-123', supplier_name='DRK Musterstadt', vat_id='DE123456789',
            description='Sanitätsdienst', budget_id=1, is_outgoing=False, currency='EUR',
            amount='119.00', invoice_date='2026-12-10')
        with database.SessionLocal() as db:
            self.initial = db.get(Budget, 1).remaining_amount
            self.outgoing = db.get(Budget, 1).outgoing_amount or 0

    def create(self, *, xml=None, credit=True, status=201, **updates):
        value = dict(invoice=self.fields | updates, reviewed=True, review_reason='Original geprüft', is_supplier_credit=credit)
        result = self.client.post(self.path, headers=self.headers(),
            # Separate expense and credit fixtures must not reuse identical original bytes.
            files={'datei': ('beleg.xml', xml) if xml else ('beleg.pdf', pdf_with_xml() if credit else
                pdf_with_xml(size=(595, 843 if updates.get('invoice_number') == 'RE-123' else 844)))},
            data={'data': json.dumps(value)})
        self.assertEqual(result.status_code, status, result.text[:900])
        if status == 201:
            data = result.json()
            self.assertEqual(data['is_supplier_credit'], credit)
            self.assertFalse(data['expense_reduction'])
            self.assertFalse(data['is_outgoing'])
            return data['id']

    def approve(self, key):
        result = self.step(key)
        self.assertEqual(result.status_code, 200, result.text[:300])

    def settle(self, key, amount='119', *, role='treasurer', status=200, **extra):
        value = dict(kind='payment', amount=amount, booking_date=self.day.return_value.isoformat(),
                     expected_invoice_version=self.version(key))
        response = self.client.post(f'/api/v1/invoice-corrections/invoice/{key}/settle',
                                    headers=self.headers(role), json=value | extra)
        self.assertEqual(response.status_code, status, response.text[:600])
        return response.json()

    def totals(self, db, budget=1):
        return budget_payment_totals(db, [budget])[budget]

    def test_same_original_cannot_be_both_credit_and_correction(self):
        def correction(pdf):
            return self.client.post('/api/v1/incoming-cancellations/upload', headers=self.headers(),
                files={'datei': ('Beleg.pdf', pdf)}, data={'budget_id': '1'})
        first, second = pdf_with_xml(), pdf_with_xml(pages=2)
        with patch('test_supplier_credit.pdf_with_xml', return_value=first):
            self.create()
            self.create(invoice_number='GS-RENAMED', status=409)
        self.assertEqual(correction(first).status_code, 409)
        result = correction(second)
        self.assertEqual(result.status_code, 200, result.text[:300])
        with patch('test_supplier_credit.pdf_with_xml', return_value=second):
            self.create(invoice_number='GS-OTHER', status=409)

    def test_rejection_never_releases_unreserved_expenses(self):
        credit = self.create()
        headers = self.headers('member') | {'If-Match': str(self.version(credit))}
        result = self.client.post(f'/api/v1/workflows/invoice/{credit}/decline', headers=headers,
                                  json={'comment': 'Falsche Zuordnung'})
        self.assertEqual(result.status_code, 200, result.text[:300])
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial)
            self.assertEqual(self.totals(db)['open_income_total'], 0)
            self.assertEqual(self.totals(db)['paid_income_total'], 0)

    def test_offset_then_remaining_invoice_paid_in_new_year(self):
        credit = self.create()
        target = self.create(credit=False, invoice_number='RE-123', amount='270')
        self.approve(credit)
        self.approve(target)
        self.settle(credit, kind='offset', evidence='Gutschrift des Verbands',
                    offset_invoice_id=target, offset_invoice_version=self.version(target))
        self.day.return_value = year.NEW
        result = self.paid(target, year.NEW)
        self.assertEqual(result.status_code, 200, result.text[:300])
        with database.SessionLocal() as db:
            carried = db.get(Invoice, target).budget_id
            self.assertEqual(self.totals(db)['paid_income_total'], 119)
            self.assertEqual(self.totals(db)['paid_expense_total'], 119)
            self.assertEqual(self.totals(db, carried)['paid_expense_total'], 151)
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial - 119)
            self.assertEqual(db.get(Budget, carried).remaining_amount, -151)

    def test_partial_offset_updates_both_open_amounts_and_filtered_lists(self):
        credit = self.create()
        target = self.create(credit=False, invoice_number='RE-123', amount='270')
        self.approve(credit)
        self.approve(target)
        self.settle(credit, '100', kind='offset', evidence='Gutschrift des Verbands',
                    offset_invoice_id=target, offset_invoice_version=self.version(target))
        for key, flag, due in [(credit, True, 19), (target, False, 170)]:
            detail = self.client.get('/api/v1/invoices/' + key, headers=self.headers())
            self.assertEqual(detail.json()['current_amounts']['outstanding'], due)
            response = self.client.get('/api/v1/invoices/', headers=self.headers(), params={
                'is_outgoing': False, 'is_supplier_credit': flag})
            self.assertEqual(response.status_code, 200, response.text[:300])
            items = response.json()['items']
            self.assertTrue(all(item['is_supplier_credit'] == flag for item in items))
            item = next(item for item in items if item['id'] == key)
            self.assertEqual(item['current_amounts']['outstanding'], due)
        self.settle(credit, '19')
        with database.SessionLocal() as db:
            self.assertEqual(self.totals(db)['paid_income_total'], 119)
            self.assertEqual(balance(db, db.get(Invoice, credit)).outstanding, 0)
            self.assertEqual(balance(db, db.get(Invoice, target)).outstanding, 170)

    def test_distribution_of_partial_receipts_preserves_all_cents(self):
        with database.SessionLocal() as db:
            parent = db.get(Budget, 1)
            second = Budget(name='Kurse', org_unit_id=parent.org_unit_id, total_amount=1000,
                            remaining_amount=1000, start_date=parent.start_date, end_date=parent.end_date)
            db.add(second)
            db.flush()
            other = second.id
            db.commit()
        split = [dict(position='manual:all', description='Kurs', amount='119.00',
                      shares=[dict(budget_id=1, amount='60.00'), dict(budget_id=other, amount='59.00')])]
        key = self.create(budget_distribution=split)
        self.approve(key)
        self.settle(key, '0.01')
        self.settle(key, '33.33')
        with database.SessionLocal() as db:
            totals = [self.totals(db, budget) for budget in (1, other)]
            self.assertEqual(sum(row['paid_income_total'] for row in totals), Decimal('33.34'))
            self.assertEqual(sum(row['open_income_total'] for row in totals), Decimal('85.66'))
        self.settle(key, '85.66')
        with database.SessionLocal() as db:
            for budget, amount in [(1, 60), (other, 59)]:
                self.assertEqual(self.totals(db, budget)['paid_income_total'], amount)
                self.assertEqual(self.totals(db, budget)['open_income_total'], 0)

    def test_income_only_on_receipt_and_treasury_only(self):
        key = self.create()
        self.create(status=409)
        self.settle(key, status=409)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial)
            self.assertEqual(self.totals(db)['open_income_total'], 119)
        self.approve(key)
        self.settle(key, role='member', status=403, expense_reduction=True)
        self.settle(key, '120', status=422)
        self.assertEqual(self.paid(key, year.OLD).status_code, 409)
        version = self.version(key)
        self.settle(key, '40.01')
        self.settle(key, '78.99', expected_invoice_version=version, status=409)
        self.settle(key, '78.99', expense_reduction=True, status=409)
        with database.SessionLocal() as db:
            result = self.totals(db)
            self.assertEqual(result['paid_income_total'], Decimal('40.01'))
            self.assertEqual(result['open_income_total'], Decimal('78.99'))
        self.settle(key, '78.99')
        self.settle(key, status=409)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial)
            self.assertEqual(db.get(Budget, 1).outgoing_amount, self.outgoing + 119)
            self.assertEqual(db.get(Invoice, key).status, InvoiceStatus.PAID)
            self.assertTrue(db.query(Workflows).filter_by(invoice_id=key, step_id='MARK_AS_PAID').one().completed)
            journal = read_budget_journal(db, 1, page=1, page_size=20, kind='income')
            self.assertEqual(journal['paid_income_total'], 119)
            self.assertEqual(journal['open_income_total'], 0)
            self.assertEqual(next(row for row in journal['items'] if row.id == key).income_received, 119)

    def test_reduction_is_explicit_locked_and_signed_in_journal(self):
        key = self.create()
        self.approve(key)
        self.settle(key, '30', expense_reduction=True)
        with database.SessionLocal() as db:
            from core.invoice_overview import currency_totals
            self.assertEqual(self.totals(db)['paid_expense_total'], -30)
            self.assertEqual(currency_totals(db.query(Invoice).filter_by(id=key), db)[0]['amount'], '-30.00')
        self.settle(key, '89', expense_reduction=False, status=409)
        self.settle(key, '89')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial + 119)
            self.assertEqual(self.totals(db)['paid_income_total'], 0)
            journal = read_budget_journal(db, 1, page=1, page_size=20, kind='expense')
            self.assertEqual(next(row for row in journal['items'] if row.id == key).amount, -119)
            self.assertEqual(journal['paid_expense_total'], -119)
        result = self.client.get('/api/v1/budgets/1/journal', headers=self.headers())
        self.assertEqual(result.status_code, 200, result.text[:400])

    def test_partial_across_years_and_paid_date(self):
        key = self.create()
        self.approve(key)
        self.settle(key, '50')
        self.day.return_value = year.NEW
        self.settle(key, '69')
        with database.SessionLocal() as db:
            budget = db.get(Invoice, key).budget_id
            self.assertNotEqual(budget, 1)
            self.assertEqual(db.get(Budget, budget).plan_status, 'carried')
            self.assertEqual(db.get(Budget, budget).remaining_amount, 0)
            self.assertEqual(db.get(Budget, 1).remaining_amount, self.initial)
            self.assertEqual(self.totals(db)['paid_income_total'], 50)
            self.assertEqual(self.totals(db, budget)['paid_income_total'], 69)

    def test_offset_requires_same_party_and_real_expense(self):
        key = self.create()
        target = self.create(credit=False, invoice_number='RE-123')
        wrong = self.create(credit=False, invoice_number='RE-124', vat_id='DE998877665')
        for item in (key, target, wrong):
            self.approve(item)
        self.settle(target, expense_reduction=True, status=422)
        def offset(other, status):
            return self.settle(key, kind='offset', evidence='Bestätigung des Verbands', offset_invoice_id=other,
                               offset_invoice_version=self.version(other), status=status)
        offset(wrong, 422)
        offset(target, 200)
        with database.SessionLocal() as db:
            for item in (key, target):
                inv = db.get(Invoice, item)
                self.assertEqual(balance(db, inv).outstanding, 0)
                self.assertTrue(inv.is_archived)
            self.assertEqual(self.totals(db)['paid_income_total'], 119)
            self.assertEqual(db.query(SupplierCreditShare).count(), 1)

    def test_type_reference_and_original_protection(self):
        self.create(xml=ubl(), status=422)
        self.create(credit=False, xml=ubl(credit=True), status=422)
        self.create(xml=ubl(credit=True, extra='<cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>RE-122</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>'), status=422)
        self.create(payment_method='direct_debit', status=422)
        self.create(payment_amount='1', status=422)
        self.create(supplier_name='', status=422)
        self.create(amount=0, status=422)
        key = self.create(xml=ubl(credit=True).replace(b'69.00', b'119.00'))
        result = self.client.put(self.path + '/' + key, headers=self.headers() | {'If-Match': '1'},
            json=dict(invoice=self.fields, reviewed=True, is_supplier_credit=False))
        self.assertIn(result.status_code, [409, 422])
        with database.SessionLocal() as db:
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=key).one().incoming_delta, 0)

    def test_389_maps_issuer_and_prohibits_expense(self):
        data = ubl(extra='<cbc:InvoiceTypeCode>389</cbc:InvoiceTypeCode><cac:AccountingCustomerParty><cac:Party><cac:PartyName><cbc:Name>DRK Verband</cbc:Name></cac:PartyName></cac:Party></cac:AccountingCustomerParty>')
        self.create(xml=data, credit=False, status=422)
        preview = self.client.post('/api/v1/incoming-e-invoices/preview', headers=self.headers(), files={'datei': ('GS.xml', data)})
        self.assertEqual(preview.json()['suggested']['supplier_name'], 'DRK Verband')
        self.create(xml=data.replace(b'69.00', b'119.00'), supplier_name='DRK Verband')
