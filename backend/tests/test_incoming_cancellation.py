"""Supplier reversal matching, treasury refunds, journal totals and immutable evidence."""
from copy import deepcopy
from datetime import date,datetime
from decimal import Decimal
import hashlib
from uuid import uuid4
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import database
import test_workflow_policy_v2
from api.invoices import create_invoice_record,update_budget_remaining_amount
from core.browser_sessions import get_configuration
from core.einvoice_extract import extract_xml
from core.incoming_cancellation import register,import_cancellations,queue_notifications
from core.incoming_documents import IncomingDocument
from core.incoming_check_cache import pack
from core.invoice_document import InvoiceDocument,cancellation_document
from core.invoice_xml import ubl,cii
from core.mailbox_cases import message_documents
from core.notification_recipients import Recipient
from models.audit import BudgetEntry
from models.budget import Budget
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice,InvoiceStatus
from models.mailbox import InboxMessage,InboxDocument
from models.notifications import NotificationEvent
from models.workflows import Workflows
from models.user_org_unit import UserOrgUnit
from schema.invoice import InvoiceCreate
from tests.invoice_samples import invoice_data


def checked_document(doc,serializer=ubl,*,suffix=b''):
    xml = serializer(doc) + suffix
    report = dict(status='gueltig',scope='xml',xml_valid=True,partial_profile=False,
        input_sha256=hashlib.sha256(xml).hexdigest(),report_sha256='a'*64,validator_manifest_sha256='b'*64)
    return IncomingDocument(xml,'synthetic-storno.xml','.xml',xml,extract_xml(xml)['metadaten'],report,'UBL')


class IncomingCancellationTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.tearDownClass.__func__)
    headers = test_workflow_policy_v2.WorkflowPolicyV2Tests.headers
    setUp = test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp

    def original(self,*,closed=False,rejected=False,document=None):
        with database.SessionLocal() as db:
            doc = document or InvoiceDocument(**invoice_data(rechnungsnummer=f'ORIGINAL-{db.query(Invoice).count()+1}'))
            checked = checked_document(doc)
            record = checked.record(InvoiceCreate(invoice_number=doc.rechnungsnummer,is_outgoing=False,
                description='Synthetic service',amount=doc.gross,budget_id=1),None)
            invoice = create_invoice_record(db,record,1,**checked.persistence(None))
            if closed:
                invoice.status,invoice.is_archived = InvoiceStatus.PAID,True
                db.add(Workflows(invoice_id=invoice.id,step_id='PAID',step_position=100,responsible='Kassier',
                    description='Synthetic payment',action='',completed=True,completed_by=2,completed_at=datetime(2026,10,21)))
            if rejected:
                invoice.status,invoice.is_archived = InvoiceStatus.REJECTED,True
                update_budget_remaining_amount(db,1,-invoice.amount,invoice.id)
            db.commit()
            return invoice.id,doc

    def storno(self,doc,**changes):
        reversal = cancellation_document(doc,'STORNO-'+doc.rechnungsnummer,date(2026,11,5))
        if changes:
            data = reversal.model_dump(mode='json'); data.update(changes)
            reversal = InvoiceDocument.model_validate(data)
        return checked_document(reversal)

    def receive(self,checked,**values):
        with database.SessionLocal() as db:
            get_configuration(db,locked=True)
            case = register(db,checked,**values)
            db.commit()
            return case.id

    def remaining(self):
        with database.SessionLocal() as db:
            return db.get(Budget,1).remaining_amount

    def read(self,id,username='treasurer',roles=None):
        result = self.client.get(f'/api/v1/incoming-cancellations/{id}',headers=self.headers(username,roles))
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def refund(self,id,*,username='treasurer',roles=None,**changes):
        c = self.read(id)
        command = dict(version=c['version'],expected_invoice_version=c['original_invoice_version'],confirmed=True,
            received=True,amount=c['amount'],booking_date='2026-11-05',reason='Synthetic bank statement confirms full repayment.')
        command.update(changes)
        return self.client.post(f'/api/v1/incoming-cancellations/{id}/confirm-refund',headers=self.headers(username,roles),json=command)

    def test_ubl_cii_and_multiple_references_are_preserved_as_exact_metadata(self):
        doc = InvoiceDocument(**invoice_data())
        reversal = cancellation_document(doc,'STORNO',date(2026,11,5))
        for serializer in [ubl,cii]:
            meta = extract_xml(serializer(reversal))['metadaten']
            self.assertEqual(meta['bezugsrechnung'],doc.rechnungsnummer)
            self.assertEqual(meta['bezugsrechnungsdatum'],doc.rechnungsdatum.isoformat())
            self.assertEqual(meta['bezugsrechnungen'],[{'nummer':doc.rechnungsnummer,'datum':doc.rechnungsdatum.isoformat()}])
        from lxml import etree
        root = etree.fromstring(ubl(reversal))
        ref = root.find('{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}BillingReference')
        root.append(deepcopy(ref))
        meta = extract_xml(etree.tostring(root))['metadaten']
        self.assertEqual(len(meta['bezugsrechnungen']),2)
        self.assertNotIn('bezugsrechnung',meta)

    def test_full_storno_ends_open_process_releases_binding_and_keeps_original(self):
        id,doc = self.original()
        before = self.remaining()
        with database.SessionLocal() as db:
            original = db.get(Invoice,id)
            source = (original.xml_blob,deepcopy(original.document_data))
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.remaining(),before+doc.gross)
        with database.SessionLocal() as db:
            original = db.get(Invoice,id)
            self.assertEqual(original.status,InvoiceStatus.REJECTED)
            self.assertTrue(original.is_archived)
            self.assertEqual((original.xml_blob,original.document_data),source)
            self.assertEqual(db.get(IncomingCancellation,case_id).state,'closed')
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=id,step_id='SUPPLIER_CANCELLED').count(),1)
            self.assertTrue(db.query(Workflows).filter_by(invoice_id=id,completed=False).count())
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/paid',headers={**self.headers('treasurer'),'If-Match':str(self.read(case_id)['original_invoice_version'])})
        self.assertEqual(response.status_code,409,response.text)

    def test_same_number_from_two_suppliers_matches_only_the_correct_original(self):
        first_id, doc = self.original()
        other_doc = InvoiceDocument.model_validate({**doc.model_dump(),
            'lieferant_name': 'Another independent supplier', 'ust_idnr': 'DE987654321'})
        other_id, _ = self.original(document=other_doc)
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(IncomingCancellation, case_id).original_invoice_id, first_id)
            self.assertEqual(db.get(Invoice, first_id).status, InvoiceStatus.REJECTED)
            self.assertNotEqual(db.get(Invoice, other_id).status, InvoiceStatus.REJECTED)
        self.assertEqual(self.remaining(), before + doc.gross)

    def test_supplier_storno_with_two_matching_attempts_requires_manual_assignment(self):
        _, doc = self.original(rejected=True)
        new_id, _ = self.original(document=doc)
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        with database.SessionLocal() as db:
            self.assertEqual(db.get(IncomingCancellation, case_id).state, 'review')
            self.assertIsNone(db.get(IncomingCancellation, case_id).original_invoice_id)
            self.assertNotEqual(db.get(Invoice, new_id).status, InvoiceStatus.REJECTED)
        self.assertEqual(self.remaining(), before)

    def test_paid_original_opens_new_treasury_task_and_only_confirmed_refund_credits_budget(self):
        id,doc = self.original(closed=True)
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.remaining(),before)
        case = self.read(case_id)
        self.assertEqual(case['state'],'refund_pending')
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).status,InvoiceStatus.PAID)
        for username,roles in [('member',[]),('admin',['admin'])]:
            denied = self.refund(case_id,username=username,roles=roles)
            self.assertEqual(denied.status_code,403,denied.text)
            self.assertEqual(self.remaining(),before)
        workspace = self.client.get('/api/v1/workspace',headers=self.headers('treasurer')).json()
        self.assertIn(case_id,[t.get('incoming_cancellation_id') for t in workspace['tasks']['items']])
        owners = self.client.get('/api/v1/workspace',headers=self.headers('member',[])).json()
        self.assertNotIn(case_id,[t.get('incoming_cancellation_id') for t in owners['tasks']['items']])
        partial = self.refund(case_id,amount='118.99')
        self.assertEqual(partial.status_code,422,partial.text)
        response = self.refund(case_id)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.remaining(),before+doc.gross)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).status,InvoiceStatus.PAID)
            self.assertEqual(db.get(IncomingCancellation,case_id).state,'refunded')
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=id,reason='invoice.refund_received').count(),1)
        self.assertEqual(self.refund(case_id).status_code,409)
        journal = self.client.get('/api/v1/budgets/1/journal?source=refund',headers=self.headers('treasurer'))
        self.assertEqual(journal.status_code,200,journal.text)
        self.assertEqual(Decimal(str(journal.json()['items'][0]['amount'])),Decimal('-119'))
        self.assertEqual(journal.json()['items'][0]['invoice_id'],id)
        self.assertEqual(Decimal(str(journal.json()['paid_expense_total'])),0)

    def test_closed_unpaid_case_requires_treasury_review_without_a_second_credit(self):
        id,doc = self.original(rejected=True)
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.read(case_id)['state'],'refund_pending')
        self.assertEqual(self.refund(case_id).status_code,409)
        result = self.refund(case_id,received=False,amount=None,booking_date=None)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['state'],'no_refund')
        self.assertEqual(self.remaining(),before)

    def test_duplicate_files_and_alternative_xml_carriers_never_release_money_twice(self):
        id,doc = self.original(closed=True)
        checked = self.storno(doc)
        case_id = self.receive(checked)
        self.assertEqual(self.receive(checked),case_id)
        duplicate = checked_document(cancellation_document(doc,'STORNO-'+doc.rechnungsnummer,date(2026,11,5)),suffix=b'\n<!-- second carrier -->')
        duplicate_id = self.receive(duplicate)
        self.assertEqual(self.read(duplicate_id)['state'],'duplicate')
        self.assertEqual(self.read(duplicate_id)['duplicate_of_id'],case_id)
        self.assertEqual(self.refund(case_id).status_code,200)
        self.assertEqual(self.refund(duplicate_id).status_code,409)
        self.assertEqual(self.receive(checked),case_id)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=id,reason='invoice.refund_received').count(),1)

    def test_partial_wrong_supplier_currency_reference_and_replacement_corrections_stay_open(self):
        id,doc = self.original()
        reversal = cancellation_document(doc,'STORNO',date(2026,11,5))
        variants = [dict(bezugsrechnung='UNKNOWN'),dict(lieferant_name='Different supplier'),dict(waehrung='USD'),
            dict(posten=[{**reversal.posten[0].model_dump(mode='json'),'menge':'-1'}]),
            dict(posten=[p.model_dump(mode='json') for p in doc.posten]),dict(bezugsrechnungsdatum='2025-01-01')]
        before = self.remaining()
        for n,changes in enumerate(variants):
            data = reversal.model_dump(mode='json'); data.update(changes,rechnungsnummer=f'STORNO-INVALID-{n}')
            case_id = self.receive(checked_document(InvoiceDocument.model_validate(data)))
            self.assertEqual(self.read(case_id)['state'],'review',changes)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice,id).is_archived)
        self.assertEqual(self.remaining(),before)

    def test_storno_arriving_before_original_is_reconciled_when_original_is_captured(self):
        doc = InvoiceDocument(**invoice_data(rechnungsnummer='ORIGINAL-LATE'))
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.read(case_id)['state'],'review')
        before = self.remaining()
        id,_ = self.original(document=doc)
        self.assertEqual(self.read(case_id)['state'],'closed')
        self.assertEqual(self.remaining(),before)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(IncomingCancellation,case_id).original_invoice_id,id)

    def test_automatic_mailbox_intake_links_original_and_preserves_its_source(self):
        id,doc = self.original()
        checked = self.storno(doc)
        with database.SessionLocal() as db:
            get_configuration(db,locked=True)
            message = InboxMessage(id=str(uuid4()),source_key='synthetic',remote_key=str(uuid4()),
                remote_id='synthetic',subject='Synthetic supplier cancellation',status='review',imported_at=datetime(2026,11,5),raw_message=b'Synthetic source mail')
            db.add(message); db.flush()
            source = InboxDocument(id=str(uuid4()),message_id=message.id,filename=checked.filename,media_type='application/xml',
                sha256=hashlib.sha256(checked.original).hexdigest(),content=checked.original,status='new',check_cache=pack(checked),
                extracted={'metadata':checked.metadata,'validation_report':checked.report},created_at=datetime(2026,11,5),modified_at=datetime(2026,11,5))
            db.add(source); db.flush()
            import_cancellations(db,message_documents(db,message.id))
            db.commit()
            self.assertEqual(source.invoice_id,id)
            self.assertEqual(source.budget_id,1)
            self.assertEqual(source.status,'converted')
            self.assertEqual(source.content,checked.original)
            self.assertEqual(db.get(IncomingCancellation,source.extracted['incoming_cancellation_id']).state,'closed')

    def test_owner_and_treasury_receive_information_without_disclosing_to_unrelated_people(self):
        _,doc = self.original(closed=True)
        case_id = self.receive(self.storno(doc))
        people = [Recipient(1,'member@example.org',set(),{1}),Recipient(2,'treasurer@example.org',{'treasurer'},set()),
            Recipient(4,'outsider@example.org',set(),{2})]
        with database.SessionLocal() as db:
            queue_notifications(db,people); db.commit()
            events = db.query(NotificationEvent).filter_by(kind='incoming_cancellation').all()
            self.assertEqual({e.recipient for e in events},{'member@example.org','treasurer@example.org'})
            self.assertTrue(all('Rückzahlung' in e.detail for e in events))
            queue_notifications(db,people); db.commit()
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='incoming_cancellation').count(),2)
        self.assertEqual(self.refund(case_id).status_code,200)
        with database.SessionLocal() as db:
            queue_notifications(db,people); db.commit()
            self.assertEqual(db.query(NotificationEvent).filter_by(kind='incoming_cancellation').count(),4)

    def test_stale_revisions_tampered_original_and_unconfirmed_refund_never_credit(self):
        _,doc = self.original(closed=True)
        case_id = self.receive(self.storno(doc))
        before = self.remaining()
        self.assertEqual(self.refund(case_id,version=999).status_code,409)
        self.assertEqual(self.refund(case_id,expected_invoice_version=999).status_code,409)
        self.assertEqual(self.refund(case_id,confirmed=False).status_code,422)
        self.assertEqual(self.refund(case_id,booking_date='2099-01-01').status_code,422)
        with database.SessionLocal() as db:
            db.get(IncomingCancellation,case_id).xml_blob += b'tampered'
            db.commit()
        self.assertEqual(self.refund(case_id).status_code,409)
        self.assertEqual(self.remaining(),before)

    def test_manual_pdf_can_be_reviewed_and_assigned_but_ordinary_members_cannot_override(self):
        id,doc = self.original()
        pdf = b'%PDF synthetic paper cancellation'
        checked = IncomingDocument(pdf,'storno.pdf','.pdf',None,{},
            {'status':'nicht_unterstuetzt','scope':'xml','input_sha256':hashlib.sha256(pdf).hexdigest()},'PDF')
        case_id = self.receive(checked,budget_id=1)
        with database.SessionLocal() as db:
            version = db.get(Invoice,id).version
        payload = dict(version=1,expected_invoice_version=version,original_invoice_id=id,confirmed_full=True,
            review_reason='Synthetic manual paper comparison confirms complete cancellation.',amount=str(doc.gross),currency='EUR')
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1,org_unit_id=1).one().responsible = False
            db.commit()
        denied = self.client.post(f'/api/v1/incoming-cancellations/{case_id}/assign',headers=self.headers('member'),json=payload)
        self.assertEqual(denied.status_code,403,denied.text)
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1,org_unit_id=1).one().responsible = True
            db.commit()
        result = self.client.post(f'/api/v1/incoming-cancellations/{case_id}/assign',headers=self.headers('member'),json=payload)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['state'],'closed')

    def test_uploaded_storno_cannot_affect_or_reveal_a_different_budget(self):
        id,doc = self.original()
        checked = self.storno(doc)
        before = self.remaining()
        with patch('api.incoming_cancellations.check_incoming',return_value=checked):
            response = self.client.post('/api/v1/incoming-cancellations/upload',headers=self.headers('outsider',[]),
                files={'datei':('storno.xml',checked.original)},data={'budget_id':'2'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['state'],'review')
        self.assertIsNone(response.json()['original_invoice_id'])
        candidates = self.client.get(f"/api/v1/incoming-cancellations/{response.json()['id']}/candidates",headers=self.headers('outsider',[]))
        self.assertEqual(candidates.json()['items'],[])
        self.assertEqual(self.remaining(),before)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice,id).is_archived)

    def test_distinct_paper_cancellations_without_metadata_are_never_semantic_duplicates(self):
        ids = []
        for content in [b'%PDF synthetic paper cancellation one',b'%PDF synthetic paper cancellation two']:
            checked = IncomingDocument(content,'storno.pdf','.pdf',None,{},
                {'status':'nicht_unterstuetzt','scope':'xml','input_sha256':hashlib.sha256(content).hexdigest()},'PDF')
            case_id = self.receive(checked,budget_id=1)
            ids.append(case_id)
            case = self.read(case_id)
            self.assertEqual(case['state'],'review')
            self.assertIsNone(case['duplicate_of_id'])
        self.assertNotEqual(*ids)

    def test_positive_credit_note_with_full_original_reference_is_a_full_reversal(self):
        _,doc = self.original()
        data = doc.model_dump(mode='json')
        data.update(dokumenttyp='381',rechnungsnummer='SUPPLIER-CREDIT',bezugsrechnung=doc.rechnungsnummer,
            bezugsrechnungsdatum=doc.rechnungsdatum.isoformat())
        case_id = self.receive(checked_document(InvoiceDocument.model_validate(data)))
        self.assertEqual(self.read(case_id)['state'],'closed')

    def test_documented_payment_blocks_immediate_release_even_with_an_old_open_status(self):
        id,doc = self.original(closed=True)
        with database.SessionLocal() as db:
            row = db.get(Invoice,id)
            row.status,row.is_archived = InvoiceStatus.PENDING,False
            db.commit()
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.read(case_id)['state'],'refund_pending')
        self.assertEqual(self.remaining(),before)

    def test_cashier_can_release_a_remaining_unpaid_binding_without_inventing_a_refund(self):
        id,doc = self.original()
        with database.SessionLocal() as db:
            row = db.get(Invoice,id)
            row.status,row.is_archived = InvoiceStatus.ARCHIVED,True
            db.commit()
        before = self.remaining()
        case_id = self.receive(self.storno(doc))
        self.assertEqual(self.remaining(),before)
        result = self.refund(case_id,received=False,amount=None,booking_date=None)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.remaining(),before+doc.gross)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).status,InvoiceStatus.ARCHIVED)
            self.assertEqual(db.query(BudgetEntry).filter_by(invoice_id=id,reason='invoice.refund_received').count(),0)
