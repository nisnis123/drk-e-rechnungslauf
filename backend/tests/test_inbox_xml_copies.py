"""A second CII rendition may be evidence, never automatic approval."""
from copy import deepcopy
from email.message import EmailMessage
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_inbox_bundles as bundles
import test_mailbox
from core.einvoice_extract import EN16931, NS, XRECHNUNG_3, cii_digest
from core.inbox_xml_migration import candidates, reconcile_message
from core.mailbox_cases import auto_group, unresolved
from core.mailbox_import import acquire, store
from core.mailbox_parse import invoice_digest
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMailboxAction
from models.provisioning import SecurityEvent

BASE = test_mailbox.INBOX
PDF = b'%PDF-synthetic'
EMBEDDED = f"""<rsm:CrossIndustryInvoice xmlns:rsm="{NS['rsm']}" xmlns:ram="{NS['ram']}">
<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>
<ram:ID>{EN16931}</ram:ID>
</ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
<rsm:ExchangedDocument><ram:ID>BUNDLE-1</ram:ID></rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
<ram:IncludedSupplyChainTradeLineItem><ram:Name>Material</ram:Name></ram:IncludedSupplyChainTradeLineItem>
<ram:ApplicableHeaderTradeSettlement><ram:IBANID>DE00</ram:IBANID>
<ram:SpecifiedTradePaymentTerms><ram:Description>30 Tage netto</ram:Description></ram:SpecifiedTradePaymentTerms>
<ram:GrandTotalAmount currencyID="EUR">100.00</ram:GrandTotalAmount></ram:ApplicableHeaderTradeSettlement>
</rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>""".encode()
XML = EMBEDDED.replace(EN16931.encode(), XRECHNUNG_3.encode()).replace(b'netto<', b'netto\n  <')


def sample(data, filename):
    doc = bundles.checked(data, filename)
    pdf = filename.endswith('.pdf')
    doc.xml = EMBEDDED if pdf else data
    doc.report.update(status='ungueltig', scope='hybrid_pdf' if pdf else 'xml', engine='Mustang' if pdf else 'KoSIT',
                      xml_valid=pdf, pdfa_valid=False if pdf else None, issues_truncated=False,
                      issues=[{'severity': 'error', 'code': 'PDF_A_FONT_NOT_EMBEDDED' if pdf else 'BR-DE-15',
                               'message': 'Synthetic format finding'}])
    return doc


class CopyTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    local_session = test_mailbox.MailboxTests.local_session
    setUp = test_mailbox.MailboxTests.setUp
    convert = bundles.BundleTests.convert
    bundle = bundles.BundleTests.bundle

    def imported(self, legacy=False):
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        mail = EmailMessage()
        mail['Subject'] = 'Synthetische Rechnung'
        mail.set_content('Synthetisches Testbeispiel')
        for ext, data in [('xml', XML), ('pdf', PDF)]:
            mail.add_attachment(data, maintype='application', subtype=ext, filename='invoice.' + ext)
        config, lease, _ = acquire()
        with patch('core.mailbox_import.check_incoming', side_effect=sample), patch(
                'core.mailbox_import.invoice_digest', side_effect=(lambda _: None) if legacy else invoice_digest):
            message = store(config, lease, 'synthetic', mail.as_bytes())
        self.enterContext(patch('api.inbox.check_incoming', side_effect=sample))
        with self.sessions() as db:
            rows = db.query(InboxDocument).filter_by(message_id=message).all()
            self.ids = {r.filename: r.id for r in rows}
            self.assertEqual(len(rows), 2)
            if legacy:
                for row in rows:
                    row.extracted = {**row.extracted, 'attachment_decision': {'target_id': row.id}}
                db.commit()
        return message

    def test_import_pdf_first_even_if_xml_arrived_first(self):
        self.imported()
        listing = self.client.get(BASE + '/documents').json()
        self.assertEqual(listing['total'], 1)
        self.assertEqual(listing['items'][0]['duplicate_documents'], [])
        bundle = self.bundle()
        self.assertFalse(bundle['needs_review'])
        self.assertEqual(bundle['primary_id'], self.ids['invoice.pdf'])
        self.assertEqual(next(d for d in bundle['originals'] if d['filename'].endswith('.xml'))['role'], 'supporting')
        self.assertEqual(self.convert('invoice.xml').status_code, 409)
        result = self.convert()
        self.assertEqual(result.status_code, 201, result.text)
        self.assert_linked(result.json()['invoice_id'])

    def assert_linked(self, key):
        originals = self.client.get(BASE + f'/invoices/{key}/originals').json()
        self.assertEqual(len(originals['items']), 2)
        self.assertEqual(originals['active_id'], self.ids['invoice.pdf'])
        xml = next(r for r in originals['items'] if r['filename'].endswith('.xml'))
        self.assertFalse(xml['selectable'])
        self.assertEqual(xml['role'], 'supporting')
        self.assertEqual(self.client.get(BASE + f"/invoices/{key}/originals/{xml['id']}/file").content, XML)
        with self.sessions() as db:
            invoice = db.query(Invoice).one()
            self.assertEqual((invoice.file_blob, invoice.xml_blob), (PDF, EMBEDDED))
            self.assertEqual(invoice.validation_report['status'], 'ungueltig')
            self.assertEqual(db.get(Budget, 1).remaining_amount, 900)
            self.assertEqual(db.query(InboxMailboxAction).count(), 1)

    def test_dismissal_clears_active_notice_then_reconciliation_is_audited_and_idempotent(self):
        message = self.imported(legacy=True)
        result = self.convert()
        self.assertEqual(result.status_code, 201, result.text)
        key = result.json()['invoice_id']
        path = '/api/v1/invoices/' + key
        xml_id = self.ids['invoice.xml']
        before = self.client.get(path).json()
        self.assertEqual([r['id'] for r in before['duplicate_documents']], [xml_id])
        response = self.client.post(BASE + f'/documents/{xml_id}/ignore', headers=self.origin, json={
            'version': 1, 'reason': 'Dublette der erfassten Rechnung'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get(path).json()['duplicate_documents'], [])
        with self.sessions() as db:
            self.assertIn(message, candidates(db))
            self.assertEqual(reconcile_message(db, message), 1)
            db.commit()
            self.assertNotIn(message, candidates(db))
            self.assertEqual(reconcile_message(db, message), 0)
            db.commit()
            log = db.query(SecurityEvent).filter_by(action='inbox.xml_copy_linked').one()
            self.assertEqual(log.details['previous_status'], 'ignored')
            self.assertEqual(log.details['invoice_id'], key)
            self.assertEqual(db.get(InboxDocument, xml_id).invoice_id, key)
            self.assertEqual(db.query(SecurityEvent).filter_by(action='inbox.ignored').count(), 1)
        self.assertEqual(self.client.get(path).json()['version'], before['version'])
        self.assert_linked(key)

    def test_old_open_pair_is_reconciled_without_approval(self):
        message = self.imported(legacy=True)
        with self.sessions() as db:
            for r in db.query(InboxDocument):
                r.extracted = {k: v for k, v in r.extracted.items() if k != 'attachment_decision'}
            db.commit()
            self.assertEqual(reconcile_message(db, message), 1)
            db.commit()
            self.assertFalse(unresolved(db.query(InboxDocument).all()))
            self.assertEqual(db.query(Invoice).count(), 0)
        self.assertEqual(self.convert().status_code, 201)

    def test_existing_decisions_and_changed_originals_are_not_overwritten(self):
        message = self.imported(legacy=True)
        with self.sessions() as db:
            self.assertEqual(reconcile_message(db, message), 0)
            db.rollback()
            xml = db.get(InboxDocument, self.ids['invoice.xml'])
            xml.extracted = {k: v for k, v in xml.extracted.items() if k != 'attachment_decision'}
            xml.content = XML.replace(b'DE00', b'DE11')
            db.commit()
            self.assertEqual(reconcile_message(db, message), 0)
            self.assertIsNone(db.get(InboxDocument, self.ids['invoice.xml']).related_to)

    def test_multiple_candidates_are_not_chosen_by_order(self):
        self.imported(legacy=True)
        with self.sessions() as db:
            pdf = db.get(InboxDocument, self.ids['invoice.pdf'])
            xml = db.get(InboxDocument, self.ids['invoice.xml'])
            for row in (pdf, xml):
                row.extracted.pop('attachment_decision')
                row.extracted['cii_digest'] = cii_digest(EMBEDDED)
            other = InboxDocument(id=str(uuid4()), message_id=pdf.message_id, status='new',
                media_type=pdf.media_type, sha256=sha256(PDF + b'2').hexdigest(), extracted=deepcopy(pdf.extracted))
            other.extracted['validation_report']['input_sha256'] = other.sha256
            self.assertFalse(auto_group([other, xml, pdf]))
            self.assertIsNone(xml.related_to)
            other.extracted['cii_digest'] = cii_digest(EMBEDDED.replace(b'DE00', b'DE22'))
            self.assertEqual(len(auto_group([xml, other, pdf])), 1)
            self.assertEqual(xml.related_to, pdf.id)
            self.assertIsNone(other.related_to)

    def test_unrelated_data_and_incomplete_checks_never_qualify(self):
        self.imported(legacy=True)
        with self.sessions() as db:
            pdf = db.get(InboxDocument, self.ids['invoice.pdf'])
            xml = db.get(InboxDocument, self.ids['invoice.xml'])
            for row in (pdf, xml):
                row.extracted.pop('attachment_decision')
                row.extracted['cii_digest'] = cii_digest(EMBEDDED)
            baseline = [deepcopy(row.extracted) for row in (pdf, xml)]
            for row, changes in [(pdf, {'partial_profile': True}), (pdf, {'xml_valid': False}),
                    (pdf, {'issues_truncated': True}), (pdf, {'input_sha256': 'other'}),
                    (xml, {'issues_truncated': True}), (xml, {'engine': 'Other'}),
                    (xml, {'issues': [{'severity': 'error', 'code': 'BR-DE-15'},
                                     {'severity': 'error', 'code': 'BR-DE-16'}]})]:
                pdf.extracted, xml.extracted = deepcopy(baseline)
                row.extracted['validation_report'].update(changes)
                self.assertEqual(auto_group([xml, pdf]), [])
                self.assertIsNone(xml.related_to)
            pdf.extracted, xml.extracted = deepcopy(baseline)
            pdf.budget_id, xml.budget_id = 1, 2
            self.assertFalse(auto_group([xml, pdf]))
            xml.budget_id = 1
            xml.extracted['rule_conflict'] = True
            self.assertFalse(auto_group([xml, pdf]))
            xml.extracted.pop('rule_conflict')
            xml.message_id = 'another'
            self.assertFalse(auto_group([xml, pdf]))
            xml.message_id = pdf.message_id
            xml.extracted['validation_report'].update(status='gueltig', xml_valid=True, issues=[])
            self.assertEqual(len(auto_group([xml, pdf])), 1)

    def test_tampered_copy_cannot_be_converted(self):
        self.imported()
        with self.sessions() as db:
            db.get(InboxDocument, self.ids['invoice.xml']).content = XML + b' '
            db.commit()
        self.assertEqual(self.convert().status_code, 409)


class DigestTests(TestCase):
    def test_only_profile_and_trailing_payment_whitespace_are_normalized(self):
        proof = cii_digest(EMBEDDED)
        self.assertIsNotNone(proof)
        self.assertNotEqual(sha256(EMBEDDED).digest(), sha256(XML).digest())
        self.assertEqual(cii_digest(XML), proof)
        for key in [b'DE00', b'100.00', b'EUR', b'Material', b'30 Tage netto', b'BUNDLE-1']:
            self.assertNotEqual(cii_digest(XML.replace(key, key+b'1')), proof)
        self.assertIsNone(cii_digest(XML.replace(b'xrechnung_3.0', b'unknown')))
