"""Cross-format evidence, scoped links and transactional approval gates."""
from datetime import datetime
import unittest

import test_api
import database
from core import invoice_duplicates as dup
from core.duplicate_lines import line_keys, overlap
from core.pdf_hints import labeled_fields
from invoice_fixture_ids import invoice_fixture_id
from models.audit import AuditEvent
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows

KEY = invoice_fixture_id(1)
BASE = '/api/v1/incoming-e-invoices'
PATH = '/api/v1/invoices/' + KEY
VALUES = dict(supplier_name='Nordlicht GmbH', invoice_number='23/2027', currency='EUR', amount='119.00',
              invoice_date='2026-10-20')
LINES = [{'beschreibung': label, 'menge': '2.0', 'positions_gesamtpreis_netto': '15.00'}
         for label in ('Papier', 'Hefte', 'Stifte')]


class EvidenceTests(unittest.TestCase):
    def test_domain_is_only_corroborating_and_conflicting_ids_take_priority(self):
        left = dup.source(VALUES, sender='one@example.org')
        right = dup.source(VALUES | {'supplier_name': 'Anderer Lieferant'}, sender='two@example.org')
        self.assertEqual(dup.evidence(left, right), 'domain')
        self.assertIsNone(dup.evidence(left, right | {'amount': '99.00'}))
        self.assertIsNone(dup.evidence(left | {'vat_id': 'DE100'}, right | {'vat_id': 'DE200'}))
        self.assertIsNone(dup.evidence(left, right | {'domain': 'example.net'}))
        self.assertEqual(dup.evidence(left | {'vat_id': 'de 100'}, right | {'vat_id': 'DE100'}), 'supplier')

    def test_domain_match_does_not_round_a_different_amount_to_the_same_cent(self):
        def candidate(amount):
            return dup.source(VALUES | {'amount': amount, 'supplier_name': None}, [], sender='inbox@example.org')
        self.assertEqual(dup.evidence(candidate('119.0000'), candidate('119.00')), 'domain')
        self.assertIsNone(dup.evidence(candidate('119.0001'), candidate('119.00')))

    def test_plain_pdf_and_xml_match_when_lines_differ_or_are_missing(self):
        hints = labeled_fields('Lieferant: Nordlicht GmbH\nRechnungs-Nr. 23/2027\nGesamtbetrag: 119,00 EUR\nRechnungsdatum: 20.10.2026')
        self.assertEqual(hints, VALUES)
        self.assertEqual(labeled_fields('Gesamtbetrag: 1.119,3000 EUR'), {'amount': '1119.30', 'currency': 'EUR'})
        self.assertEqual(labeled_fields('Gesamtbetrag: 119,0001 EUR'), {})
        self.assertEqual(labeled_fields('Gesamtbetrag: 1,000'), {})
        self.assertEqual(labeled_fields('Rechnungsnr. 12\nRechnungsnr. 13'), {})
        pdf = dup.source(hints, ['a'*64])
        xml = dup.source(VALUES | {'amount': '123.00'}, ['b'*64], metadata={'posten': LINES})
        self.assertEqual(dup.evidence(pdf, xml), 'supplier')
        self.assertIsNone(overlap(pdf['lines'], xml['lines']))

    def test_similar_items_do_not_require_identical_order_or_format(self):
        meta = {'posten': LINES, 'bestellnummer': 'PO-1'}
        left = dup.source(VALUES, metadata=meta)
        lines = list(reversed(LINES))
        lines[0] = lines[0] | {'menge': '4'}
        lines[1] = lines[1] | {'menge': '2.000'}
        right = dup.source(VALUES | {'invoice_number': 'KORR-23'}, metadata=meta | {'posten': lines})
        self.assertEqual(dup.evidence(left, right), 'positions')
        self.assertEqual(overlap(left['lines'], right['lines']), dict(common=3, equal=2, current=3, other=3))
        self.assertEqual(overlap(left['lines'], right['lines'], meta)['changed_labels'], ['Stifte'])
        self.assertIsNone(dup.evidence(left, right | {'order': 'other'}))
        self.assertIsNone(dup.evidence(left, right | {'supplier_name': 'Andere GmbH'}))
        self.assertEqual(len(line_keys({'posten': LINES * 2})), 6)


