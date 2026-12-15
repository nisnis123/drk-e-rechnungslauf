"""HTTP regression tests with a disposable SQLite database and signed test JWTs.

MySQL-specific behavior and real Keycloak login still require the local smoke test.
"""
import json
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from invoice_fixture_ids import invoice_fixture_id
from sqlalchemy import create_engine
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient
from fastapi import HTTPException

import database
from core.config import settings


@compiles(LONGBLOB, 'sqlite')
def sqlite_blob(element, compiler, **kwargs):
    return 'BLOB'


database.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
database.SessionLocal = sessionmaker(bind=database.engine, expire_on_commit=False)

from app.app import app
from core import security
from models.user import User
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.budget import Budget
from models.invoice import Invoice
from workflows.workflows import Workflow
from models.workflows import Workflows


class APIRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.keys = patch.object(security.jwks_client, 'get_signing_key_from_jwt',
                               return_value=SimpleNamespace(key=cls.key.public_key()))
        cls.keys.start()
        cls.mail = patch.object(settings, 'MAIL_ENABLED', False)
        cls.mail.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.keys.stop()
        cls.mail.stop()

    def setUp(self):
        # The API fixture, documents and ledger below belong to fiscal year 2026.
        self.enterContext(patch('core.budget_year.today', return_value=datetime(2026, 12, 31).date()))
        self.enterContext(patch('core.outgoing_dispatch.utcnow', return_value=datetime(2026, 12, 31, 12)))
        self.enterContext(patch.object(settings, 'LOCAL_DEMO_MODE', True))
        self.enterContext(patch.object(settings, 'ENABLE_LEGACY_BEARER', True))
        # Synthetic Keycloak directory matching the bearer-role fixture. Never
        # contact the configured identity provider while testing mail delivery.
        self.enterContext(patch('core.role_recipients.keycloak_treasurers', return_value=[
            {'id': 'treasurer', 'enabled': True, 'email': 'treasurer@example.org'}]))
        database.Base.metadata.drop_all(database.engine)
        database.Base.metadata.create_all(database.engine)
        with database.SessionLocal() as db:
            from models.identity import AppConfiguration
            db.add(AppConfiguration(id=1, revision=1, organization={},
                                    active_provider={'kind': 'keycloak', 'issuer': settings.KEYCLOAK_ISSUER}))
            for i, name in enumerate(['member', 'treasurer', 'admin', 'outsider'], 1):
                db.add(User(id=i, keycloak_id=name, username=name, email=f'{name}@example.org',
                            first_name='Test', last_name=name, is_active=True))
            db.add_all([OrganizationalUnit(id=1, name='A'), OrganizationalUnit(id=2, name='B')])
            db.flush()
            db.add_all([UserOrgUnit(user_id=1, org_unit_id=1, responsible=False),
                        UserOrgUnit(user_id=4, org_unit_id=2, responsible=False)])
            for i in [1, 2]:
                db.add(Budget(id=i, name=f'Budget {i}', org_unit_id=i, total_amount=10000,
                              remaining_amount=9900, outgoing_amount=0, outgoing_target=500,
                              start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31)))
            db.flush()
            from process_fixture import install
            install(db, 3, policy=getattr(self, "PROCESS_POLICY", 1))
            for i in [1, 2]:
                invoice = Invoice(id=invoice_fixture_id(i), invoice_number=f'TEST-{i}', description='Test', amount=100,
                                  budget_id=i, creator_id=2, currency='EUR')
                db.add(invoice)
                db.flush()
                Workflow(invoice, db).init()
            db.commit()

    def headers(self, username='member', roles=None):
        claims = {'sub': username, 'preferred_username': username,
                  'iat': int(time.time()), 'exp': int(time.time()) + 300,
                  'iss': settings.KEYCLOAK_ISSUER, 'aud': settings.KEYCLOAK_CLIENT_ID,
                  'resource_access': {settings.KEYCLOAK_CLIENT_ID: {
                      'roles': roles if roles is not None else ([username] if username in ['admin', 'treasurer'] else [])}}}
        return {'Authorization': 'Bearer ' + jwt.encode(claims, self.key, algorithm='RS256'), 'If-Match': '1'}

    def test_all_business_routes_require_authentication(self):
        import re
        paths = self.client.get('/api/v1/openapi.json').json()['paths']
        count = 0
        for path, operations in paths.items():
            if not path.startswith('/api/v1/'):
                continue
            # These deliberately have their own setup-token, state/nonce and
            # same-origin contract, covered in test_identity.py.
            if path.startswith(('/api/v1/auth/', '/api/v1/admin/identity')):
                continue
            for method in operations:
                if method not in ['get', 'post', 'put', 'patch', 'delete']:
                    continue
                # Login appearance is intentionally public; the exact response
                # allowlist and all admin mutations are covered in test_branding.
                if method == 'get' and path in {'/api/v1/branding', '/api/v1/branding/background/{digest}', '/api/v1/branding/logo/{mode}/{digest}'}:
                    continue
                route = re.sub(r'\{[^}]+\}', '999999', path)
                with self.subTest(method=method, path=path):
                    response = self.client.request(method, route, json={} if method != 'get' else None)
                    self.assertEqual(response.status_code, 401, response.text[:250])
                count += 1
        self.assertGreater(count, 60)

    def test_budget_search_filters_before_paging_and_preserves_visibility(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).name = 'Verwaltung'
            for i in range(3, 110):
                db.add(Budget(id=i, name=f'Material {i}', org_unit_id=1, total_amount=100,
                              remaining_amount=100, outgoing_amount=0, start_date=datetime(2026, 1, 1),
                              end_date=datetime(2026, 12, 31)))
            db.commit()

        def find(term, username='member'):
            response = self.client.get('/api/v1/budgets/', headers=self.headers(username),
                                       params={'search': term, 'page_size': 25})
            self.assertEqual(response.status_code, 200, response.text)
            return [item['id'] for item in response.json()['items']]

        self.assertEqual(find('b99'), [99])
        self.assertEqual(find('B1'), [1])
        self.assertEqual(find('verwalt Material #77'), [77])
        self.assertEqual(find('B2'), [])
        self.assertEqual(find('B2', 'treasurer'), [2])
        self.assertEqual(find('%'), [])

    def test_monthly_dashboards_only_group_dated_visible_budgets(self):
        with database.SessionLocal() as db:
            db.add_all([
                Budget(name='Undated', org_unit_id=1, total_amount=50, outgoing_target=60),
                Budget(name='Archived', org_unit_id=1, total_amount=10, outgoing_target=20,
                       is_archived=True, start_date=datetime(2026, 1, 25)),
                Budget(name='Prior year', org_unit_id=1, total_amount=30, outgoing_target=40,
                       start_date=datetime(2025, 12, 31)),
            ])
            db.commit()
        for direction, field, expected, archived in [
            ('incoming', 'aggregated_total_amount', 10000, 10),
            ('outgoing', 'aggregated_outgoing_target', 500, 20),
        ]:
            path = f'/api/v1/dashboard/budgets-{direction}-by-month'
            with self.subTest(direction=direction):
                result = self.client.get(path, headers=self.headers())
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual([(r['year'], r['month_number']) for r in result.json()], [(2025, 12), (2026, 1)])
                self.assertEqual(float(result.json()[1][field]), expected)
                filtered = self.client.get(path, params={'year': 2026, 'include_archived': True,
                                                         'filter_specific_org_unit_id': 1}, headers=self.headers())
                self.assertEqual([float(r[field]) for r in filtered.json()], [expected + archived])
                foreign = self.client.get(path, params={'filter_specific_org_unit_id': 2}, headers=self.headers())
                self.assertEqual(foreign.json(), [])

    def test_invoice_routes_use_uuid_without_changing_invoice_number(self):
        path = '/api/v1/invoices/'
        response = self.client.get(path + invoice_fixture_id(1), headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()['id'], response.json()['invoice_number']),
                         (invoice_fixture_id(1), 'TEST-1'))
        self.assertEqual(self.client.get(path + '1', headers=self.headers()).status_code, 422)

    def test_member_cannot_assign_themselves_to_other_unit(self):
        response = self.client.post('/api/v1/org-units/2/add-users', headers=self.headers(),
                                    json={'assignments': [{'user_id': 1, 'responsible': True}]})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(2)}', headers=self.headers()).status_code, 403)

    def test_paid_invoices_are_filtered_before_pagination_and_stay_scoped(self):
        from models.invoice import InvoiceStatus
        with database.SessionLocal() as db:
            for index in range(105):
                db.add(Invoice(invoice_number=f'PAID-PAGE-{index}', description='Synthetic',
                               amount=1, budget_id=1, creator_id=2, currency='EUR',
                               status=InvoiceStatus.PAID, is_archived=True,
                               created_at=datetime(2026, 10, 20)))
            db.get(Invoice, invoice_fixture_id(2)).status = InvoiceStatus.PAID
            db.commit()
        seen = set()
        for page in range(1, 12):
            response = self.client.get(f'/api/v1/invoices/?status=PAID&page={page}&page_size=10',
                                       headers=self.headers())
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result['total'], 105)
            self.assertEqual(result['pages'], 11)
            ids = {row['id'] for row in result['items']}
            self.assertFalse(seen & ids)
            seen |= ids
            self.assertTrue(all(row['status'] == 'PAID' and row['budget_id'] == 1 for row in result['items']))
        self.assertEqual(len(seen), 105)

    def test_invoice_date_filter_includes_last_day_and_legacy_creation_date(self):
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).invoice_date = datetime(2026, 10, 20, 23, 59, 59)
            db.get(Invoice, invoice_fixture_id(2)).created_at = datetime(2026, 10, 20, 12)
            db.commit()
        url = '/api/v1/invoices/?start_date=2026-10-20&end_date=2026-10-20'
        response = self.client.get(url, headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(self.client.get('/api/v1/invoices/?end_date=2026-10-19',
                                        headers=self.headers('treasurer')).json()['total'], 0)
        self.assertEqual(self.client.get('/api/v1/invoices/?start_date=2026-10-21&end_date=2026-10-20',
                                        headers=self.headers()).status_code, 422)

    def test_file_presence_is_based_on_stored_bytes_not_invoice_description(self):
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.description = 'XRechnung'
            db.commit()
        result = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertFalse(result['has_file'] or result['has_pdf'] or result['has_xml'])
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.file_blob, invoice.xml_blob = b'%PDF-synthetic', b'<synthetic/>'
            db.commit()
        result = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers()).json()
        self.assertTrue(result['has_file'] and result['has_pdf'] and result['has_xml'])

    def test_organization_roles_do_not_grant_financial_access(self):
        for role in ['org_reader', 'org_editor', 'admin']:
            headers = self.headers('admin', [role])
            access = self.client.get('/api/v1/users/me/access', headers=headers).json()
            self.assertIn('organization.read', access['permissions'])
            self.assertNotIn('invoice.read', access['permissions'])
            self.assertEqual(access['finance_org_ids'], [])
            self.assertEqual(access['organization_ids'], [1, 2])
            for path in [f'/api/v1/invoices/{invoice_fixture_id(1)}', '/api/v1/budgets/1',
                         f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', '/api/v1/dashboard/summary/comprehensive']:
                self.assertEqual(self.client.get(path, headers=headers).status_code, 403, path)
            overview = self.client.get('/api/v1/workspace', headers=headers).json()
            self.assertNotIn('invoices', overview)
            self.assertNotIn('recent', overview)

    def test_organization_reader_cannot_modify_structure(self):
        headers = self.headers('admin', ['org_reader'])
        self.assertEqual(self.client.get('/api/v1/org-units/tree', headers=headers).status_code, 200)
        for method, path, body in [('post', '/api/v1/org-units/', {'name': 'Denied'}),
                                  ('put', '/api/v1/org-units/1', {'name': 'Denied'}),
                                  ('patch', '/api/v1/org-units/1/archive', None),
                                  ('delete', '/api/v1/org-units/1', None)]:
            self.assertEqual(self.client.request(method, path, headers=headers, json=body).status_code, 403)

    def test_organization_editor_cannot_assign_financial_memberships(self):
        headers = self.headers('admin', ['org_editor'])
        response = self.client.put('/api/v1/org-units/1', headers=headers, json={'name': 'Edited'})
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post('/api/v1/org-units/1/add-users', headers=headers,
                                    json={'assignments': [{'user_id': 3, 'responsible': True}]})
        self.assertEqual(response.status_code, 403)

    def test_organization_tree_is_scoped_and_keeps_accessible_subtrees(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).parent_id = 2
            db.commit()
        tree = self.client.get('/api/v1/org-units/tree', headers=self.headers()).json()
        self.assertEqual([u['id'] for u in tree], [1])
        self.assertEqual(tree[0]['children'], [])

    def test_secretary_access_is_consistent_across_invoice_routes(self):
        headers = self.headers('admin', ['secretary'])
        for path in [f'/api/v1/invoices/{invoice_fixture_id(1)}', f'/api/v1/invoices/{invoice_fixture_id(1)}/items',
                     f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', '/api/v1/budgets/1',
                     '/api/v1/dashboard/summary/comprehensive']:
            response = self.client.get(path, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
        response = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=headers, json={'description': 'Updated'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.put('/api/v1/budgets/1', headers=headers,
                                        json={'name': 'Denied'}).status_code, 403)

    def test_member_cannot_remove_other_memberships(self):
        response = self.client.post('/api/v1/org-units/2/remove-users', headers=self.headers(), json={'user_ids': [4]})
        self.assertEqual(response.status_code, 403)

    def test_user_administration_requires_admin(self):
        for method, path, body in [('get', '/api/v1/users/', None), ('get', '/api/v1/users/4', None),
                                  ('put', '/api/v1/users/4', {'is_active': False}), ('delete', '/api/v1/users/4', None)]:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.client.request(method, path, headers=self.headers(), json=body).status_code, 403)

    def test_membership_filters_invoices_and_documents(self):
        response = self.client.get('/api/v1/invoices/', headers=self.headers())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item['id'] for item in response.json()['items']], [invoice_fixture_id(1)])
        for suffix in ['', '/file', '/xml', '/items', '/history']:
            self.assertEqual(self.client.get(f'/api/v1/invoices/{invoice_fixture_id(2)}' + suffix, headers=self.headers()).status_code, 403)

    def test_treasurer_can_read_workflow_without_direct_membership(self):
        self.assertEqual(self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(2)}', headers=self.headers('treasurer')).status_code, 200)

    def test_non_responsible_parent_member_has_no_descendant_access(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 2).parent_id = 1
            db.commit()
        for path in ['/api/v1/budgets/2', f'/api/v1/workflows/invoice/{invoice_fixture_id(2)}']:
            self.assertEqual(self.client.get(path, headers=self.headers()).status_code, 403)

    def test_member_cannot_delete_budget(self):
        self.assertEqual(self.client.delete('/api/v1/budgets/1', headers=self.headers()).status_code, 403)

    def test_direct_status_bypass_is_rejected(self):
        for method, path in [('patch', f'/api/v1/invoices/{invoice_fixture_id(1)}/status'), ('put', f'/api/v1/invoices/{invoice_fixture_id(1)}')]:
            self.assertEqual(self.client.request(method, path, headers=self.headers(), json={'status': 'PAID'}).status_code, 409)

    def test_decline_requires_workflow_permission(self):
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline', headers=self.headers())
        self.assertEqual(response.status_code, 403, response.text)

    def test_decline_cannot_credit_budget_twice(self):
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/decline', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 409, response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 10000)

    def test_pdf_upload_and_download(self):
        from tests.test_document_processing import pdf_with_xml
        pdf = pdf_with_xml()
        response = self.client.post(f'/api/v1/invoices/{invoice_fixture_id(1)}/upload', headers=self.headers(),
                                    files={'file': ('invoice.pdf', pdf, 'application/pdf')})
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}/file', headers=self.headers())
        self.assertEqual(response.content, pdf)
        self.assertEqual(self.client.get('/uploads/invoices/invoice.pdf').status_code, 404)

    def test_upload_rejects_oversized_files(self):
        response = self.client.post(f'/api/v1/invoices/{invoice_fixture_id(1)}/upload', headers=self.headers(),
                                    files={'file': ('invoice.pdf', b'%PDF-' + b'x' * settings.MAX_UPLOAD_SIZE)})
        self.assertEqual(response.status_code, 413, response.text)

    def test_xml_entity_payload_rejected_at_http_boundary(self):
        xml = b'<!DOCTYPE Invoice [<!ENTITY x SYSTEM "file:///etc/passwd">]><Invoice>&x;</Invoice>'
        response = self.client.post('/api/v1/incoming-e-invoices/rechnung-verarbeiten', headers=self.headers(),
                                    files={'datei': ('invoice.xml', xml, 'application/xml')})
        self.assertEqual(response.status_code, 400, response.text)

    def test_authenticated_invoice_create(self):
        response = self.client.post('/api/v1/invoices/', headers=self.headers(),
                                    json={'invoice_number': 'CREATED', 'description': 'Synthetic', 'currency': 'EUR', 'amount': 119, 'budget_id': 1, 'is_outgoing': False})
        self.assertEqual(response.status_code, 201, response.text)
        invoice_id = response.json()['id']
        workflows = self.client.get(f'/api/v1/workflows/invoice/{invoice_id}', headers=self.headers())
        self.assertEqual(len(workflows.json()), 4)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 9781)

    def test_admin_user_deletion_preserves_identity_history(self):
        response = self.client.delete('/api/v1/users/4', headers=self.headers('admin'))
        self.assertEqual(response.status_code, 204)
        with database.SessionLocal() as db:
            self.assertIsNotNone(db.get(User, 4))
            self.assertFalse(db.get(User, 4).is_active)

    def test_incoming_workflow_requires_two_reviewers(self):
        with database.SessionLocal() as db:
            db.query(UserOrgUnit).filter_by(user_id=1, org_unit_id=1).first().responsible = True
            db.commit()
        self.assertEqual(self.execute(username='member').status_code, 200)
        for step in ['INVOICE_OK', 'CHECKED', 'MARK_AS_PAID']:
            response = self.execute(step)
            self.assertEqual(response.status_code, 200, response.text)
        response = self.client.get(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers('treasurer'))
        self.assertEqual(response.json()['status'], 'PAID')
        self.assertTrue(response.json()['is_archived'])

    def test_xrechnung_generation_and_import(self):
        import base64
        import hashlib
        from tests.invoice_samples import invoice_data
        from tests.test_document_processing import pdf_with_xml
        from core.invoice_document import InvoiceDocument
        from core.invoice_xml import ubl
        metadata = invoice_data()
        metadata['rechnungsnummer'] = self.reserve_number(metadata['rechnungsdatum'])
        xml, pdf = ubl(InvoiceDocument(**metadata)), pdf_with_xml()
        result = {'generated': True, 'xml_base64': base64.b64encode(xml).decode(),
                  'pdf_base64': base64.b64encode(pdf).decode(),
                  'xml_sha256': hashlib.sha256(xml).hexdigest(), 'pdf_sha256': hashlib.sha256(pdf).hexdigest(),
                  'pruefbericht': {'status': 'gueltig', 'scope': 'xml', 'input_sha256': hashlib.sha256(xml).hexdigest(),
                                   'report_sha256': 'a'*64, 'validator_manifest_sha256': 'b'*64}}
        with patch('api.e_invoices_outgoing.generate_invoice_document', return_value=result):
            response = self.client.post('/api/v1/outgoing-e-invoices/generate-xrechnung-xml?budget_id=1',
                                        headers=self.headers(), json=metadata)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(metadata['rechnungsnummer'].encode(), response.content)
        from core.einvoice_extract import extract_xml
        extracted = extract_xml(response.content)
        with patch('api.e_invoices_incoming.process_document', return_value=extracted):
            response = self.client.post('/api/v1/incoming-e-invoices/rechnung-verarbeiten', headers=self.headers(),
                                        files={'datei': ('invoice.xml', response.content, 'application/xml')})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['metadaten']['rechnungsnummer'], metadata['rechnungsnummer'])

    def test_invoice_creation_is_atomic(self):
        """AUD-12: a workflow failure must roll back the new invoice."""
        with patch('api.invoices.Workflow.init', side_effect=RuntimeError('simulated failure')):
            response = self.client.post('/api/v1/invoices/', headers=self.headers(),
                json={'invoice_number': 'ATOMIC-TEST', 'description': 'Synthetic', 'amount': 119,
                      'budget_id': 1, 'is_outgoing': False})
        self.assertEqual(response.status_code, 500)
        with database.SessionLocal() as db:
            self.assertIsNone(db.query(Invoice).filter_by(invoice_number='ATOMIC-TEST').first())

    def test_changed_amount_rebuilds_approval_steps(self):
        """AUD-13: crossing the approval threshold must not keep the old workflow."""
        response = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(), json={'amount': 1500})
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}', headers=self.headers())
        self.assertEqual(len(response.json()), 5)

    def execute(self, step='SEND2CHECK', invoice_id=invoice_fixture_id(1), username='treasurer'):
        positions = {'SEND2CHECK': 1, 'INVOICE_OK': 2, 'CHECKED': 3, 'MARK_AS_PAID': 4,
                     'PENDIG': 1, 'SENT2CUSTOMER': 2}
        return self.client.post(f'/api/v1/workflows/invoice/{invoice_id}/execute',
            headers=self.headers(username),
            json={'expected_step_id': step, 'expected_step_position': positions.get(step, 1),
                  'expected_invoice_version': self.client.get(f'/api/v1/invoices/{invoice_id}', headers=self.headers('treasurer')).json()['version']})

    def test_same_reviewer_cannot_approve_incoming_even_for_one_cent(self):
        with database.SessionLocal() as db:
            db.get(Invoice, invoice_fixture_id(1)).amount = 0.01
            db.commit()
        self.assertEqual(self.execute().status_code, 200)
        response = self.execute('INVOICE_OK')
        self.assertEqual(response.status_code, 403, response.text)
        self.assertIn('Vier-Augen', response.json()['detail'])
        actions = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/actionrequired/',
                                  headers=self.headers('treasurer')).json()
        self.assertFalse(actions['action'])
        self.assertFalse(actions['paid'])
        self.assertTrue(actions['decline'])
        self.assertIn('Vier-Augen', actions['permission_reason'])

    def test_payment_rejects_legacy_single_person_approval(self):
        from models.workflows import Workflows
        with database.SessionLocal() as db:
            for step in db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)):
                if step.step_id != 'MARK_AS_PAID':
                    step.completed = True
                    step.completed_by = 2
                    step.completed_at = datetime.now()
            db.commit()
        response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/paid', headers=self.headers('treasurer'))
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.execute('MARK_AS_PAID').status_code, 403)

    def test_payment_and_decline_require_loaded_version(self):
        for action in ['paid', 'decline']:
            headers = self.headers('treasurer')
            headers.pop('If-Match')
            response = self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/{action}', headers=headers)
            self.assertEqual(response.status_code, 428, response.text)

    def test_outgoing_four_eyes_boundary_and_independent_reviewer(self):
        from decimal import Decimal
        from models.workflows import Workflows
        from workflows.action_validaton_utils import ActionValidationUtils
        from workflows.approval_policy import approval_evidence
        from tests.invoice_samples import invoice_data, mock_generated
        from core.invoice_document import InvoiceDocument
        from core.generated_invoices import document_fields
        from schema.e_invoice import DokumentPruefbericht
        import base64
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.is_outgoing = True
            document = InvoiceDocument(**invoice_data())
            generated = mock_generated(document, 'xrechnung')
            invoice.customer_email = document.kunde_email
            for key, value in document_fields(document, 'xrechnung', DokumentPruefbericht.model_validate(generated['pruefbericht'])).items():
                setattr(invoice, key, value)
            invoice.file_blob = base64.b64decode(generated['pdf_base64'])
            invoice.xml_blob = base64.b64decode(generated['xml_base64'])
            invoice.document_data['_artifacts'] = {key: generated[key] for key in ['pdf_sha256', 'xml_sha256']}
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).delete()
            Workflow(invoice, db).init()
            first, second, *_ = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).order_by(Workflows.step_position).all()
            first.completed = True
            first.completed_by = 2
            first.completed_at = datetime.now()
            validator = ActionValidationUtils(db, 2, invoice, second, True)
            for amount, allowed in [('499.99', True), ('500.00', False), ('500.01', False)]:
                invoice.amount = Decimal(amount)
                self.assertEqual(validator.validate_step_permissions()[0], allowed)
            second.completed = True
            second.completed_by = 2
            second.completed_at = datetime.now()
            db.flush()
            self.assertFalse(approval_evidence(db, invoice)[0])
            first.completed_by = 1
            db.flush()
            self.assertTrue(validator.validate_step_permissions()[0])
            self.assertTrue(approval_evidence(db, invoice)[0])

    def test_unvalidated_outgoing_cannot_start_approval_but_can_be_declined(self):
        from models.workflows import Workflows
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.is_outgoing = True
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).delete()
            Workflow(invoice, db).init()
            db.commit()
        actions = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/actionrequired/',
                                  headers=self.headers('treasurer')).json()
        self.assertFalse(actions['action'])
        self.assertTrue(actions['decline'])
        self.assertIn('Rechnungsgenerator', actions['permission_reason'])
        self.assertEqual(self.execute('PENDIG').status_code, 403)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), completed=True).count(), 0)

    def test_missing_review_actor_does_not_count_as_four_eyes(self):
        from models.workflows import Workflows
        with database.SessionLocal() as db:
            first = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_position=1).one()
            first.completed = True
            first.completed_at = datetime.now()
            first.completed_by = None
            db.commit()
        self.assertEqual(self.execute('INVOICE_OK').status_code, 403)

    def test_replayed_approval_cannot_advance_next_step(self):
        self.assertEqual(self.execute().status_code, 200)
        self.assertEqual(self.execute().status_code, 409)
        from models.workflows import Workflows
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), completed=True).count(), 1)

    def test_all_invoice_mutations_are_frozen_after_first_approval(self):
        self.assertEqual(self.execute().status_code, 200)
        calls = [
            ('put', f'/api/v1/invoices/{invoice_fixture_id(1)}', {'json': {'amount': 1500}}),
            ('put', f'/api/v1/invoices/{invoice_fixture_id(1)}', {'json': {'customer_email': 'changed@example.org'}}),
            ('delete', f'/api/v1/invoices/{invoice_fixture_id(1)}', {}),
            ('post', f'/api/v1/invoices/{invoice_fixture_id(1)}/items', {'json': {
                'position': 1, 'description': 'Altered', 'amount': 100, 'tax_amount': 0, 'tax_percent': 0}}),
            ('put', f'/api/v1/invoices/{invoice_fixture_id(1)}/items/1', {'json': {'amount': 1500}}),
            ('delete', f'/api/v1/invoices/{invoice_fixture_id(1)}/items/1', {}),
            ('post', f'/api/v1/invoices/{invoice_fixture_id(1)}/upload', {'files': {'file': ('changed.pdf', b'%PDF-1.4')}}),
            ('post', f'/api/v1/invoices/{invoice_fixture_id(1)}/upload-xml', {'files': {'file': ('changed.xml', b'<Invoice/>')}}),
        ]
        for method, path, kwargs in calls:
            with self.subTest(method=method, path=path):
                r = self.client.request(method, path, headers=self.headers('treasurer'), **kwargs)
                self.assertEqual(r.status_code, 409, r.text)

    def test_treasurer_cannot_skip_approvals_via_paid_endpoint(self):
        self.assertEqual(self.client.post(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/paid',
            headers=self.headers('treasurer')).status_code, 409)

    def test_archive_cannot_bypass_open_approval(self):
        self.assertEqual(self.client.patch(f'/api/v1/invoices/{invoice_fixture_id(1)}/archive',
            headers=self.headers('treasurer')).status_code, 409)

    def test_cancel_preserves_invoice_and_credits_budget_once(self):
        for expected in [204, 409]:
            self.assertEqual(self.client.delete(f'/api/v1/invoices/{invoice_fixture_id(1)}',
                headers=self.headers('treasurer')).status_code, expected)
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            self.assertIsNotNone(invoice)
            self.assertTrue(invoice.is_archived)
            self.assertEqual(invoice.status.value, 'rejected')
            self.assertEqual(db.get(Budget, 1).remaining_amount, 10000)
            self.assertEqual(len(invoice.workflows), 5)

    def test_failed_workflow_after_mail_enqueue_rolls_everything_back(self):
        from models.mail_outbox import MailOutbox
        from models.workflows import Workflows
        from workflows.mail import Mail
        def fail_after_enqueue(executor):
            mail = Mail('Synthetic', text_body='Test', db=executor.db)
            mail.add_address('to', 'test@example.org')
            mail.send()
            raise RuntimeError('simulated transaction failure')
        with patch('workflows.workflow_executor.WorkflowExecutor.execute_step_action', fail_after_enqueue), \
             patch('smtplib.SMTP', side_effect=AssertionError('SMTP before commit')), \
             self.assertLogs('operations') as logs:
            response = self.execute()
            self.assertEqual(response.status_code, 500)
        events = [json.loads(row.getMessage()) for row in logs.records]
        failure, = [e for e in events if e['event'] == 'workflow.step']
        self.assertEqual(failure['error_code'], 'STEP_FAILED')
        self.assertEqual(failure['request_id'], response.headers['x-request-id'])
        self.assertFalse(any(e['event'] == 'mail.delivery' for e in events))
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).count(), 0)
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), completed=True).count(), 0)

    def test_unknown_workflow_action_fails_closed(self):
        from models.workflows import Workflows
        with database.SessionLocal() as db:
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_position=1).first().step_id = 'UNRECOGNIZED'
            db.commit()
        # Exercise action dispatch independently of auth rules so unknown IDs
        # cannot ever silently count as successful actions.
        from workflows.workflow_executor import WorkflowExecutor
        with database.SessionLocal() as db:
            executor = WorkflowExecutor(db=db, workflow_step=db.query(Workflows).filter_by(
                invoice_id=invoice_fixture_id(1), step_position=1).first(), invoice=db.get(Invoice, invoice_fixture_id(1)),
                current_user_id=2, WorkflowModel=Workflows, is_treasurer=True)
            with self.assertRaises(ValueError):
                executor.execute_step_action()

    def test_outbox_uncertain_delivery_is_not_automatically_retried(self):
        from app.mail_worker import deliver_one
        from models.mail_outbox import MailOutbox
        from workflows.mail import Mail
        with database.SessionLocal() as db:
            mail = Mail('Synthetic', text_body='Test', db=db)
            mail.add_address('to', 'test@example.org')
            mail.send()
            db.commit()
        from unittest.mock import Mock
        deliver = Mock(side_effect=TimeoutError('Acknowledgement lost'))
        with patch.object(settings, 'MAIL_ENABLED', True):
            self.assertTrue(deliver_one(deliver))
            self.assertFalse(deliver_one(deliver))
        self.assertEqual(deliver.call_count, 1)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(MailOutbox).one().state, 'uncertain')

    def test_money_is_exact_and_budget_entries_share_the_transaction(self):
        from decimal import Decimal
        from sqlalchemy import func
        from models.audit import BudgetEntry
        for index, amount in enumerate(['0.10', '0.20']):
            response = self.client.post('/api/v1/invoices/', headers=self.headers(),
                json={'invoice_number': f'CENT-{index}', 'description': 'Cents', 'currency': 'EUR',
                      'amount': amount, 'budget_id': 1, 'is_outgoing': False})
            self.assertEqual(response.status_code, 201, response.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal('9899.70'))
            self.assertEqual(db.query(func.sum(BudgetEntry.incoming_delta)).scalar(), Decimal('0.30'))

    def test_invalid_decimal_amounts_are_rejected(self):
        for amount in ['0.001', 'NaN', 'Infinity', '-0.01', '1000000000000']:
            with self.subTest(amount=amount):
                response = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(),
                                          json={'amount': amount})
                self.assertEqual(response.status_code, 422, response.text)

    def test_stale_editor_cannot_overwrite_a_newer_invoice_version(self):
        first = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(), json={'amount': '120.30'})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()['version'], 2)
        second = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=self.headers(), json={'amount': '999.00'})
        self.assertEqual(second.status_code, 409, second.text)
        with database.SessionLocal() as db:
            self.assertEqual(str(db.get(Invoice, invoice_fixture_id(1)).amount), '120.30')

    def test_mutation_requires_an_explicit_revision(self):
        headers = self.headers()
        headers.pop('If-Match')
        response = self.client.put(f'/api/v1/invoices/{invoice_fixture_id(1)}', headers=headers, json={'amount': 120})
        self.assertEqual(response.status_code, 428)

    def test_audit_records_committed_revision_and_blocks_orm_edit(self):
        from models.audit import AuditEvent
        self.assertEqual(self.execute().status_code, 200)
        with database.SessionLocal() as db:
            event = db.query(AuditEvent).filter_by(entity_type="invoice").one()
            self.assertEqual(event.data['version'], 2)
            self.assertEqual(event.data['amount'], '100.00')
            event.action = 'rewritten'
            with self.assertRaises(ValueError):
                db.commit()
            db.rollback()

    def reserve_number(self, invoice_date='2026-10-20', budget_id=1, username='member', key=None):
        from uuid import uuid4
        response = self.client.post('/api/v1/outgoing/number', headers=self.headers(username),
            json={'budget_id': budget_id, 'invoice_date': invoice_date, 'key': key or str(uuid4())})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['number']

    def prepare_generated_invoice(self):
        from tests.invoice_samples import invoice_data
        from core.invoice_document import IssuerProfile
        data=invoice_data()
        profile={key:data[key] for key in IssuerProfile.model_fields if key in data}
        response=self.client.put('/api/v1/issuer',headers=self.headers('treasurer'),json={'revision':1,'profile':profile})
        self.assertEqual(response.status_code,200,response.text)
        data.update(response.json()['profile'])
        data['rechnungsnummer'] = self.reserve_number(data['rechnungsdatum'])
        return {'document':data,'format':'xrechnung','budget_id':1,'issuer_revision':response.json()['revision']}

    def test_issuer_settings_require_financial_or_system_administration(self):
        from tests.invoice_samples import invoice_data
        from core.invoice_document import IssuerProfile
        data=invoice_data();profile={key:data[key] for key in IssuerProfile.model_fields if key in data}
        response=self.client.put('/api/v1/issuer',headers=self.headers(),json={'revision':1,'profile':profile})
        self.assertEqual(response.status_code,403)
        response=self.client.put('/api/v1/issuer',headers=self.headers('admin'),json={'revision':1,'profile':profile})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.put('/api/v1/issuer',headers=self.headers('admin'),json={'revision':1,'profile':profile}).status_code,409)
        self.assertEqual(self.client.get('/api/v1/issuer',headers=self.headers('admin',['org_reader'])).status_code,403)

    def test_generated_invoice_files_report_and_budget_commit_together(self):
        from tests.invoice_samples import mock_generated
        from core.generated_invoices import require_validated_outgoing
        from models.audit import AuditEvent
        payload=self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document',side_effect=mock_generated):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=payload)
        self.assertEqual(response.status_code,201,response.text)
        invoice_id=response.json()['id']
        with database.SessionLocal() as db:
            invoice=db.get(Invoice,invoice_id)
            self.assertEqual(invoice.document_data['lieferant_name'],'Beispielverein e.V.')
            self.assertEqual(invoice.validation_report['status'],'gueltig')
            self.assertEqual(str(db.get(Budget,1).outgoing_amount),'119.00')
            event=db.query(AuditEvent).filter_by(entity_id=str(invoice_id),action='invoice.created').one()
            self.assertEqual(event.data['validation_report']['input_sha256'],invoice.validation_report['input_sha256'])
            require_validated_outgoing(invoice)
            invoice.file_blob+=b'tampered'
            with self.assertRaises(ValueError):require_validated_outgoing(invoice)
        response=self.client.put(f'/api/v1/invoices/{invoice_id}',headers=self.headers(),json={'amount':'999'})
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.client.get(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}',headers=self.headers('outsider')).status_code,403)

    def test_generation_failure_never_reserves_budget_or_saves_partial_invoice(self):
        payload=self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document',return_value={'generated':False,'pruefbericht':{'status':'ungueltig'}}):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=payload)
        self.assertEqual(response.status_code,422)
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(),2)
            self.assertEqual(db.get(Budget,1).outgoing_amount,0)

    def test_save_requires_deliverable_recipient_before_generation(self):
        payload = self.prepare_generated_invoice()
        for address in [None, "", "ü@example.org", "a@example.org\r\nBcc: other@example.org"]:
            payload["document"]["kunde_email"] = address
            with patch("api.e_invoices_outgoing.generate_invoice_document") as worker:
                response = self.client.post("/api/v1/outgoing-e-invoices/invoice", headers=self.headers(), json=payload)
            self.assertEqual(response.status_code, 422, response.text)
            worker.assert_not_called()
        with database.SessionLocal() as db:
            self.assertEqual(db.query(Invoice).count(), 2)
            self.assertEqual(db.get(Budget, 1).outgoing_amount, 0)

    def test_user_revocation_during_generation_prevents_save(self):
        from tests.invoice_samples import mock_generated
        payload=self.prepare_generated_invoice()
        def revoke(doc,format_):
            with database.SessionLocal() as db:
                db.get(User,1).is_active=False;db.commit()
            return mock_generated(doc,format_)
        with patch('api.e_invoices_outgoing.generate_invoice_document',side_effect=revoke):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=payload)
        self.assertEqual(response.status_code,403,response.text)
        with database.SessionLocal() as db:self.assertEqual(db.query(Invoice).count(),2)

    def test_invoice_author_cannot_override_issuer_bank_account(self):
        payload=self.prepare_generated_invoice();payload['document']['lieferant_name']='Different issuer'
        with patch('api.e_invoices_outgoing.generate_invoice_document') as worker:
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=payload)
        self.assertEqual(response.status_code,409);worker.assert_not_called()

    def test_regeneration_is_versioned_and_recalculates_budget_once(self):
        from tests.invoice_samples import mock_generated
        payload=self.prepare_generated_invoice()
        with patch('api.e_invoices_outgoing.generate_invoice_document',side_effect=mock_generated):
            response=self.client.post('/api/v1/outgoing-e-invoices/invoice',headers=self.headers(),json=payload)
            self.assertEqual(response.status_code,201,response.text)
            invoice_id=response.json()['id'];payload['document']['posten'][0]['menge']='5'
            response=self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}',headers=self.headers(),json=payload)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['version'],2)
            self.assertEqual(response.json()['amount'],238)
            stale=self.client.put(f'/api/v1/outgoing-e-invoices/invoice/{invoice_id}',headers=self.headers(),json=payload)
            self.assertEqual(stale.status_code,409)
        with database.SessionLocal() as db:
            self.assertEqual(str(db.get(Budget,1).outgoing_amount),'238.00')
            self.assertEqual(db.get(Invoice,invoice_id).document_data['posten'][0]['menge'],'5')

    def test_unsigned_process_prevents_new_invoice_without_booking(self):
        from models.process import ProcessHead
        with database.SessionLocal() as db:
            db.get(ProcessHead, 1).active_id = None
            before = db.get(Budget, 1).remaining_amount
            db.commit()
        result = self.client.post('/api/v1/invoices/', headers=self.headers('treasurer'),
            json={'invoice_number': 'UNSIGNED', 'description': 'Test', 'amount': 100, 'budget_id': 1, 'is_outgoing': False})
        self.assertEqual(result.status_code, 409, result.text)
        with database.SessionLocal() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, before)
            self.assertIsNone(db.query(Invoice).filter_by(invoice_number='UNSIGNED').first())

    def test_tampered_step_permissions_block_actions(self):
        with database.SessionLocal() as db:
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_position=1).one().auth_rules = {'role_ids': [2], 'relations': []}
            db.commit()
        response = self.execute()
        self.assertEqual(response.status_code, 403, response.text)
        state = self.client.get(f'/api/v1/workflows/invoice/{invoice_fixture_id(1)}/actionrequired/', headers=self.headers('treasurer')).json()
        self.assertFalse(state['action'])
        self.assertFalse(state['paid'])

    def test_existing_invoice_retains_signed_version_after_active_version_changes(self):
        import time
        from models.identity import UserIdentity
        from processes import store
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            original = invoice.process_version_id
            draft = store.create_draft(db, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            db.query(Workflows).filter_by(invoice_id=invoice.id).delete()
            Workflow(invoice, db).init()
            self.assertEqual(invoice.process_version_id, original)
            self.assertNotEqual(draft.id, original)
            db.commit()

    def test_legacy_adoption_preserves_actors_without_rebooking(self):
        from processes import legacy, store
        from models.process import ProcessVersion
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_fixture_id(1))
            version = db.get(ProcessVersion, invoice.process_version_id)
            invoice.process_version_id, invoice.process_branch = None, None
            steps = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).order_by(Workflows.step_position).all()
            for step in steps:
                previous = step.auth_rules
                rules = {legacy.RELATION_RULES[r]: True for r in previous['relations']}
                if 2 in previous['role_ids']: rules['is_treasurer'] = True
                step.auth_rules = rules
            steps[0].completed, steps[0].completed_by, steps[0].completed_at = True, 1, datetime(2026, 10, 22)
            db.flush()
            before = db.get(Budget, 1).remaining_amount
            with self.assertRaises(HTTPException):
                store.invoice_version(db, invoice)
            self.assertEqual(legacy.adopt(db, version, [invoice_fixture_id(1)], 3), 1)
            db.commit()
            self.assertEqual(db.get(Budget, 1).remaining_amount, before)
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), completed=True).one().completed_by, 1)
            store.invoice_version(db, invoice)

    def test_extra_outgoing_review_cannot_be_skipped_by_payment_shortcut(self):
        from models.identity import UserIdentity
        from processes import store
        from workflows.approval_policy import payment_permission
        with database.SessionLocal() as db:
            draft = store.create_draft(db, 3)
            document = draft.document.copy()
            branch = next(b for b in document['branches'] if b['key'] == 'OUTGOING_INVOICE')
            branch['steps'].insert(-1, {'id': 'REVIEW_' + 'a' * 16, 'description': 'Zusätzliche Prüfung',
                'action': 'Prüfung bestätigen', 'role_ids': [2], 'relations': []})
            store.save_draft(db, draft, document, 3)
            store.activate(db, draft, db.get(UserIdentity, 'test-process-signer'), int(time.time()))
            invoice = db.get(Invoice, invoice_fixture_id(1))
            invoice.is_outgoing, invoice.process_version_id = True, draft.id
            db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1)).delete()
            Workflow(invoice, db).init()
            sent = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='SENT2CUSTOMER').one()
            sent.completed, sent.completed_by, sent.completed_at = True, 2, datetime(2026, 10, 22)
            db.flush()
            self.assertFalse(payment_permission(db, invoice)[0])
            extra = db.query(Workflows).filter_by(invoice_id=invoice_fixture_id(1), step_id='REVIEW_' + 'a' * 16).one()
            extra.completed, extra.completed_by, extra.completed_at = True, 2, datetime(2026, 10, 22)
            db.flush()
            self.assertTrue(payment_permission(db, invoice)[0])
