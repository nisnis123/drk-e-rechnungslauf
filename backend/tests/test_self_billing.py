"""Role gating, the expense workflow and sealed files for buyer-issued invoices."""
from datetime import timedelta
from decimal import Decimal
from email import policy
from email.parser import BytesParser
import unittest
from unittest.mock import patch
from uuid import uuid4

import database
import test_identity
import test_workflow_policy_v2
from app.mail_worker import accepted
from core.browser_sessions import utcnow
from core.config import settings
from core.invoice_balance import today
from core.invoice_document import IssuerProfile
from models.budget import Budget
from models.identity import AppConfiguration
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from models.outgoing import OutgoingNumber
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from tests.invoice_samples import invoice_data, mock_generated

SETTINGS = '/api/v1/admin/processes/self-billing'
API = '/api/v1/self-billing'


class SelfBillingSettingsTests(unittest.TestCase):
    setUpClass = classmethod(test_identity.IdentityTests.setUpClass.__func__)
    setUp = test_identity.IdentityTests.setUp
    local_session = test_identity.IdentityTests.local_session

    def test_only_admin_and_treasurer_can_activate(self):
        self.local_session(roles=['secretary'], username='secretary', subject='secretary-sub')
        self.assertEqual(self.client.get(SETTINGS).status_code, 403)
        self.assertEqual(self.client.put(SETTINGS, headers=self.origin, json={'mode': 'all', 'revision': 1}).status_code, 403)
        self.local_session(roles=['admin'])
        self.assertEqual(self.client.get(SETTINGS).json(), {'mode': 'disabled', 'revision': 1})
        response = self.client.put(SETTINGS, headers=self.origin, json={'mode': 'treasurer', 'revision': 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'mode': 'treasurer', 'revision': 2})
        self.local_session(roles=['treasurer'], username='cashier', subject='cashier-sub')
        self.assertEqual(self.client.put(SETTINGS, json={'mode': 'all', 'revision': 2}).status_code, 403)
        self.assertEqual(self.client.put(SETTINGS, headers=self.origin, json={'mode': 'all', 'revision': 1}).status_code, 409)
        self.assertEqual(self.client.put(SETTINGS, headers=self.origin, json={'mode': 'all', 'revision': 2}).json(),
                         {'mode': 'all', 'revision': 3})


class SelfBillingTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.tearDownClass.__func__)
    headers = test_workflow_policy_v2.WorkflowPolicyV2Tests.headers
    execute = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute
    actions = test_workflow_policy_v2.WorkflowPolicyV2Tests.actions

    def setUp(self):
        test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp(self)
        self.mode('disabled')

    def mode(self, mode):
        fields = IssuerProfile.model_fields
        fixture = invoice_data(lieferant_name='Unser DRK-Ortsverein e.V.')
        with database.SessionLocal() as db:
            config = db.get(AppConfiguration, 1)
            config.organization = {
                'issuer': {key: value for key, value in fixture.items() if key in fields},
                'self_billing_mode': mode,
            }
            config.revision += 1
            db.commit()
            self.revision = config.revision

    def draft(self, **changes):
        fixture = invoice_data(lieferant_name='Leistender DRK-Ortsverein e.V.', lieferant_id=None)
        issued = today()
        return {
            'revision': self.revision, 'reservation': str(uuid4()), 'budget_id': 1, 'format': 'xrechnung',
            'supplier': {key: value for key, value in fixture.items() if key in IssuerProfile.model_fields},
            'buyer_reference': 'OV-STADTFEST', 'subject': 'Sanitätsdienst beim Stadtfest',
            'service_start': (issued - timedelta(days=2)).isoformat(), 'service_end': (issued - timedelta(days=1)).isoformat(),
            'due_date': (issued + timedelta(days=30)).isoformat(),
            'lines': fixture['posten'], **changes,
        }

    def preview(self, draft, user='member'):
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            return self.client.post(API + '/preview', headers=self.headers(user), json=draft)

    def prepared(self):
        draft = self.draft()
        preview = self.preview(draft)
        self.assertEqual(preview.status_code, 200, preview.text)
        payload = preview.json()
        return {**draft, 'pdf_sha256': payload['pdf_sha256'], 'xml_sha256': payload['xml_sha256']}

    def submit(self, prepared):
        return self.client.post(API + '/invoices', headers=self.headers(), json=prepared)

    def deliver(self, invoice_id, user='treasurer', method='manual'):
        with database.SessionLocal() as db:
            version = db.get(Invoice, invoice_id).version
        return self.client.post(API + f'/invoices/{invoice_id}/delivery', headers=self.headers(user), json={
            'version': version, 'method': method,
            'evidence': 'Schriftliche Zustellung vom Ortsverein bestätigt.' if method == 'manual' else '',
        })

    def test_disabled_default_budget_access_and_role_changes(self):
        self.assertFalse(self.client.get(API + '/options', headers=self.headers('treasurer')).json()['can_create'])
        self.assertEqual(self.preview(self.draft(), 'treasurer').status_code, 403)
        self.mode('treasurer')
        self.assertFalse(self.client.get(API + '/options', headers=self.headers()).json()['can_create'])
        self.assertTrue(self.client.get(API + '/options', headers=self.headers('treasurer')).json()['can_create'])
        self.assertEqual(self.preview(self.draft()).status_code, 403)
        self.assertEqual(self.preview(self.draft(), 'treasurer').status_code, 200)
        self.mode('all')
        self.assertEqual(self.preview(self.draft(budget_id=2)).status_code, 403)
        self.assertEqual(self.preview(self.draft(agreement_confirmed=False)).status_code, 422)
        self.assertEqual(self.preview(self.draft() | {'original_invoice': 'ABC'}).status_code, 422)
        prepared = self.prepared()
        self.mode('disabled')
        self.assertEqual(self.submit(prepared).status_code, 403)

    def test_creates_one_expense_and_requires_approval_and_delivery_before_payment(self):
        self.mode('all')
        prepared = self.prepared()
        self.assertEqual(self.submit({**prepared, 'pdf_sha256': '0' * 64}).status_code, 409)
        self.assertEqual(self.submit({**prepared, 'subject': 'Abweichender Betreff'}).status_code, 409)
        created = self.submit(prepared)
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']
        self.assertEqual(self.submit(prepared).json()['id'], invoice_id)
        with database.SessionLocal() as db:
            number = db.query(OutgoingNumber).filter_by(number=created.json()['number']).one()
            row = db.get(Invoice, number.invoice_id)
            self.assertTrue(row.is_self_billed)
            self.assertFalse(row.is_outgoing)
            self.assertEqual(row.amount, Decimal('119.00'))
            self.assertEqual(row.process_branch, 'INCOMING_LOW')
            self.assertEqual(row.iban, prepared['supplier']['iban'])
            self.assertEqual(row.customer_name, 'Unser DRK-Ortsverein e.V.')
            self.assertEqual(row.document_data['dokumenttyp'], '389')
            self.assertIsNone(row.document_data['bezugsrechnung'])
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9781.00'))
            self.assertEqual(db.get(Budget, 1).outgoing_amount, Decimal(0))
        incoming = self.client.get('/api/v1/invoices/', params={'is_outgoing': False}, headers=self.headers()).json()
        self.assertTrue(next(item for item in incoming['items'] if item['id'] == invoice_id)['is_self_billed'])
        self.assertEqual(self.deliver(invoice_id).status_code, 409)
        self.assertEqual(self.deliver(invoice_id, user='member').status_code, 403)
        approved = self.execute(invoice_id)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertFalse(self.actions(invoice_id)['action'])
        self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 403)
        self.mode('disabled')
        delivered = self.deliver(invoice_id)
        self.assertEqual(delivered.status_code, 200, delivered.text)
        self.assertEqual(delivered.json()['method'], 'manual')
        self.assertEqual(self.deliver(invoice_id).status_code, 409)
        self.assertTrue(self.actions(invoice_id)['action'])
        paid = self.execute(invoice_id, username='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)
        with database.SessionLocal() as db:
            row = db.get(Invoice, number.invoice_id)
            self.assertEqual(row.status, InvoiceStatus.PAID)
            self.assertEqual([step.completed_by for step in db.query(Workflows).filter_by(invoice_id=row.id)
                              .order_by(Workflows.step_position)], [1, 2])

    def test_sends_sealed_documents_to_supplier_and_waits_for_mail_acceptance(self):
        self.mode('all')
        submitted = self.submit(self.prepared())
        self.assertEqual(submitted.status_code, 201, submitted.text)
        invoice_id = submitted.json()['id']
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        with patch.object(settings, 'MAIL_ENABLED', True):
            result = self.deliver(invoice_id, method='email')
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['mail_state'], 'queued')
        self.assertFalse(self.actions(invoice_id)['action'])
        with database.SessionLocal() as db:
            mail = db.query(MailOutbox).filter_by(purpose='SELF_BILLING').one()
            row = db.get(Invoice, mail.invoice_id)
            self.assertEqual(mail.recipients, [row.supplier_email])
            mime = BytesParser(policy=policy.default).parsebytes(mail.message)
            body = mime.get_body(preferencelist=('plain',)).get_content().strip()
            self.assertTrue(body.startswith('Sehr geehrte Damen und Herren,'))
            self.assertIn(row.invoice_number, body)
            self.assertTrue(body.endswith('Unser DRK-Ortsverein e.V.'))
            self.assertEqual([part.get_payload(decode=True) for part in mime.iter_attachments()],
                             [row.file_blob, row.xml_blob])
            mail.state, mail.sent_at = 'sent', utcnow()
            accepted(db, mail)
            version = row.version
            accepted(db, mail)
            self.assertEqual(row.version, version)
            db.commit()
        self.assertTrue(self.actions(invoice_id)['action'])

    def test_address_addition_and_expense_distribution_without_agreement_fields(self):
        self.mode('all')
        with database.SessionLocal() as db:
            config = db.get(AppConfiguration, 1)
            config.organization = {**config.organization, 'outgoing': {
                'tax_category': 'S', 'tax_rate': '7', 'exemption_reason': None,
            }}
            db.commit()
        options = self.client.get(API + '/options', headers=self.headers()).json()
        self.assertEqual(options['tax_defaults'], {
            'tax_category': 'S', 'tax_rate': '7', 'exemption_reason': None,
        })
        draft = self.draft()
        draft['supplier']['lieferant_adresszusatz'] = 'Abteilung Abrechnung'
        first = {**draft['lines'][0], 'umsatzsteuersatz': '7'}
        second = {**first, 'positionsnummer': '2', 'beschreibung': 'Material', 'menge': '1', 'einzelpreis_netto': '30'}
        draft['lines'] = [first, second]
        draft['budget_distribution'] = [
            {'position': position['positionsnummer'], 'description': position['beschreibung'], 'amount': amount,
             'shares': [{'budget_id': budget_id, 'amount': amount}]}
            for position, amount, budget_id in [(first, '107.00', 1), (second, '32.10', 2)]
        ]
        self.assertEqual(self.preview(draft).status_code, 403)
        with database.SessionLocal() as db:
            db.add(UserOrgUnit(user_id=1, org_unit_id=2, responsible=False))
            db.query(UserOrgUnit).filter_by(user_id=4, org_unit_id=2).one().responsible = True
            db.commit()
        invalid = {**draft, 'budget_distribution': [*draft['budget_distribution'][:1], {
            **draft['budget_distribution'][1], 'amount': '32.11', 'shares': [{'budget_id': 2, 'amount': '32.11'}],
        }]}
        self.assertEqual(self.preview(invalid).status_code, 422)
        preview = self.preview(draft)
        self.assertEqual(preview.status_code, 200, preview.text)
        hashes = {key: preview.json()[key] for key in ('pdf_sha256', 'xml_sha256')}
        created = self.submit({**draft, **hashes})
        self.assertEqual(created.status_code, 201, created.text)
        invoice_id = created.json()['id']
        detail = self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers()).json()
        self.assertEqual(detail['supplier_address_addition'], 'Abteilung Abrechnung')
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            self.assertIn(b'<cbc:AdditionalStreetName>Abteilung Abrechnung</cbc:AdditionalStreetName>', invoice.xml_blob)
            self.assertEqual(
                {row.budget_id: row.amount for row in invoice.budget_allocations},
                {1: Decimal('107.00'), 2: Decimal('32.10')},
            )
            for budget_id, remainder in ((1, '9793.00'), (2, '9867.90')):
                budget = db.get(Budget, budget_id)
                self.assertEqual(budget.remaining_amount, Decimal(remainder))
                self.assertEqual(budget.outgoing_amount, Decimal(0))
        approved = self.execute(invoice_id)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(self.deliver(invoice_id).status_code, 409)
        approved = self.execute(invoice_id, username='outsider')
        self.assertEqual(approved.status_code, 200, approved.text)
        delivery = self.deliver(invoice_id)
        self.assertEqual(delivery.status_code, 200, delivery.text)
        self.assertIsNone(delivery.json()['agreement_date'])
        self.assertIsNone(delivery.json()['agreement_reference'])
