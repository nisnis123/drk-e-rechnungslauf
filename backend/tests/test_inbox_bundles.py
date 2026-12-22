"""One financial case, preserved originals, and source-bound review permissions."""
from copy import deepcopy
from decimal import Decimal
import hashlib
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_mailbox
from core.browser_sessions import utcnow
from core.incoming_documents import IncomingDocument
from core.mailbox_cases import auto_group, match
from models.audit import AuditEvent
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMessage, InboxMailboxAction, InboxRule
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows

BASE = test_mailbox.INBOX
META = dict(rechnungsnummer='BUNDLE-1', rechnungsdatum='2026-10-23', waehrung='EUR',
            gesamtbetrag_brutto='100.00', gesamtbetrag_netto='100.00', gesamt_umsatzsteuerbetrag='0',
            zahlbetrag='100.00', lieferant_name='Example Supplier', steuernummer='123/456/789',
            kunde_name='Example Recipient', dokumenttyp='380')


def checked(data, filename, metadata=None):
    pdf = filename.endswith('.pdf')
    plain = filename.startswith('extra')
    return IncomingDocument(data, filename, '.pdf' if pdf else '.xml', None if plain else b'<source-xml/>' if pdf else data,
        {} if plain else deepcopy(metadata or META),
        {'status': 'nicht_unterstuetzt' if plain else 'gueltig', 'partial_profile': False,
         'input_sha256': hashlib.sha256(data).hexdigest()}, 'pdf' if plain else 'zugferd' if pdf else 'xrechnung')


class IdentityTests(TestCase):
    def row(self, kind, **changes):
        metadata = {**META, **changes}
        return SimpleNamespace(error_code=None, sha256=kind, media_type='application/pdf' if kind == 'pdf' else 'application/xml',
            extracted={'metadata': metadata, 'validation_report': {'status': 'gueltig', 'input_sha256': kind}})

    def test_exact_identity_across_formats_and_decimal_precision(self):
        self.assertTrue(match(self.row('pdf'), self.row('xml', gesamtbetrag_brutto='100.000')))
        self.assertFalse(match(self.row('pdf', gesamtbetrag_brutto='9999999999999999.99'), self.row('xml', gesamtbetrag_brutto='9999999999999999.98')))

    def test_equal_totals_do_not_hide_changes_in_structured_line_items(self):
        lines = [dict(beschreibung='Papier', menge='1', einzelpreis_netto='100.00')]
        updated = [dict(beschreibung='Papier', menge='2', einzelpreis_netto='50.00')]
        self.assertFalse(match(self.row('pdf', posten=lines), self.row('xml', posten=updated)))
        self.assertTrue(match(self.row('pdf', posten=lines), self.row('xml', posten=lines)))

    def test_missing_identifiers_and_conflicting_facts_fail_closed(self):
        for key, value in [('rechnungsnummer', 'OTHER'), ('rechnungsdatum', '2026-10-22'),
                           ('waehrung', 'USD'), ('kunde_name', 'Other'), ('steuernummer', 'OTHER'),
                           ('zahlbetrag', '90'), ('gesamt_umsatzsteuerbetrag', '19'), ('dokumenttyp', '381')]:
            with self.subTest(key=key):
                self.assertFalse(match(self.row('pdf'), self.row('xml', **{key: value})))
        self.assertFalse(match(self.row('pdf', steuernummer=None), self.row('xml', steuernummer=None)))
        self.assertFalse(match(self.row('pdf', rechnungsnummer='bundle-1'), self.row('xml')))
        self.assertFalse(match(self.row('pdf', iban='DE111'), self.row('xml', iban='DE222')))

    def test_invalid_partial_or_wrong_original_report_never_establishes_identity(self):
        for changes in [{'status': 'ungueltig'}, {'partial_profile': True}, {'input_sha256': 'other'}]:
            left = self.row('pdf')
            left.extracted['validation_report'].update(changes)
            self.assertFalse(match(left, self.row('xml')))


class BundleTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    local_session = test_mailbox.MailboxTests.local_session
    setUp = test_mailbox.MailboxTests.setUp

    def seed(self, *, extras=0, legacy=False, xml_changes=None):
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        message_id = str(uuid4())
        with self.sessions() as db:
            db.add(InboxMessage(id=message_id, source_key=self.active['source_key'], remote_key=message_id,
                remote_id=message_id, subject='Synthetic bundle', status='review', imported_at=utcnow()))
            db.flush()
            rows = []
            for filename in ['invoice.pdf', 'invoice.xml'] + [f'extra{i}.pdf' for i in range(extras)]:
                data = (b'%PDF-' if filename.endswith('.pdf') else b'<xml/>') + filename.encode()
                result = checked(data, filename, {**META, **(xml_changes or {})} if filename.endswith('.xml') else None)
                row = InboxDocument(id=str(uuid4()), message_id=message_id, filename=filename,
                    media_type='application/pdf' if filename.endswith('.pdf') else 'application/xml',
                    sha256=hashlib.sha256(data).hexdigest(), content=data, status='assigned', budget_id=1,
                    extracted={'metadata': result.metadata, 'validation_report': result.report},
                    created_at=utcnow(), modified_at=utcnow(), version=1)
                db.add(row); rows.append(row)
            db.flush()
            if not legacy:
                auto_group(rows)
            db.commit()
            self.ids = {r.filename: r.id for r in rows}
        async def check(data, filename):
            return checked(data, filename, {**META, **(xml_changes or {})} if filename.endswith('.xml') else None)
        self.enterContext(patch('api.inbox.check_incoming', side_effect=check))
        self.enterContext(patch('api.inbox_bundles.check_incoming', side_effect=check))
        return message_id

    def bundle(self, filename='invoice.pdf'):
        response = self.client.get(BASE + f'/documents/{self.ids[filename]}/bundle')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def convert(self, filename='invoice.pdf', version=None):
        doc = self.bundle(filename)['document']
        return self.client.post(BASE + f'/documents/{doc["id"]}/invoice', headers=self.origin, json={
            'version': version or doc['version'], 'reviewed': True, 'review_reason': 'Original reviewed for the synthetic test',
            'invoice': {'invoice_number': 'BUNDLE-1', 'supplier_name': 'Example Supplier', 'amount': '100',
                'description': 'Synthetic invoice', 'currency': 'EUR', 'budget_id': 1, 'is_outgoing': False}})

    def resolve(self, assignments, bundle=None, confirmed=None):
        bundle = bundle or self.bundle()
        return self.client.put(BASE + f'/documents/{bundle["document"]["id"]}/bundle', headers=self.origin,
            json={'versions': bundle['versions'], 'assignments': assignments,
                  **({'confirmed_budget_changes': confirmed} if confirmed is not None else {})})

    def detach(self, key, bundle=None):
        bundle = bundle or self.bundle()
        return self.client.post(BASE + f'/documents/{bundle["document"]["id"]}/bundle/detach', headers=self.origin,
            json={'versions': bundle['versions'], 'attachment_id': key})

    def test_group_is_one_case_and_one_budget_reservation_preserves_every_file(self):
        message = self.seed()
        items = self.client.get(BASE + '/documents').json()
        self.assertEqual(items['total'], 1)
        self.assertEqual(items['items'][0]['id'], self.ids['invoice.pdf'])
        self.assertEqual(items['items'][0]['original_count'], 2)
        result = self.convert()
        self.assertEqual(result.status_code, 201, result.text)
        invoice_id = result.json()['invoice_id']
        self.assertEqual(self.convert('invoice.xml').status_code, 409)
        originals = self.client.get(BASE + f'/invoices/{invoice_id}/originals').json()
        self.assertEqual(originals['active_id'], self.ids['invoice.pdf'])
        self.assertEqual(len(originals['items']), 2)
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 1)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('900'))
            self.assertTrue(all(d.invoice_id == invoice_id and d.content for d in db.query(InboxDocument)))
            self.assertEqual(db.get(InboxMessage, message).status, 'processed')
            self.assertEqual(db.query(InboxMailboxAction).count(), 1)

    def test_intake_preserves_corrections_and_manual_direct_debit_choice(self):
        self.seed()
        doc = self.bundle()['document']
        response = self.client.post(BASE + f'/documents/{doc["id"]}/invoice', headers=self.origin, json={
            'version': doc['version'], 'reviewed': True,
            'invoice': {'invoice_number': 'BUNDLE-1', 'supplier_name': 'Corrected Supplier', 'amount': '100',
                'description': 'Synthetic correction', 'currency': 'EUR', 'budget_id': 1,
                'is_outgoing': False, 'payment_method': 'direct_debit'}})
        self.assertEqual(response.status_code, 201, response.text)
        with self.sessions() as db:
            invoice = db.get(Invoice, response.json()['invoice_id'])
            self.assertEqual(invoice.payment_method, 'direct_debit')
            self.assertEqual(invoice.supplier_name, 'Corrected Supplier')
            self.assertEqual(invoice.document_data['corrections']['supplier_name'],
                             {'original': 'Example Supplier', 'value': 'Corrected Supplier'})
            self.assertEqual(invoice.document_data['mailbox_source_id'], doc['id'])

    def test_manual_pdf_discount_on_separate_inbox_invoice(self):
        self.seed(extras=1)
        key = self.ids['extra0.pdf']
        self.assertEqual(self.resolve({key: key}).status_code, 200)
        doc = self.bundle('extra0.pdf')['document']
        payload = {
            'version': doc['version'], 'reviewed': True, 'review_reason': 'Original reviewed for the PDF test',
            'manual_discount': {'percent': '2.5', 'deadline': '2026-10-30'},
            'invoice': {'invoice_number': 'PDF-INBOX', 'invoice_date': '2026-10-20', 'supplier_name': 'Test GmbH',
                        'description': 'PDF test', 'currency': 'EUR', 'amount': '120', 'budget_id': 1, 'is_outgoing': False}}
        path = BASE + f'/documents/{key}/invoice'
        blocked = self.client.post(path, headers=self.origin, json={**payload,
            'invoice': {**payload['invoice'], 'payment_method': 'direct_debit'}})
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertIn('payment_method', blocked.json()['detail']['field_errors'])
        result = self.client.post(path, headers=self.origin, json=payload)
        self.assertEqual(result.status_code, 201, result.text)
        with self.sessions() as db:
            invoice = db.get(Invoice, result.json()['invoice_id'])
            self.assertEqual(invoice.document_data['mailbox_source_id'], key)
            self.assertEqual(invoice.document_data['manual_discount']['percent'], '2.50')
            self.assertEqual(invoice.discount_days, 10)
            self.assertFalse(invoice.document_data['metadata'])

    def test_plain_pdfs_require_each_decision_and_preserve_separate_case(self):
        message = self.seed(extras=2)
        before = self.bundle()
        self.assertTrue(before['needs_review'])
        self.assertEqual([item['suggested_target_id'] for item in before['pending']], [self.ids['invoice.pdf']] * 2)
        self.assertEqual(self.convert().status_code, 409)
        self.assertEqual(self.resolve({}).status_code, 422)
        decisions = {self.ids['extra0.pdf']: self.ids['invoice.pdf'], self.ids['extra1.pdf']: self.ids['extra1.pdf']}
        result = self.resolve(decisions)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()['needs_review'])
        self.assertEqual(len(result.json()['originals']), 3)
        self.assertEqual(self.resolve(decisions, before).status_code, 409)
        self.assertEqual(self.convert(version=before['document']['version']).status_code, 409)
        self.assertEqual(self.convert('extra0.pdf').status_code, 409)
        self.assertEqual(self.convert().status_code, 201)
        with self.sessions() as db:
            self.assertEqual(db.get(InboxDocument, self.ids['extra1.pdf']).status, 'assigned')
            self.assertEqual(db.get(InboxMessage, message).status, 'review')
            self.assertEqual(db.query(InboxMailboxAction).count(), 0)

    def test_folder_shows_fixed_xml_even_when_opened_from_a_separate_pdf(self):
        self.seed(extras=1)
        bundle = self.bundle('extra0.pdf')
        main, extra = self.ids['invoice.pdf'], self.ids['extra0.pdf']
        self.assertEqual([(r['id'], r['related_to'], r['role']) for r in bundle['companions']],
                         [(self.ids['invoice.xml'], main, 'alternative')])
        self.assertEqual([r['id'] for r in bundle['pending']], [extra])
        result = self.resolve({extra: main}, bundle).json()
        self.assertEqual(result['document']['id'], main)
        self.assertFalse(result['companions'])
        self.assertEqual(len(result['originals']), 3)

    def seed_pdfa_failure(self):
        self.seed(extras=1, legacy=True)
        main, extra = self.ids['invoice.pdf'], self.ids['extra0.pdf']
        with self.sessions() as db:
            db.delete(db.get(InboxDocument, self.ids['invoice.xml']))
            row = db.get(InboxDocument, main)
            row.extracted = {**row.extracted, 'validation_report': {
                **row.extracted['validation_report'], 'scope': 'hybrid_pdf', 'status': 'ungueltig',
                'pdfa_valid': False, 'xml_valid': True, 'issues': [{'severity': 'error', 'code': 'PDF_A_NONCOMPLIANT'}]}}
            db.commit()
        return main, extra

    def test_pdf_can_attach_to_hybrid_needing_review_but_never_the_reverse(self):
        main, extra = self.seed_pdfa_failure()
        bundle = self.bundle('extra0.pdf')
        self.assertEqual({item['id'] for item in bundle['targets']}, {main, extra})
        pending = {item['id']: item for item in bundle['pending']}
        self.assertEqual(pending[extra]['suggested_target_id'], main)
        self.assertEqual(pending[main]['kind'], 'uncertain')
        self.assertNotIn('suggested_target_id', pending[main])
        self.assertEqual(self.resolve({main: extra, extra: extra}).status_code, 422)
        response = self.resolve({main: main, extra: main}, bundle)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['document']['id'], main)
        self.assertEqual(response.json()['document']['source_kind'], 'uncertain')
        self.assertFalse(response.json()['needs_review'])
        self.assertEqual(self.convert('extra0.pdf').status_code, 409)
        self.assertEqual(self.client.get(BASE + '/documents').json()['total'], 1)

    def test_pdfa_failure_requires_complete_valid_xml_and_no_other_errors_for_suggestion(self):
        main, extra = self.seed_pdfa_failure()
        with self.sessions() as db:
            row = db.get(InboxDocument, main)
            report = row.extracted['validation_report']
            for change in ({'xml_valid': False}, {'partial_profile': True}, {'input_sha256': 'other'},
                           {'issues_truncated': True},
                           {'issues': []}, {'issues': [{'severity': 'error', 'code': 'PDF_A_NOT_CONFIRMED'}]},
                           {'issues': [*report['issues'], {'severity': 'fatal', 'code': 'OTHER'}]},
                           {'issues': [*report['issues'], {'severity': 'exception', 'code': 'OTHER'}]},
                           {'issues': [*report['issues'], {'severity': 'error', 'code': 'OTHER'}]}):
                with self.subTest(change=change):
                    row.extracted = {**row.extracted, 'validation_report': {**report, **change}}
                    db.commit()
                    pending = {item['id']: item for item in self.bundle()['pending']}
                    self.assertNotIn('suggested_target_id', pending[extra])

    def test_pdfa_font_and_link_errors_only_affect_the_container(self):
        main, extra = self.seed_pdfa_failure()
        with self.sessions() as db:
            row = db.get(InboxDocument, main)
            row.extracted = {**row.extracted, 'validation_report': {
                **row.extracted['validation_report'], 'issues': [
                    {'severity': 'error', 'code': 'PDF_A_FONT_NOT_EMBEDDED'},
                    {'severity': 'error', 'code': 'PDF_A_LINK_FLAGS_MISSING'}]}}
            db.commit()
        pending = {item['id']: item for item in self.bundle()['pending']}
        self.assertEqual(pending[extra]['suggested_target_id'], main)
        self.assertEqual(pending[main]['kind'], 'uncertain')

    def test_multiple_invoices_or_conflicting_pdf_do_not_suggest_a_target(self):
        self.seed(extras=1, xml_changes={'rechnungsnummer': 'BUNDLE-2'})
        extra = self.ids['extra0.pdf']
        self.assertNotIn('suggested_target_id', self.bundle()['pending'][0])
        with self.sessions() as db:
            db.delete(db.get(InboxDocument, self.ids['invoice.xml']))
            row = db.get(InboxDocument, extra)
            row.extracted = {**row.extracted, 'pdf_hints': {'invoice_number': 'OTHER'}}
            db.commit()
        self.assertNotIn('suggested_target_id', self.bundle()['pending'][0])
        self.assertEqual(self.resolve({extra: self.ids['invoice.pdf']}).status_code, 200)

    def test_suggestion_does_not_override_another_budget_or_rule_conflict(self):
        self.seed(extras=1)
        with self.sessions() as db:
            row = db.get(InboxDocument, self.ids['extra0.pdf'])
            row.budget_id = 2
            db.commit()
            self.assertNotIn('suggested_target_id', self.bundle()['pending'][0])
            row.budget_id = None
            row.extracted = {**row.extracted, 'rule_conflict': True}
            db.commit()
        self.assertNotIn('suggested_target_id', self.bundle()['pending'][0])

    def test_existing_budget_needs_confirmation_even_when_the_invoice_has_none(self):
        self.seed(extras=1)
        main, extra = self.ids['invoice.pdf'], self.ids['extra0.pdf']
        choice = {extra: main}
        for budget in (2, None):
            with self.sessions() as db:
                for key in (main, self.ids['invoice.xml']):
                    doc = db.get(InboxDocument, key)
                    doc.budget_id, doc.status = budget, 'assigned' if budget else 'new'
                    doc.version += 1
                db.commit()
            before = self.bundle()
            self.assertNotIn('suggested_target_id', before['pending'][0])
            self.assertEqual(before['pending'][0]['budget_id'], 1)
            self.assertEqual(self.resolve(choice, before).status_code, 422)
            self.assertEqual(self.resolve(choice, before, {extra: extra}).status_code, 422)
            self.assertEqual(self.bundle('extra0.pdf')['document']['budget_id'], 1)
        saved = self.resolve(choice, before, choice)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.detach(extra, before).status_code, 409)
        self.assertEqual(self.detach(self.ids['invoice.xml']).status_code, 409)
        self.assertEqual(self.detach(extra).status_code, 200)
        restored = self.bundle('extra0.pdf')['document']
        self.assertEqual((restored['related_to'], restored['status'], restored['budget_id']), (None, 'assigned', 1))
        self.assertFalse(restored['needs_attachment_review'])
        self.assertEqual(self.detach(extra).status_code, 409)

    def test_detach_keeps_identical_copies_in_one_case(self):
        self.seed(extras=2)
        main, first, second = (self.ids[name] for name in ('invoice.pdf', 'extra0.pdf', 'extra1.pdf'))
        with self.sessions() as db:
            a, b = db.get(InboxDocument, first), db.get(InboxDocument, second)
            b.content, b.sha256, b.extracted = a.content, a.sha256, a.extracted
            auto_group([a, b])
            db.commit()
        primary, copy = sorted([first, second])
        self.assertEqual(self.resolve({primary: main}).status_code, 200)
        self.assertEqual(self.detach(copy).status_code, 200)
        group = self.bundle('extra0.pdf')
        self.assertEqual(group['primary_id'], primary)
        self.assertEqual({r['id']: r['role'] for r in group['originals']}, {primary: 'primary', copy: 'alternative'})

    def test_only_secretary_can_detach_and_never_after_conversion(self):
        self.seed(extras=1)
        extra = self.ids['extra0.pdf']
        saved = self.resolve({extra: self.ids['invoice.pdf']}).json()
        self.assertEqual([r['id'] for r in saved['originals'] if r['can_detach']], [extra])
        self.local_session(roles=['treasurer'], username='treasurer', subject='treasurer')
        self.assertEqual(self.detach(extra, saved).status_code, 403)
        self.local_session(roles=['secretary'], username='secretary2', subject='secretary2')
        self.assertEqual(self.convert().status_code, 201)
        self.assertFalse(any(r['can_detach'] for r in self.bundle()['originals']))
        self.assertEqual(self.detach(extra).status_code, 409)

    def test_pdf_hints_can_veto_suggestions_even_if_the_number_matches(self):
        self.seed(extras=1)
        main, extra = self.ids['invoice.pdf'], self.ids['extra0.pdf']
        with self.sessions() as db:
            row = db.get(InboxDocument, main)
            row.extracted = {**row.extracted, 'metadata': {**META, 'ust_idnr': 'DE 111111111'}}
            pdf = db.get(InboxDocument, extra)
            same = dict(invoice_number='BUNDLE-1', amount='100.0000', currency='eur',
                        vat_id='DE111111111', supplier_name=' example  SUPPLIER ', invoice_date='2026-10-23')
            pdf.extracted = {**pdf.extracted, 'pdf_hints': same}
            db.commit()
            self.assertEqual(self.bundle()['pending'][0]['suggested_target_id'], main)
            for key, value in [('supplier_name', 'Other'), ('vat_id', 'DE222222222'), ('amount', '100.01'),
                               ('currency', 'USD'), ('invoice_date', '2026-10-24'), ('amount', 'invalid')]:
                with self.subTest(key=key, value=value):
                    pdf.extracted = {**pdf.extracted, 'pdf_hints': {**same, key: value}}
                    db.commit()
                    pending = self.bundle()['pending'][0]
                    self.assertNotIn('suggested_target_id', pending)
                    self.assertIn('eigene Rechnung', pending['assignment_warning'])
        self.assertEqual(self.resolve({extra: main}).status_code, 200)

    def test_recheck_restores_verified_reference_rules_and_respects_human_assignments(self):
        self.seed(extras=1, legacy=True)
        main = self.ids['invoice.pdf']
        metadata = {**META, 'kundennummer': 'X123', 'bestellnummer': 'Z123'}
        async def validated(data, filename):
            return checked(data, filename, metadata)
        with self.sessions() as db:
            db.delete(db.get(InboxDocument, self.ids['invoice.xml']))
            row = db.get(InboxDocument, main)
            db.get(InboxMessage, row.message_id).sender = 'mail@example.org'
            rule = InboxRule(id=str(uuid4()), label='Buyer', buyer_reference='X123', budget_id=1,
                             sender='mail@example.org', active=True, version=1, created_at=utcnow())
            db.add(rule)
            for mode in ('single', 'manual', 'unassigned', 'conflict'):
                with self.subTest(mode=mode):
                    db.refresh(row)
                    row.budget_id, row.status, row.assignment_rule_id = None, 'new', None
                    row.extracted = {'validation_error': 'DOCUMENT_CHECK_UNAVAILABLE'}
                    if mode == 'manual':
                        row.budget_id, row.status = 2, 'assigned'
                        row.extracted['last_assignment'] = {'to_budget_id': 2}
                    if mode == 'unassigned':
                        row.extracted['last_assignment'] = {'to_budget_id': None}
                    if mode == 'conflict':
                        db.add(InboxRule(id=str(uuid4()), label='Order', order_reference='Z123',
                                         budget_id=2, active=True, version=1, created_at=utcnow()))
                    db.commit()
                    with patch('api.inbox_bundles.check_incoming', side_effect=validated):
                        result = self.client.post(BASE + f'/documents/{main}/bundle/recheck', headers=self.origin,
                                                  json={'version': row.version})
                    self.assertEqual(result.status_code, 200, result.text)
                    body = result.json()
                    db.refresh(row)
                    self.assertEqual(body['document']['buyer_reference'], 'X123')
                    self.assertEqual(row.budget_id, {'single': 1, 'manual': 2}.get(mode))
                    self.assertEqual(row.assignment_rule_id, rule.id if mode == 'single' else None)
                    self.assertEqual(body['document']['rule_conflict'], mode == 'conflict')
                    self.assertEqual('suggested_target_id' in body['pending'][0], mode == 'single')

    def test_retry_technical_failure_rechecks_before_offering_plain_pdf(self):
        self.seed(extras=1)
        extra, main = self.ids['extra0.pdf'], self.ids['invoice.pdf']
        with self.sessions() as db:
            db.get(InboxDocument, extra).extracted = {'validation_error': 'DOCUMENT_CHECK_UNAVAILABLE'}
            db.commit()
        before = self.bundle()
        self.assertTrue(before['pending'][0]['can_retry'])
        self.assertEqual(self.resolve({extra: main}).status_code, 422)
        url = BASE + f'/documents/{extra}/bundle/recheck'
        version = {'version': before['versions'][extra]}
        result = self.client.post(url, headers=self.origin, json=version)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['pending'][0]['suggested_target_id'], main)
        self.assertFalse(result.json()['pending'][0]['can_retry'])
        self.assertEqual(self.client.post(url, headers=self.origin, json=version).status_code, 409)
        self.assertEqual(self.resolve({extra: main}, before).status_code, 409)
        self.assertEqual(self.resolve({extra: main}).status_code, 200)

    def test_attachment_cycles_and_foreign_targets_rejected(self):
        self.seed(extras=2)
        a, b = self.ids['extra0.pdf'], self.ids['extra1.pdf']
        self.assertEqual(self.resolve({a: b, b: a}).status_code, 422)
        self.assertEqual(self.resolve({a: str(uuid4()), b: b}).status_code, 422)

    def test_nonsecretary_cannot_decide_or_see_unrelated_attachments(self):
        self.seed(extras=1)
        with self.sessions() as db:
            db.get(InboxDocument, self.ids['extra0.pdf']).budget_id = 2
            db.commit()
        user = self.local_session(roles=[], username='responsible', subject='responsible')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=user, org_unit_id=1, responsible=True)); db.commit()
        response = self.bundle()
        self.assertTrue(response['needs_review'])
        self.assertTrue(response['can_choose'])
        self.assertEqual(response['pending'], [])
        self.assertEqual(response['targets'], [])
        self.assertEqual(response['companions'], [])
        self.assertNotIn('extra0.pdf', str(response))
        self.assertEqual(self.resolve({}).status_code, 403)
        url = BASE + f'/documents/{self.ids["extra0.pdf"]}/bundle/recheck'
        self.assertEqual(self.client.post(url, headers=self.origin, json={'version': 1}).status_code, 403)
        self.assertEqual(self.convert().status_code, 409)

    def test_legacy_prepare_prefers_zugferd_and_reconciles_the_queue(self):
        self.seed(legacy=True)
        response = self.client.post(BASE + f'/documents/{self.ids["invoice.xml"]}/bundle/prepare',
            headers=self.origin, json={'version': 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['document']['id'], self.ids['invoice.pdf'])
        self.assertEqual(self.client.get(BASE + '/documents').json()['total'], 1)

    def test_conflicting_structured_documents_stay_separate(self):
        self.seed(xml_changes={'zahlbetrag': '90'})
        self.assertEqual(self.client.get(BASE + '/documents').json()['total'], 2)
        self.assertEqual(len(self.bundle()['originals']), 1)

    def switch(self, invoice_id, *, version=1, filename='invoice.xml'):
        return self.client.put(BASE + f'/invoices/{invoice_id}/source', headers={**self.origin, 'If-Match': str(version)},
            json={'document_id': self.ids[filename], 'reviewed': True, 'reason': 'Use supplied XML original'})

    def test_source_switch_atomic_reversible_audited_and_budget_unchanged(self):
        self.seed()
        result = self.convert()
        self.assertEqual(result.status_code, 201, result.text)
        invoice_id = result.json()['invoice_id']
        result = self.switch(invoice_id)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.switch(invoice_id, filename='invoice.pdf').status_code, 409)
        with self.sessions() as db:
            invoice = db.get(Invoice, invoice_id)
            self.assertIsNone(invoice.file_blob)
            self.assertTrue(invoice.xml_blob)
            self.assertEqual(invoice.document_data['mailbox_source_id'], self.ids['invoice.xml'])
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('900'))
            event = db.query(AuditEvent).filter_by(action='invoice.source_changed').one()
            self.assertEqual(event.data['document_data']['source_change']['from_filename'], 'invoice.pdf')
        self.assertEqual(self.switch(invoice_id, version=2, filename='invoice.pdf').status_code, 200)

    def test_switch_responsible_only_and_locked_after_approval(self):
        self.seed()
        invoice_id = self.convert().json()['invoice_id']
        user = self.local_session(roles=[], username='member', subject='member')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=user, org_unit_id=1, responsible=False)); db.commit()
        self.assertEqual(self.switch(invoice_id).status_code, 403)
        with self.sessions() as db:
            db.query(UserOrgUnit).filter_by(user_id=user).one().responsible = True
            db.commit()
        self.assertEqual(self.switch(invoice_id).status_code, 200)
        with self.sessions() as db:
            db.add(Workflows(invoice_id=invoice_id, step_id='BUDGET_APPROVAL', step_position=99,
                description='Approved', action='Approved', responsible='Responsible', completed=True,
                completed_by=user, completed_at=utcnow()))
            db.commit()
        result = self.switch(invoice_id, version=2, filename='invoice.pdf')
        self.assertEqual(result.status_code, 409, result.text)
        self.assertFalse(self.client.get(BASE + f'/invoices/{invoice_id}/originals').json()['can_switch'])

    def test_access_rechecked_after_slow_source_validation_and_download_follows_invoice_budget(self):
        self.seed()
        invoice_id = self.convert().json()['invoice_id']
        user = self.local_session(roles=[], username='responsible', subject='responsible')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=user, org_unit_id=1, responsible=True)); db.commit()
        async def change_budget(data, filename):
            with self.sessions() as db:
                db.get(Invoice, invoice_id).budget_id = 2; db.commit()
            return checked(data, filename)
        with patch('api.inbox_bundles.check_incoming', side_effect=change_budget):
            self.assertEqual(self.switch(invoice_id).status_code, 403)
        self.assertEqual(self.client.get(BASE + f'/invoices/{invoice_id}/originals/{self.ids["invoice.pdf"]}/file').status_code, 403)
        self.assertEqual(self.client.get(BASE + f'/documents/{self.ids["invoice.pdf"]}/file').status_code, 404)

    def test_assignment_and_dismissal_apply_to_all_variants(self):
        self.seed()
        doc = self.bundle()['document']
        result = self.client.put(BASE + f'/documents/{doc["id"]}/assignment', headers=self.origin,
            json={'version': doc['version'], 'budget_id': 2, 'reason': 'Correct budget'})
        self.assertEqual(result.status_code, 200, result.text)
        with self.sessions() as db:
            self.assertEqual({d.budget_id for d in db.query(InboxDocument)}, {2})
        result = self.client.post(BASE + f'/documents/{doc["id"]}/ignore', headers=self.origin,
            json={'version': result.json()['version'], 'reason': 'No invoice required'})
        self.assertEqual(result.status_code, 200, result.text)
        with self.sessions() as db:
            self.assertEqual({d.status for d in db.query(InboxDocument)}, {'ignored'})

    def test_initial_checks_repeat_but_the_old_evidence_survives_in_audit(self):
        self.seed()
        invoice_id = self.convert().json()['invoice_id']
        with self.sessions() as db:
            step = db.query(Workflows).filter_by(invoice_id=invoice_id).order_by(Workflows.step_position).first()
            step.step_id = 'SEND2CHECK'
            step.completed, step.completed_by, step.completed_at = True, self.admin_id, utcnow()
            db.commit()
        response = self.switch(invoice_id)
        self.assertEqual(response.status_code, 200, response.text)
        with self.sessions() as db:
            self.assertFalse(any(s.completed for s in db.query(Workflows).filter_by(invoice_id=invoice_id)))
            evidence = db.query(AuditEvent).filter_by(action='invoice.source_changed').one().data['document_data']['source_change']['previous_checks']
            self.assertEqual(evidence[0]['step_id'], 'SEND2CHECK')
            self.assertEqual(evidence[0]['actor_id'], self.admin_id)

    def test_failed_source_revalidation_rolls_back_original_budget_and_audit(self):
        self.seed()
        invoice_id = self.convert().json()['invoice_id']
        async def conflict(data, filename):
            return checked(data, filename, {**META, 'zahlbetrag': '1.00'})
        with patch('api.inbox_bundles.check_incoming', side_effect=conflict):
            self.assertEqual(self.switch(invoice_id).status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.get(Invoice, invoice_id).version, 1)
            self.assertTrue(db.get(Invoice, invoice_id).file_blob)
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('900'))
            self.assertEqual(db.query(AuditEvent).filter_by(action='invoice.source_changed').count(), 0)

    def test_approval_during_source_validation_wins_and_prevents_switch(self):
        self.seed()
        invoice_id = self.convert().json()['invoice_id']
        async def approve(data, filename):
            with self.sessions() as db:
                db.add(Workflows(invoice_id=invoice_id, step_id='BUDGET_APPROVAL', step_position=99,
                    description='Approved', action='Approved', responsible='Responsible', completed=True,
                    completed_by=self.admin_id, completed_at=utcnow()))
                db.get(Invoice, invoice_id).version += 1
                db.commit()
            return checked(data, filename)
        with patch('api.inbox_bundles.check_incoming', side_effect=approve):
            self.assertEqual(self.switch(invoice_id).status_code, 409)
        with self.sessions() as db:
            self.assertTrue(db.get(Invoice, invoice_id).file_blob)
            self.assertTrue(db.query(Workflows).filter_by(invoice_id=invoice_id, step_id='BUDGET_APPROVAL').one().completed)
