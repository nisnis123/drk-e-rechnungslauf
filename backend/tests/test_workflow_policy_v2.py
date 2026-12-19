"""New mandatory rules via real authenticated endpoints; no network or real mail."""
import hashlib
import time
import unittest
from datetime import datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser

import test_api
from invoice_fixture_ids import invoice_fixture_id
import database
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.mail_outbox import MailOutbox
from models.notifications import NotificationEvent
from workflows.workflows import Workflow
from processes import store
from tests.invoice_samples import enable_test_mailbox


class WorkflowPolicyV2Tests(unittest.TestCase):
    PROCESS_POLICY = 2
    setUpClass = classmethod(test_api.APIRegressionTests.setUpClass.__func__)
    tearDownClass = classmethod(test_api.APIRegressionTests.tearDownClass.__func__)
    headers = test_api.APIRegressionTests.headers

    def setUp(self):
        test_api.APIRegressionTests.setUp(self)
        with database.SessionLocal() as db:
            db.add(OrganizationalUnit(id=3, name='Leitung', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 3
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).one().responsible = True
            db.add(UserOrgUnit(user_id=3, org_unit_id=3, responsible=True))
            db.get(Invoice, invoice_fixture_id(1)).creator_id = 1
            db.commit()

    def make_invoice(self, amount='100', currency='EUR', outgoing=False, treasury=False):
        with database.SessionLocal() as db:
            item = Invoice(invoice_number=f'SYNTHETIC-{db.query(Invoice).count()+1}', description='Synthetic only',
                amount=Decimal(amount), currency=currency, is_outgoing=outgoing, budget_id=1,
                creator_id=2 if treasury else 1, customer_email='recipient@example.org',
                customer_name='Example recipient', due_date=datetime(2026, 11, 20))
            if outgoing:
                enable_test_mailbox(db)
                # These policy-only fixtures represent already finalized files.
                # The real prepare/generate boundary is covered by dispatch tests.
                from core.outgoing_dispatch import dispatch_day
                item.dispatch_data = {'payment_days': 30, 'date_mode': 'dispatch', 'finalized_on': dispatch_day().isoformat()}
                item.file_blob, item.xml_blob = b'%PDF synthetic only', b'<synthetic/>'
                artifacts = {'pdf_sha256':hashlib.sha256(item.file_blob).hexdigest(),
                             'xml_sha256':hashlib.sha256(item.xml_blob).hexdigest()}
                item.document_data = {'_artifacts':artifacts}
                item.document_format = 'xrechnung'
                item.validation_report = {'status':'gueltig', 'input_sha256':artifacts['xml_sha256']}
                item.file_name, item.xml_name = 'Synthetic.pdf', 'Synthetic.xml'
            db.add(item); db.flush()
            Workflow(item, db).init(treasury_creator=treasury)
            db.commit()
            return item.id

    def execute(self, invoice_id=invoice_fixture_id(1), username='member', roles=None, mail=None):
        with database.SessionLocal() as db:
            item = db.get(Invoice, invoice_id)
            step = db.query(Workflows).filter_by(invoice_id=invoice_id, completed=False).order_by(Workflows.step_position).first()
            command = dict(expected_invoice_version=item.version, expected_step_id=step.step_id,
                           expected_step_position=step.step_position)
        if mail is not None:
            command['mail'] = mail
        return self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/execute',
                                 headers=self.headers(username, roles), json=command)

    def actions(self, id=invoice_fixture_id(1), username='treasurer', roles=None):
        return self.client.get(f'/api/v1/workflows/invoice/{id}/actionrequired/', headers=self.headers(username,roles)).json()

    def test_incoming_creator_budget_owner_then_treasurer_is_enough(self):
        self.assertEqual(self.execute().status_code, 200)
        actions = self.actions()
        self.assertTrue(actions['action']); self.assertFalse(actions['paid'])
        self.assertEqual(actions['current_step_action'], 'Zahlung bestätigen')
        paid = self.execute(username='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice, invoice_fixture_id(1)).status, InvoiceStatus.PAID)
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).count(), 2)
            self.assertEqual([s.completed_by for s in db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).order_by(Workflows.step_position)], [1,2])

    def test_treasurer_cannot_replace_budget_approval_or_pay_twice_as_same_person(self):
        self.assertEqual(self.execute(username='treasurer').status_code, 403)
        self.assertEqual(self.execute(roles=['treasurer']).status_code, 200)
        denied = self.execute(roles=['treasurer'])
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertIn('Vier-Augen', denied.text)
        actions = self.actions(username='member', roles=['treasurer'])
        self.assertFalse(actions['action']); self.assertTrue(actions['decline'])
        with database.SessionLocal() as db:
            version = db.get(Invoice,invoice_fixture_id(1)).version
        result = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/paid', headers={**self.headers('member',['treasurer']), 'If-Match':str(version)})
        self.assertEqual(result.status_code,409)

    def test_treasurer_can_reject_instead_of_confirm_payment(self):
        self.assertEqual(self.execute().status_code,200)
        with database.SessionLocal() as db:
            version=db.get(Invoice,invoice_fixture_id(1)).version
        result=self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline',headers={**self.headers('treasurer'),'If-Match':str(version)})
        self.assertEqual(result.status_code,200,result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,invoice_fixture_id(1)).status,InvoiceStatus.REJECTED)

    def test_incoming_thresholds_and_notification_links(self):
        for amount, branch, count in [('499.99','INCOMING_LOW',0),('500','INCOMING_MEDIUM',1),('1000','INCOMING_MEDIUM',1),('1000.01','INCOMING_HIGH',1)]:
            with self.subTest(amount=amount):
                id=self.make_invoice(amount)
                with database.SessionLocal() as db:
                    self.assertEqual(db.get(Invoice,id).process_branch,branch)
                    before=db.query(NotificationEvent).count()
                result=self.execute(id)
                self.assertEqual(result.status_code,200,result.text)
                with database.SessionLocal() as db:
                    self.assertEqual(db.query(NotificationEvent).count()-before,count)
                    if count:
                        event=db.query(NotificationEvent).order_by(NotificationEvent.id.desc()).first()
                        self.assertEqual(event.invoice_id,id)
                        self.assertIn(event.kind, {'leadership_info','approval'})
                        from workflows.notifications import internal_mail
                        message=internal_mail(db=db,subject='Digest',text_body='',items=[(db.get(Invoice,id),event.detail)],purpose='notification.'+event.kind)
                        self.assertIn(f'/rechnungen/RechnungseingangEinzelansicht?id={id}',message.html_body)
                self.assertEqual(self.actions(id)['action'], amount!='1000.01')

    def test_missing_leadership_blocks_action_without_partial_approval(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit,1).parent_id=None
            db.commit()
        id=self.make_invoice('500')
        result=self.execute(id)
        self.assertEqual(result.status_code,422,result.text)
        self.assertIn('Leitung',result.json()['detail'])
        with database.SessionLocal() as db:
            self.assertFalse(db.query(Workflows).filter_by(invoice_id=id,step_id='BUDGET_APPROVAL').one().completed)
            self.assertEqual(db.query(MailOutbox).count(),0)

    def test_high_incoming_needs_other_leader_even_if_budget_unit_is_elected(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit,1).voted=True
            db.commit()
        id=self.make_invoice('1000.01')
        self.assertEqual(self.execute(id).status_code,200)
        self.assertEqual(self.execute(id,username='treasurer').status_code,403)
        self.assertEqual(self.execute(id).status_code,403)
        lead=self.execute(id,username='admin',roles=[])
        self.assertEqual(lead.status_code,200,lead.text)
        self.assertEqual(self.execute(id,username='treasurer').status_code,200)

    def test_incoming_creator_needs_documented_budget_approval_before_leading(self):
        invoice_id = self.make_invoice('1200')
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_id).creator_id = 3
            db.commit()
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        self.assertTrue(self.actions(invoice_id, 'admin', [])['action'])
        with database.SessionLocal() as db:
            budget = db.query(Workflows).filter_by(invoice_id=invoice_id, step_id='BUDGET_APPROVAL').one()
            budget.completed_by = None
            db.commit()
        self.assertFalse(self.actions(invoice_id, 'admin', [])['action'])
        self.assertEqual(self.execute(invoice_id, 'admin', []).status_code, 403)

    def test_leadership_cannot_approve_its_own_high_outgoing_invoice(self):
        id=self.make_invoice('1001',outgoing=True)
        with database.SessionLocal() as db:
            db.get(Invoice,id).creator_id=3
            db.commit()
        self.assertEqual(self.execute(id,username='admin',roles=[]).status_code,403)

    def test_outgoing_budget_owner_can_send_up_to_inclusive_1000(self):
        for amount in ['0.01','499.99','500','1000']:
            id=self.make_invoice(amount,outgoing=True)
            result=self.execute(id)
            self.assertEqual(result.status_code,200,result.text)
            with database.SessionLocal() as db:
                self.assertEqual(db.get(Invoice,id).process_branch,'OUTGOING_DIRECT')
                self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id,purpose='SENT2CUSTOMER').count(),1)

    def test_high_outgoing_requires_leadership_before_budget_owner_sends(self):
        id=self.make_invoice('1000.01',outgoing=True)
        self.assertEqual(self.execute(id).status_code,403)
        self.assertEqual(self.execute(id,username='treasurer').status_code,403)
        self.assertEqual(self.execute(id,username='admin',roles=[]).status_code,200)
        self.assertEqual(self.execute(id).status_code,200)

    def test_independent_leader_can_send_and_evidence_remains_valid_for_payment(self):
        id = self.make_invoice('1000.01', outgoing=True)
        self.assertEqual(self.execute(id, 'admin', []).status_code, 200)
        self.assertTrue(self.actions(id, 'member')['action'])
        self.assertTrue(self.actions(id, 'admin', [])['action'])
        self.assertEqual(self.execute(id, 'outsider').status_code, 403)
        result = self.execute(id, 'admin', [])
        self.assertEqual(result.status_code, 200, result.text)
        with database.SessionLocal() as db:
            row = db.query(MailOutbox).filter_by(invoice_id=id, purpose='SENT2CUSTOMER').one()
            row.state = 'sent'
            db.commit()
        self.assertTrue(self.actions(id, 'treasurer')['paid'])

    def test_leadership_evidence_cannot_be_missing_or_from_creator_at_dispatch(self):
        id = self.make_invoice('1001', outgoing=True)
        self.assertEqual(self.execute(id, 'admin', []).status_code, 200)
        for actor in (None, 1):
            with database.SessionLocal() as db:
                db.query(Workflows).filter_by(invoice_id=id, step_id='LEAD_APPROVAL').one().completed_by = actor
                db.commit()
            self.assertFalse(self.actions(id, 'admin', [])['action'])
            self.assertEqual(self.execute(id, 'admin', []).status_code, 403)

    def test_treasurer_own_eur_invoices_have_no_ceiling(self):
        id=self.make_invoice('1000000',outgoing=True,treasury=True)
        self.assertEqual(self.execute(id).status_code,403)
        result=self.execute(id,username='treasurer')
        self.assertEqual(result.status_code,200,result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,id).process_branch,'OUTGOING_TREASURY')
            self.assertEqual(db.query(MailOutbox).count(),1)

    def test_foreign_currency_keeps_two_people_even_for_treasurer(self):
        for outgoing in [False,True]:
            id=self.make_invoice('0.01','USD',outgoing=outgoing,treasury=True)
            self.assertEqual(self.execute(id).status_code,200)
            denied=self.execute(id,roles=['treasurer'])
            self.assertEqual(denied.status_code,403,denied.text)
            self.assertEqual(self.execute(id,username='treasurer').status_code,200)

    def test_mail_composer_preserves_recipient_and_files_and_uses_edited_text(self):
        id=self.make_invoice(outgoing=True)
        draft=self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft',headers=self.headers())
        self.assertEqual(draft.status_code,200,draft.text)
        self.assertEqual(draft.json()['recipient'],'recipient@example.org')
        self.assertEqual(draft.json()['attachments'], ['Synthetic.xml'])
        result=self.execute(id,mail={'include_additional_file': True, 'subject':'Ihr Sanitätsdienst','body':'Guten Tag,\n\nvielen Dank für die Zusammenarbeit.'})
        self.assertEqual(result.status_code,200,result.text)
        with database.SessionLocal() as db:
            mail=db.query(MailOutbox).filter_by(invoice_id=id).one()
            parsed=BytesParser(policy=policy.default).parsebytes(mail.message)
            self.assertEqual(parsed['Subject'],'Ihr Sanitätsdienst')
            self.assertEqual(parsed['To'],'recipient@example.org')
            self.assertIn('vielen Dank',parsed.get_body().get_content())
            self.assertEqual([p.get_filename() for p in parsed.iter_attachments()], ['Synthetic.xml', 'Synthetic.pdf'])
        replay=self.client.post(f'/api/v1/workflows/invoice/{id}/execute',headers=self.headers(),json={k:v for k,v in draft.json().items() if k.startswith('expected_')})
        self.assertEqual(replay.status_code,409)

    def test_invalid_mail_headers_recipient_override_and_unauthorized_preview_denied(self):
        id=self.make_invoice(outgoing=True)
        for data in [{'subject':'Bad\r\nBcc:evil@example.org','body':'text'},
                     {'subject':'Good','body':'text','to':'evil@example.org'},
                     {'subject':' ','body':'text'}]:
            self.assertEqual(self.execute(id,mail=data).status_code,422)
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft',headers=self.headers('outsider')).status_code,403)
        self.assertEqual(self.execute(invoice_fixture_id(1),mail={'subject':'Good','body':'text'}).status_code,422)

    def test_currency_change_rebuilds_incoming_branch(self):
        response=self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}',headers=self.headers(),json={'currency':'USD'})
        self.assertEqual(response.status_code,200,response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Invoice,invoice_fixture_id(1)).process_branch,'INCOMING_FOREIGN')
            store.invoice_version(db,db.get(Invoice,invoice_fixture_id(1)))

    def test_additional_configured_reviews_cannot_be_skipped(self):
        from models.identity import UserIdentity
        with database.SessionLocal() as db:
            draft=store.create_draft(db,3)
            from copy import deepcopy
            document=deepcopy(draft.document)
            document['branches'][4]['steps'].insert(0,dict(id='REVIEW_0123456789abcdef',description='Zusatzprüfung',action='Bestätigen',role_ids=[2],relations=[]))
            store.save_draft(db,draft,document,3)
            store.activate(db,draft,db.get(UserIdentity,'test-process-signer'),int(time.time()))
            db.commit()
        id=self.make_invoice(outgoing=True)
        self.assertEqual(self.execute(id).status_code,403)
        self.assertEqual(self.execute(id,username='treasurer').status_code,200)
        self.assertEqual(self.execute(id).status_code,200)

    def test_notification_escapes_content_and_has_plaintext_fallback(self):
        from workflows.notifications import internal_mail
        with database.SessionLocal() as db:
            mail=internal_mail(db=db,invoice=db.get(Invoice,invoice_fixture_id(1)),subject='<img onerror=alert(1)>',text_body='<script>bad</script>')
            self.assertNotIn('<script>',mail.html_body)
            self.assertIn('&lt;script&gt;',mail.html_body)
            self.assertIn('Rechnung öffnen',mail.html_body)
            self.assertIn(f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}',mail.text_body)
