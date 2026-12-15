"""An 876 EUR invoice created by a leader whose budget access comes from SCIM."""
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_org_groups
from core.config import settings
from core.invoice_document import IssuerProfile
from models.budget import Budget
from models.identity import UserIdentity
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.provisioning import ScimUser
from models.user_org_unit import UserOrgUnit
from process_fixture import install
from tests.invoice_samples import enable_test_mailbox, invoice_data, mock_generated


class GroupInvoiceSendTests(TestCase):
    setUpClass = classmethod(test_org_groups.OrgGroupTests.setUpClass.__func__)
    local_session = test_org_groups.OrgGroupTests.local_session
    admin_request = test_org_groups.OrgGroupTests.admin_request
    user = test_org_groups.OrgGroupTests.user
    group = test_org_groups.OrgGroupTests.group
    patch = test_org_groups.OrgGroupTests.patch
    session_cookie = test_org_groups.OrgGroupTests.session_cookie
    assign = test_org_groups.OrgGroupTests.assign

    def setUp(self):
        test_org_groups.OrgGroupTests.setUp(self)
        self.enterContext(patch.object(settings, 'LOCAL_DEMO_MODE', True))
        self.assertEqual(self.assign().status_code, 200)
        with self.sessions() as db:
            enable_test_mailbox(db)
            db.add(OrganizationalUnit(id=4, name='Übergeordnete Leitung', voted=True))
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 4
            db.add(UserOrgUnit(user_id=self.admin_id, org_unit_id=4, responsible=True))
            identity = db.query(UserIdentity).filter_by(user_id=self.admin_id).one()
            identity.local_roles = ['admin', 'treasurer']
            for id in [1, 2]:
                db.add(Budget(id=id, name=f'Synthetic budget {id}', org_unit_id=id,
                    total_amount=10000, remaining_amount=10000, outgoing_amount=0,
                    start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31)))
            db.commit()
        self.member_headers = {**self.origin, 'Cookie': self.session_cookie(self.member)}
        data = invoice_data()
        revision = self.client.get('/api/v1/issuer', headers=self.origin).json()['revision']
        response = self.client.put('/api/v1/issuer', headers=self.origin,
            json={'revision': revision, 'profile': {key: data[key] for key in IssuerProfile.model_fields if key in data}})
        self.assertEqual(response.status_code, 200, response.text)
        self.issuer = response.json()

    def policy(self, number):
        with self.sessions() as db:
            install(db, self.admin_id, policy=number)
            db.commit()

    def create_invoice(self, budget_id=1, *, amount='876', expected_status=201):
        response = self.client.post('/api/v1/outgoing/number', headers=self.member_headers,
            json={'budget_id': budget_id, 'invoice_date': '2026-10-20', 'key': str(uuid4())})
        self.assertEqual(response.status_code, 200, response.text)
        data = invoice_data(rechnungsnummer=response.json()['number'], posten=[{
            'positionsnummer': '1', 'beschreibung': 'Synthetic service', 'menge': '1', 'einheit': 'H87',
            'einzelpreis_netto': amount, 'umsatzsteuersatz': '0', 'steuerkategorie': 'E',
            'steuerbefreiungsgrund': 'Umsatzsteuerbefreite Leistung',
        }])
        data.update(self.issuer['profile'])
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            response = self.client.post('/api/v1/outgoing-e-invoices/invoice', headers=self.member_headers,
                json={'document': data, 'format': 'xrechnung', 'budget_id': budget_id,
                      'issuer_revision': self.issuer['revision']})
        self.assertEqual(response.status_code, expected_status, response.text)
        if expected_status != 201:
            return response.json()
        self.assertEqual(float(response.json()['amount']), float(amount))
        return response.json()['id']

    def actions(self, id):
        response = self.client.get(f'/api/v1/workflows/invoice/{id}/actionrequired/', headers=self.member_headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def send(self, id):
        draft = self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.member_headers)
        self.assertEqual(draft.status_code, 200, draft.text)
        command = {key: value for key, value in draft.json().items() if key.startswith('expected_')}
        with patch('api.e_invoices_outgoing.generate_invoice_document', side_effect=mock_generated):
            prepared = self.client.post(f'/api/v1/workflows/invoice/{id}/prepare-delivery', headers=self.member_headers, json=command)
        self.assertEqual(prepared.status_code, 200, prepared.text)
        command = {key: value for key, value in prepared.json().items() if key.startswith('expected_')}
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.member_headers, json=command)
        self.assertEqual(response.status_code, 200, response.text)
        with self.sessions() as db:
            self.assertEqual(db.query(UserOrgUnit).filter_by(user_id=self.member_id).count(), 0)
            identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
            self.assertEqual(identity.local_roles, [])
            self.assertEqual(db.get(Invoice, id).creator_id, self.member_id)
            self.assertEqual(db.query(MailOutbox).filter_by(invoice_id=id, purpose='SENT2CUSTOMER').count(), 1)

    def test_v2_group_leader_can_create_preview_and_send_876_eur_without_treasury(self):
        self.policy(2)
        for budget_id in [1, 2]:
            id = self.create_invoice(budget_id)
            self.assertTrue(self.actions(id)['action'])
            self.send(id)

    def test_v3_group_leader_can_create_preview_and_send_876_eur_without_treasury(self):
        self.policy(3)
        for budget_id in [1, 2]:
            id = self.create_invoice(budget_id)
            self.assertTrue(self.actions(id)['action'])
            self.send(id)

    def test_v3_group_leader_can_send_elected_budget_above_1000_eur(self):
        self.policy(3)
        id = self.create_invoice(amount='1500')
        self.assertTrue(self.actions(id)['action'])
        self.send(id)

    def test_treasury_path_is_fixed_at_creation_even_after_role_removal(self):
        self.policy(2)
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
            identity.local_roles = ['treasurer']
            db.commit()
        id = self.create_invoice()
        self.assertTrue(self.actions(id)['action'])
        with self.sessions() as db:
            self.assertEqual(db.get(Invoice, id).process_branch, 'OUTGOING_TREASURY')
            identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
            identity.local_roles = []
            db.commit()
        self.assertFalse(self.actions(id)['action'])
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft',
            headers=self.member_headers).status_code, 403)

    def test_unsigned_process_blocks_creation_regardless_of_treasury_role(self):
        for roles in (['admin'], ['admin', 'secretary', 'treasurer']):
            with self.sessions() as db:
                identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
                identity.local_roles = roles
                db.commit()
            result = self.create_invoice(expected_status=409)
            self.assertIn('Rechnungsprozess', result['detail'])
            self.assertIn('signieren', result['detail'])
            with self.sessions() as db:
                self.assertEqual(db.query(Invoice).count(), 0)
                self.assertEqual(db.query(MailOutbox).count(), 0)

    def test_plain_group_membership_allows_creation_but_not_send(self):
        self.policy(2)
        self.assertEqual(self.assign(responsible=False).status_code, 200)
        id = self.create_invoice()
        self.assertFalse(self.actions(id)['action'])
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.member_headers).status_code, 403)

    def test_group_responsibility_revocation_after_preview_blocks_send(self):
        self.policy(3)
        id = self.create_invoice()
        draft = self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.member_headers)
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertEqual(self.assign(responsible=False).status_code, 200)
        command = {key: value for key, value in draft.json().items() if key.startswith('expected_')}
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.member_headers, json=command)
        self.assertEqual(response.status_code, 403, response.text)
        with self.sessions() as db:
            self.assertEqual(db.query(MailOutbox).count(), 0)

    def test_v1_group_responsibility_does_not_override_treasury_only_send(self):
        self.policy(1)
        id = self.create_invoice()
        steps = self.client.get(f'/api/v1/workflows/invoice/{id}', headers=self.origin).json()
        # Another reviewer performs the legacy first step, so it is the
        # role restriction, not the two-person rule, that blocks the creator.
        step = steps[0]
        response = self.client.post(f'/api/v1/workflows/invoice/{id}/execute', headers=self.origin,
            json={'expected_invoice_version': step['invoice_version'], 'expected_step_id': step['step_id'],
                  'expected_step_position': step['step_position']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(self.actions(id)['action'])
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{id}/mail-draft', headers=self.member_headers).status_code, 403)
        with self.sessions() as db:
            identity = db.get(UserIdentity, db.get(ScimUser, self.member['id']).identity_id)
            identity.local_roles = ['treasurer']
            db.commit()
        self.assertTrue(self.actions(id)['action'])