class GuardTests(unittest.TestCase):
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers
    execute = test_api.APIRegressionTests.execute

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        with database.SessionLocal() as db:
            row = db.get(Invoice, KEY)
            row.invoice_number, row.supplier_name = '23/2027', 'Nordlicht GmbH'
            row.invoice_date = datetime(2026, 10, 20)
            row.file_blob = b'%PDF-demo'
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.commit()

    def other(self, status=InvoiceStatus.REJECTED, budget=1):
        with database.SessionLocal() as db:
            row = Invoice(invoice_number='23 / 2027', supplier_name='Nordlicht GmbH',
                          amount=119, currency='EUR', description='Vergleich', creator_id=2,
                          status=status, budget_id=budget, invoice_date=datetime(2026, 10, 20),
                          xml_blob=b'<Invoice/>', is_archived=status in (InvoiceStatus.PAID, InvoiceStatus.REJECTED),
                          document_data={'metadata': {'posten': LINES}})
            db.add(row)
            db.flush()
            if status == InvoiceStatus.REJECTED:
                db.add(AuditEvent(entity_type='invoice', entity_id=row.id, action='workflow.declined',
                                  data={'action_comment': 'Bestellbezug fehlte'}))
            db.commit()
            return row.id

    def detail(self, actor='member'):
        response = self.client.get(PATH, headers=self.headers(actor))
        self.assertEqual(response.status_code, 200, response.text[:300])
        return response.json()['duplicate_check']

    def decide(self, report, kind, actor='member', version=1):
        return self.client.post(f'{BASE}/invoice/{KEY}/duplicate-review',
            headers=self.headers(actor) | {'If-Match': str(version)},
            json=dict(kind=kind, reason='Vorgang und Original verglichen', fingerprint=report['fingerprint']))

    def test_approval_and_rechecking_after_payment(self):
        other = self.other()
        report = self.detail()
        self.assertEqual(report['matches'][0]['reason'], 'Bestellbezug fehlte')
        self.assertEqual(report['matches'][0]['id'], other)
        self.assertEqual(self.execute(username='member').status_code, 409)
        self.assertEqual(self.decide(report, 'correction').status_code, 200)
        after = self.detail()
        self.assertFalse(after['blocked'])
        self.assertIn('member', after['review']['actor'])
        self.assertIn('Vorgang und Original verglichen', self.client.get(PATH+'/history', headers=self.headers('member')).text)
        self.assertEqual(self.execute(username='member').status_code, 200)
        self.assertFalse(self.detail()['blocked'])
        with database.SessionLocal() as db:
            row = db.get(Invoice, other)
            row.status, row.payment_date = InvoiceStatus.PAID, datetime(2026, 11, 12).date()
            db.commit()
        self.assertTrue(self.detail()['blocked'])
        self.assertEqual(self.detail()['matches'][0]['payment_date'], '2026-11-12')
        self.assertEqual(self.execute('INVOICE_OK').status_code, 409)
        self.assertEqual(self.decide(report, 'correction', 'treasurer', 3).status_code, 409)

    def test_hidden_invoice_requires_central_clarification_without_disclosing_fields(self):
        hidden = self.other(budget=2)
        report = self.detail()
        self.assertTrue(report['restricted'])
        self.assertEqual(report['matches'], [])
        self.assertNotIn(hidden, str(report))
        self.assertNotIn('Bestellbezug', str(report))
        self.assertEqual(self.decide(report, 'retry').status_code, 409)
        self.assertEqual(self.decide(report, 'request').status_code, 200)
        tasks = self.client.get('/api/v1/inbox/documents?group_by_mail=true', headers=self.headers('treasurer'))
        self.assertEqual(tasks.json()['duplicate_requests'][0]['id'], KEY)
        self.assertEqual(self.decide(self.detail('treasurer'), 'retry', 'treasurer', 2).status_code, 200)
        self.assertFalse(self.detail()['blocked'])
        self.assertIsNone(self.detail()['review']['reason'])
        history = self.client.get(PATH+'/history', headers=self.headers('member')).text
        self.assertNotIn(hidden, history)
        self.assertNotIn('Vorgang und Original verglichen', history)
        self.assertIn('Vorgang und Original verglichen', self.client.get(PATH+'/history', headers=self.headers('treasurer')).text)

    def test_late_match_blocks_both_payment_paths_without_booking(self):
        self.assertEqual(self.execute(username='member').status_code, 200)
        for step in ('INVOICE_OK','CHECKED'):
            self.assertEqual(self.execute(step).status_code, 200)
        self.other(InvoiceStatus.PAID)
        self.assertEqual(self.execute('MARK_AS_PAID').status_code, 409)
        headers = self.headers('treasurer') | {'If-Match': '4'}
        response = self.client.post(f'/api/v1/workflows/invoice/{KEY}/paid', headers=headers)
        self.assertEqual(response.status_code, 409)
        self.assertIn('Dublette', response.text)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice, KEY).is_paid)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9900)
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=KEY, step_id='MARK_AS_PAID').one().completed)

    def test_hash_cannot_be_bypassed_by_changing_the_number(self):
        from hashlib import sha256
        report = self.client.post(BASE+'/duplicate-check', headers=self.headers(),
            json={'invoice_number':'OTHER', 'hashes':[sha256(b'%PDF-demo').hexdigest()]}).json()['report']
        self.assertTrue(report['hard'])
        self.assertEqual(report['matches'][0]['evidence'], 'file')
        self.assertEqual(report['choices'], [])
        self.assertIsNone(self.detail())

    def test_different_suppliers_no_false_hit_and_outgoing_is_ignored(self):
        with database.SessionLocal() as db:
            db.add(Invoice(invoice_number='23/2027', supplier_name='Andere GmbH', amount=30, budget_id=1))
            db.add(Invoice(invoice_number='23/2027', supplier_name='Nordlicht GmbH', amount=119, budget_id=1, is_outgoing=True))
            db.commit()
        self.assertIsNone(self.detail())
