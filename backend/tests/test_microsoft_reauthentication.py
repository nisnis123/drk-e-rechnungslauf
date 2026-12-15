"""Real exchange/validation path with a signed ID token and expires_in=0.

Only provider HTTP and discovery are simulated; callback, persistence, SCIM
roles, browser binding, signing and cryptographic verification are exercised.
"""
import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_processes
from core import oidc
from core.browser_sessions import utcnow
from core.secrets import decrypt
from models.identity import AppConfiguration, BrowserSession, LoginAttempt, UserIdentity
from models.process import ProcessVersion
from models.provisioning import ScimGroup, ScimUser, ScimMembership, SecurityEvent


class MicrosoftReauthenticationTests(TestCase):
    setUpClass = classmethod(test_processes.ProcessTests.setUpClass.__func__)
    signed = test_processes.ProcessTests.signed
    local_session = test_processes.ProcessTests.local_session
    create = test_processes.ProcessTests.create
    start = test_processes.ProcessTests.start
    sign = test_processes.ProcessTests.sign

    def setUp(self):
        test_processes.ProcessTests.setUp(self)
        self.provider = oidc.provider_from_input(oidc.ProviderInput(kind='microsoft', label='Microsoft',
            tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret='synthetic-client-secret'))
        self.subject = str(uuid4())
        endpoint = self.provider['issuer'].removesuffix('/v2.0') + '/oauth2/v2.0/'
        self.enterContext(patch('core.oidc.discovery', return_value=({
            'authorization_endpoint': endpoint + 'authorize', 'token_endpoint': endpoint + 'token'}, [self.jwk])))
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = self.provider
            db.commit()
        self.admin_id = self.local_session(provider=self.provider, username='microsoft-admin', subject=self.subject)
        # No token roles or direct admin role: the real app permission comes from SCIM.
        with self.sessions() as db:
            identity = db.query(UserIdentity).filter_by(user_id=self.admin_id).one()
            user = ScimUser(id=str(uuid4()), identity_id=identity.id, provider_key=self.provider['key'],
                external_id=self.subject, user_name='admin@example.org', created_at=utcnow(), modified_at=utcnow())
            group = ScimGroup(id=str(uuid4()), provider_key=self.provider['key'], display_name='Administratoren',
                mapped_roles=['admin'], created_at=utcnow(), modified_at=utcnow())
            db.add_all([user, group]); db.flush()
            db.add(ScimMembership(user_id=user.id, group_id=group.id)); db.commit()

    def id_token(self, query, **changes):
        return self.signed(**{'sub': 'pairwise-subject', 'oid': self.subject, 'tid': self.provider['tenant_id'],
            'nonce': query['nonce'][0], 'auth_time': int(time.time()), **changes})

    def callback(self, query, id_token):
        tokens = {'id_token': id_token, 'access_token': 'opaque-unused-access-token',
                  'refresh_token': 'unused-refresh-token', 'expires_in': 0}
        with patch('core.oidc.request_json', return_value=tokens) as request:
            response = self.client.get('/api/v1/auth/callback', params={
                'state': query['state'][0], 'code': 'single-use-code'})
        return response, request

    def test_zero_access_lifetime_confirms_exact_draft_without_extending_session(self):
        version = self.create()
        query = self.start(version)
        self.assertEqual(query['scope'], ['openid profile email'])
        self.assertEqual(query['prompt'], ['login'])
        self.assertEqual(query['max_age'], ['0'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        session_cookie = self.client.cookies.get('__Host-drk_session')
        with self.sessions() as db:
            attempt = db.query(LoginAttempt).filter_by(purpose='process_sign').one()
            session = db.get(BrowserSession, attempt.actor_session_hash)
            original = (session.tokens_encrypted, session.expires_at, session.refresh_after, session.last_seen_at)
            verifier = decrypt(attempt.verifier_encrypted)
        response, request = self.callback(query, self.id_token(query))
        self.assertEqual(response.headers['location'], '/administration/prozesse?verified=1')
        request.assert_called_once()
        form = request.call_args.kwargs['form']
        self.assertEqual(form['grant_type'], 'authorization_code')
        self.assertEqual(form['code_verifier'], verifier)
        self.assertNotIn('refresh_token', form)
        self.assertEqual(self.client.cookies.get('__Host-drk_session'), session_cookie)
        self.assertNotIn('set-cookie', response.headers)
        with self.sessions() as db:
            attempt = db.query(LoginAttempt).filter_by(purpose='process_sign').one()
            session = db.get(BrowserSession, attempt.actor_session_hash)
            self.assertEqual((session.tokens_encrypted, session.expires_at, session.refresh_after, session.last_seen_at), original)
            self.assertNotIn('unused', str(decrypt(attempt.tokens_encrypted)))
            self.assertEqual(db.query(SecurityEvent).filter_by(action='process.reauthentication_failed').count(), 0)
        self.assertEqual(self.sign(version).status_code, 200)
        # Confirmations are bound to one operation, including after a valid signature.
        self.assertEqual(self.sign(version).status_code, 409)
        _, replay = self.callback(query, self.id_token(query))
        replay.assert_not_called()

    def test_zero_access_lifetime_never_bypasses_id_token_or_fresh_authentication_checks(self):
        version = self.create()
        now = int(time.time())
        changes = [{'exp': now - 300}, {'nbf': now + 3600}, {'iat': now + 3600},
                   {'nonce': 'another-operation'}, {'aud': 'another-app'}, {'iss': 'https://foreign.example.org'},
                   {'tid': str(uuid4())}, {'oid': str(uuid4())},
                   {'auth_time': None}, {'auth_time': now - 600}, {'auth_time': now + 3600},
                   {'auth_time': True}]
        for change in changes:
            with self.subTest(change=change):
                query = self.start(version)
                response, _ = self.callback(query, self.id_token(query, **change))
                self.assertIn('error=', response.headers['location'])
                self.assertEqual(self.sign(version).status_code, 409)
        for invalid in ('missing', 'bad-signature'):
            with self.subTest(invalid=invalid):
                query = self.start(version)
                token = None
                if invalid == 'bad-signature':
                    parts = self.id_token(query).split('.')
                    parts[2] = ('A' if parts[2][0] != 'A' else 'B') + parts[2][1:]
                    token = '.'.join(parts)
                response, _ = self.callback(query, token)
                self.assertIn('error=', response.headers['location'])
                self.assertEqual(self.sign(version).status_code, 409)
        with self.sessions() as db:
            draft = db.get(ProcessVersion, version['id'])
            self.assertEqual(draft.state, 'draft')
            self.assertIsNone(draft.signature)

    def test_scim_role_revocation_before_callback_prevents_confirmation(self):
        version = self.create()
        query = self.start(version)
        with self.sessions() as db:
            db.query(ScimMembership).delete(); db.commit()
        # Even a valid token asserting admin cannot replace live application roles.
        response, _ = self.callback(query, self.id_token(query, roles=['admin']))
        self.assertIn('error=', response.headers['location'])
        with self.sessions() as db:
            event = db.query(SecurityEvent).filter_by(action='process.reauthentication_failed').one()
            self.assertEqual(event.details['stage'], 'administrator_permission')

    def test_original_browser_and_unchanged_draft_remain_required(self):
        version = self.create()
        query = self.start(version)
        with self.sessions() as db:
            draft = db.get(ProcessVersion, version['id'])
            draft.document = {**draft.document, 'note': 'Changed during confirmation'}
            db.commit()
        response, _ = self.callback(query, self.id_token(query))
        self.assertIn('error=', response.headers['location'])
        self.assertEqual(self.sign(version).status_code, 409)
        query = self.start(version)
        self.client.cookies.delete('__Host-drk_session', domain='app.example.org', path='/')
        response, _ = self.callback(query, self.id_token(query))
        self.assertIn('error=', response.headers['location'])
        with self.sessions() as db:
            stages = {event.details['stage'] for event in db.query(SecurityEvent).filter_by(action='process.reauthentication_failed')}
            self.assertEqual(stages, {'unchanged_draft', 'original_session'})
