"""Fresh OIDC authentication and integrity are required for every activation."""
import time
from copy import deepcopy
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from unittest import TestCase
from unittest.mock import patch
from sqlalchemy import update
from fastapi import HTTPException
import test_identity
from core.browser_sessions import utcnow
from models.identity import UserIdentity
from models.process import ProcessRoleBinding, ProcessVersion
from processes.store import require_verified

BASE = '/api/v1/admin/processes'


class ProcessTests(TestCase):
    setUpClass = classmethod(test_identity.IdentityTests.setUpClass.__func__)
    signed = test_identity.IdentityTests.signed
    local_session = test_identity.IdentityTests.local_session

    def setUp(self):
        test_identity.IdentityTests.setUp(self)
        self.admin_id = self.local_session(roles=['admin'])

    def create(self):
        state = self.client.get(BASE).json()
        response = self.client.post(BASE + '/draft', headers=self.origin, json={'revision': state['revision']})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_v2_signature_survives_preparing_and_signing_elected_budget_standard(self):
        from process_fixture import install
        with self.sessions() as db:
            previous = install(db, self.admin_id, policy=2)
            db.commit()
            old_id, old_signature = previous.id, previous.signature
            old_attestation = deepcopy(previous.attestation)
        state = self.client.get(BASE).json()
        self.assertTrue(state['active']['integrity_valid'])
        response = self.client.post(BASE + '/draft', headers=self.origin,
            json={'revision': state['revision'], 'fresh_standard': True})
        self.assertEqual(response.status_code, 201, response.text)
        version = response.json()
        self.assertEqual(version['document']['policy_version'], 3)
        self.assertIn('OUTGOING_ELECTED', [b['key'] for b in version['document']['branches']])
        self.assertEqual(self.client.get(BASE).json()['active']['id'], old_id)
        self.callback(self.start(version))
        signed = self.sign(version)
        self.assertEqual(signed.status_code, 200, signed.text)
        with self.sessions() as db:
            previous = require_verified(db, db.get(ProcessVersion, old_id))
            self.assertEqual(previous.signature, old_signature)
            self.assertEqual(previous.attestation, old_attestation)
            self.assertEqual(previous.attestation['policy']['version'], 2)

    def start(self, version):
        response = self.client.post(BASE + '/draft/' + version['id'] + '/reauthenticate', headers=self.origin,
                                   json={'revision': version['revision']})
        self.assertEqual(response.status_code, 200, response.text)
        return parse_qs(urlsplit(response.json()['url']).query)

    def callback(self, query, **changes):
        claims = {'sub': 'admin-sub', 'auth_time': int(time.time()), **changes}
        tokens = {'access_token': self.signed(**claims),
                  'id_token': self.signed(nonce=query['nonce'][0], **claims), 'expires_in': 300}
        with patch('processes.reauth.exchange_reauthentication', return_value=tokens) as exchange:
            response = self.client.get('/api/v1/auth/callback', params={'state': query['state'][0], 'code': 'test-code'})
        return response, exchange

    def sign(self, version):
        return self.client.post(BASE + '/draft/' + version['id'] + '/sign', headers=self.origin,
                                json={'revision': version['revision'], 'confirm': True})

    def activate(self):
        version = self.create()
        query = self.start(version)
        response, _ = self.callback(query)
        self.assertEqual(response.headers['location'], '/administration/prozesse?verified=1')
        response = self.sign(version)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_required_fields_are_allowlisted_and_bound_to_signature(self):
        version = self.create()
        self.assertEqual(version['document']['incoming_required_fields'], ['supplier_name', 'invoice_date'])
        path = BASE + '/draft/' + version['id']
        for fields in [['execute'], ['iban', 'iban'], [123]]:
            result = self.client.put(path, headers=self.origin, json={'revision': version['revision'],
                'document': {**version['document'], 'incoming_required_fields': fields}})
            self.assertEqual(result.status_code, 422, result.text)
        query = self.start(version)
        self.callback(query)
        result = self.client.put(path, headers=self.origin, json={'revision': version['revision'],
            'document': {**version['document'], 'incoming_required_fields': ['iban']}})
        self.assertEqual(result.status_code, 200, result.text)
        changed = result.json()
        self.assertEqual(self.sign(changed).status_code, 409)
        self.callback(self.start(changed))
        signed = self.sign(changed)
        self.assertEqual(signed.status_code, 200, signed.text)
        self.assertEqual(signed.json()['document']['incoming_required_fields'], ['iban'])
        with self.sessions() as db:
            row = db.get(ProcessVersion, changed['id'])
            modified = {**row.document, 'incoming_required_fields': []}
            db.execute(update(ProcessVersion).where(ProcessVersion.id == row.id).values(document=modified))
            db.commit()
            db.expire_all()
            with self.assertRaises(HTTPException):
                require_verified(db, db.get(ProcessVersion, changed['id']))

    def test_unsigned_cannot_activate_and_oidc_reauth_is_forced(self):
        version = self.create()
        self.assertEqual(self.sign(version).status_code, 409)
        query = self.start(version)
        self.assertEqual(query['prompt'], ['login'])
        self.assertEqual(query['max_age'], ['0'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertIn('auth_time', query['claims'][0])
        result, _ = self.callback(query)
        self.assertEqual(result.headers['location'], '/administration/prozesse?verified=1')
        self.assertTrue(self.client.get(BASE).json()['reauthenticated'])
        self.assertIsNone(self.client.get(BASE).json()['active'])
        signed = self.sign(version)
        self.assertEqual(signed.status_code, 200, signed.text)
        self.assertTrue(signed.json()['integrity_valid'])
        self.assertNotIn('access_token', signed.text)
        self.assertEqual(self.sign(version).status_code, 409)
        replay, exchange = self.callback(query)
        exchange.assert_not_called()
        self.assertIn('error=', replay.headers['location'])

    def test_old_missing_future_or_foreign_authentication_cannot_sign(self):
        version = self.create()
        for change in [{'auth_time': int(time.time()) - 60}, {'auth_time': None},
                       {'auth_time': int(time.time()) + 3600}, {'auth_time': True}, {'sub': 'different-account'}]:
            with self.subTest(change=change):
                query = self.start(version)
                result, _ = self.callback(query, **change)
                self.assertEqual(result.headers['location'], '/administration/prozesse?error=reauth')
                self.assertEqual(self.sign(version).status_code, 409)

    def test_changed_draft_invalidates_exact_confirmation(self):
        version = self.create()
        query = self.start(version)
        self.callback(query)
        document = deepcopy(version['document'])
        document['note'] = 'Changed after the login'
        result = self.client.put(BASE + '/draft/' + version['id'], headers=self.origin,
            json={'revision': version['revision'], 'document': document})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.sign(result.json()).status_code, 409)
        self.assertFalse(self.client.get(BASE).json()['reauthenticated'])

    def test_non_admin_and_other_editor_cannot_sign(self):
        version = self.create()
        self.local_session(roles=['admin'], username='other-admin', subject='second')
        response = self.client.post(BASE + '/draft/' + version['id'] + '/reauthenticate', headers=self.origin,
                                   json={'revision': version['revision']})
        self.assertEqual(response.status_code, 409)
        self.local_session(roles=['secretary'], username='secretary', subject='third')
        self.assertEqual(self.client.get(BASE).status_code, 403)
        self.assertEqual(self.sign(version).status_code, 403)

    def test_role_revocation_between_login_and_signature_denies_activation(self):
        version = self.create()
        self.callback(self.start(version))
        with self.sessions() as db:
            db.query(UserIdentity).filter_by(user_id=self.admin_id).one().local_roles = []
            db.commit()
        self.assertEqual(self.sign(version).status_code, 403)

    def test_signed_version_is_immutable_and_new_draft_keeps_old_active(self):
        signed = self.activate()
        with self.sessions() as db:
            version = db.get(ProcessVersion, signed['id'])
            version.document = {**version.document, 'title': 'Attempted modification'}
            with self.assertRaises(ValueError):
                db.commit()
            db.rollback()
        draft = self.create()
        self.assertNotEqual(draft['id'], signed['id'])
        self.assertEqual(self.client.get(BASE).json()['active']['id'], signed['id'])
        self.assertEqual(self.sign(draft).status_code, 409)

    def test_database_tampering_with_content_and_fk_bindings_is_detected(self):
        signed = self.activate()
        with self.sessions() as db:
            version = db.get(ProcessVersion, signed['id'])
            original = deepcopy(version.document)
            db.execute(update(ProcessVersion).where(ProcessVersion.id == version.id).values(document={**original, 'title': 'Tampered'}))
            db.commit()
            db.expire_all()
            with self.assertRaises(HTTPException):
                require_verified(db, db.get(ProcessVersion, version.id))
            db.execute(update(ProcessVersion).where(ProcessVersion.id == version.id).values(document=original))
            db.commit()
            binding = db.query(ProcessRoleBinding).filter_by(version_id=version.id).first()
            db.delete(binding); db.commit(); db.expire_all()
            with self.assertRaises(HTTPException):
                require_verified(db, db.get(ProcessVersion, version.id))

    def test_invalid_roles_removed_approvals_and_changed_payment_roles_fail(self):
        version = self.create()
        for mutation in ['unknown-role', 'remove-approval', 'payment-role', 'duplicate', 'no-responsibility']:
            document = deepcopy(version['document'])
            steps = document['branches'][0]['steps']
            if mutation == 'unknown-role': steps[0]['role_ids'] = [999]
            if mutation == 'remove-approval': steps.pop(1)
            if mutation == 'payment-role': steps[-1]['role_ids'] = [3]
            if mutation == 'duplicate': steps.insert(1, deepcopy(steps[0]))
            if mutation == 'no-responsibility': steps[0].update(role_ids=[], relations=[])
            response = self.client.put(BASE + '/draft/' + version['id'], headers=self.origin,
                json={'revision': version['revision'], 'document': document})
            self.assertEqual(response.status_code, 422, (mutation, response.text))

    def test_expired_proof_or_browser_change_cannot_sign(self):
        version = self.create()
        self.callback(self.start(version))
        from models.identity import LoginAttempt
        with self.sessions() as db:
            db.query(LoginAttempt).one().expires_at = utcnow() - timedelta(seconds=1)
            db.commit()
        self.assertEqual(self.sign(version).status_code, 409)

        self.callback(self.start(version))
        self.client.cookies.delete('__Host-drk_login', domain='app.example.org', path='/')
        self.assertEqual(self.sign(version).status_code, 409)

    def test_database_cannot_manufacture_verified_authentication(self):
        version = self.create()
        self.start(version)
        from models.identity import LoginAttempt
        with self.sessions() as db:
            attempt = db.query(LoginAttempt).one()
            attempt.consumed_at = utcnow()
            attempt.proof = {**attempt.proof, 'auth_time': int(time.time()), 'verified_at': utcnow().isoformat()}
            db.commit()
        self.assertEqual(self.sign(version).status_code, 409)

    def test_microsoft_reauthentication_binds_object_id_and_tenant(self):
        from core.oidc import ProviderInput, provider_from_input
        from models.identity import AppConfiguration
        from uuid import uuid4
        self.provider = provider_from_input(ProviderInput(kind='microsoft', label='Test Microsoft',
            tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret='test-secret'))
        subject = str(uuid4())
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = self.provider
            db.commit()
        admin_id = self.local_session(roles=['admin'], provider=self.provider, username='microsoft-admin', subject=subject)
        version = self.create()
        # Realistic Entra setup: the administrator role comes only from SCIM.
        from models.provisioning import ScimGroup, ScimUser, ScimMembership
        with self.sessions() as db:
            identity = db.query(UserIdentity).filter_by(user_id=admin_id).one()
            identity.local_roles = []
            user = ScimUser(id=str(uuid4()), identity_id=identity.id, provider_key=self.provider['key'],
                external_id=subject, user_name='ms-admin@example.org', created_at=utcnow(), modified_at=utcnow())
            group = ScimGroup(id=str(uuid4()), provider_key=self.provider['key'], display_name='Administratoren',
                mapped_roles=['admin'], created_at=utcnow(), modified_at=utcnow())
            db.add_all([user, group]); db.flush()
            db.add(ScimMembership(user_id=user.id, group_id=group.id)); db.commit()
        query = self.start(version)
        result, _ = self.callback(query, oid=subject, tid=self.provider['tenant_id'], sub='different-oidc-subject')
        self.assertEqual(result.headers['location'], '/administration/prozesse?verified=1')
        self.assertEqual(self.sign(version).status_code, 200)

    def test_microsoft_missing_auth_time_explains_configuration_and_never_signs(self):
        from core.oidc import ProviderInput, provider_from_input
        from models.identity import AppConfiguration
        from models.provisioning import SecurityEvent
        from uuid import uuid4
        self.provider = provider_from_input(ProviderInput(kind='microsoft', label='Microsoft',
            tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret='test-secret'))
        subject = str(uuid4())
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = self.provider
            db.commit()
        self.local_session(roles=['admin'], provider=self.provider, username='ms-admin', subject=subject)
        version = self.create()
        query = self.start(version)
        result, _ = self.callback(query, oid=subject, tid=self.provider['tenant_id'], auth_time=None)
        self.assertEqual(result.headers['location'], '/administration/prozesse?error=microsoft_auth_time')
        self.assertEqual(self.sign(version).status_code, 409)
        with self.sessions() as db:
            event = db.query(SecurityEvent).filter_by(action='process.reauthentication_failed').one()
            self.assertEqual(event.details, {'reason': 'microsoft_auth_time', 'stage': 'authentication_time'})
        # Same saved version succeeds only after Entra supplies a fresh, signed claim.
        result, _ = self.callback(self.start(version), oid=subject, tid=self.provider['tenant_id'])
        self.assertEqual(result.headers['location'], '/administration/prozesse?verified=1')
        self.assertEqual(self.sign(version).status_code, 200)

    def test_real_exchange_rejection_is_sanitized_audited_and_cannot_sign_or_replay(self):
        import json
        from unittest.mock import Mock
        from models.provisioning import SecurityEvent
        version = self.create()
        query = self.start(version)
        response = Mock(status=400, headers={})
        response.read.return_value = json.dumps({'error': 'invalid_grant', 'error_codes': [54005],
            'error_description': 'private-auth-code private-verifier person@example.org',
            'access_token': 'private-token'}).encode()
        pool = Mock()
        pool.urlopen.return_value = response
        with patch('socket.getaddrinfo', return_value=[(0, 0, 0, '', ('8.8.8.8', 443))]), \
                patch('urllib3.HTTPSConnectionPool', return_value=pool):
            result = self.client.get('/api/v1/auth/callback', params={
                'state': query['state'][0], 'code': 'private-auth-code'})
        self.assertEqual(result.headers['location'], '/administration/prozesse?error=reauth_exchange')
        self.assertEqual(self.sign(version).status_code, 409)
        with self.sessions() as db:
            event = db.query(SecurityEvent).filter_by(action='process.reauthentication_failed').one()
            self.assertEqual(event.details, {'reason': 'reauth', 'stage': 'token_exchange',
                'exchange_step': 'token_endpoint', 'failure': 'HTTP_ERROR', 'http_status': 400,
                'oauth_error': 'invalid_grant', 'aadsts_codes': [54005]})
            self.assertEqual(event.actor_id, str(self.admin_id))
            self.assertEqual(event.target_id, version['id'])
        events = self.client.get('/api/v1/admin/provisioning/events')
        self.assertEqual(events.status_code, 200)
        self.assertNotIn('private-', events.text)
        self.assertNotIn('person@example.org', events.text)
        _, exchange = self.callback(query)
        exchange.assert_not_called()
        # Failure leaves the saved draft reusable, with a fresh code only.
        self.callback(self.start(version))
        self.assertEqual(self.sign(version).status_code, 200)

    def test_verifier_decryption_failure_is_audited_without_exception_text(self):
        from models.provisioning import SecurityEvent
        version = self.create()
        query = self.start(version)
        with patch('processes.reauth.decrypt', side_effect=RuntimeError('private ciphertext')), \
                patch('processes.reauth.exchange_reauthentication') as exchange:
            result = self.client.get('/api/v1/auth/callback', params={'state': query['state'][0], 'code': 'test'})
        exchange.assert_not_called()
        self.assertEqual(result.headers['location'], '/administration/prozesse?error=reauth_exchange')
        with self.sessions() as db:
            event = db.query(SecurityEvent).filter_by(action='process.reauthentication_failed').one()
            self.assertEqual(event.details, {'reason': 'reauth', 'stage': 'login_verifier',
                                             'failure': 'SECRET_DECRYPTION_FAILED'})
        self.assertEqual(self.sign(version).status_code, 409)
