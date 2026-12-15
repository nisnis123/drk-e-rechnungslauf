"""Exercise real HTTP parsing and OIDC exchange; provider traffic is simulated."""
import json
import socket
from unittest import TestCase
from unittest.mock import Mock, patch

import urllib3

from core import oidc, outbound_http
from core.config import settings


class ExchangeDiagnosticsTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(settings, 'LOCAL_DEMO_MODE', False))
        self.enterContext(patch.object(settings, 'OIDC_ALLOW_PRIVATE_KEYCLOAK', False))
        self.provider = {'kind': 'microsoft', 'issuer': 'https://login.microsoftonline.com/example/v2.0',
                         'client_id': 'client', 'secret_encrypted': 'encrypted-client-secret'}
        self.endpoint = 'https://login.microsoftonline.com/example/oauth2/v2.0/token'
        self.enterContext(patch('core.oidc.discovery', return_value=({'token_endpoint': self.endpoint}, [])))
        self.enterContext(patch('core.oidc.decrypt', return_value='private-client-secret'))
        self.dns = self.enterContext(patch('socket.getaddrinfo', return_value=[(0, 0, 0, '', ('8.8.8.8', 443))]))
        self.response = Mock(status=400, headers={})
        self.pool = Mock()
        self.pool.urlopen.return_value = self.response
        self.enterContext(patch('urllib3.HTTPSConnectionPool', return_value=self.pool))

    def exchange(self):
        return oidc.exchange(self.provider, code='private-auth-code', verifier='private-verifier')

    def test_provider_rejection_keeps_safe_codes_and_discards_sensitive_fields(self):
        self.response.read.return_value = json.dumps({
            'error': 'invalid_client', 'error_codes': [7000215],
            'trace_id': '0000aaaa-11bb-cccc-dd22-eeeeee333333',
            'correlation_id': 'aaaa0000-bb11-2222-33cc-444444dddddd',
            'error_description': 'private-client-secret user@example.org private-auth-code',
            'error_uri': 'https://example.org/?token=private-token',
            'access_token': 'private-access-token', 'refresh_token': 'private-refresh-token',
            'id_token': 'private-id-token', 'claims': 'private-claims',
        }).encode()
        with self.assertRaises(oidc.OidcExchangeError) as caught:
            self.exchange()
        self.assertEqual(caught.exception.diagnostics, {
            'exchange_step': 'token_endpoint', 'failure': 'HTTP_ERROR', 'http_status': 400,
            'oauth_error': 'invalid_client', 'aadsts_codes': [7000215],
            'trace_id': '0000aaaa-11bb-cccc-dd22-eeeeee333333',
            'correlation_id': 'aaaa0000-bb11-2222-33cc-444444dddddd',
        })
        serialized = str(caught.exception) + json.dumps(caught.exception.diagnostics)
        self.assertNotIn('private-', serialized)
        self.assertNotIn('user@example.org', serialized)
        self.assertFalse(self.pool.urlopen.call_args.kwargs['redirect'])
        self.assertFalse(self.pool.urlopen.call_args.kwargs['retries'])
        self.pool.urlopen.assert_called_once()

    def test_http_error_survives_json_wrapper_and_oauth_parsing_is_opt_in(self):
        self.response.status = 429
        self.response.read.return_value = b'{"error":"invalid_grant","error_codes":[54005]}'
        with self.assertRaises(outbound_http.OutboundError) as caught:
            outbound_http.request_json(self.endpoint)
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(caught.exception.code, 'HTTP_ERROR')
        self.assertEqual(caught.exception.oauth_details, {})

    def test_untrusted_or_oversized_diagnostics_never_become_event_data(self):
        for body in [b'not JSON private-secret', b'[]', b'null', b'[' * 2000,
                     b'{"error":"invalid_client"}' + b' ' * 16384,
                     json.dumps({'error': 'private-secret', 'error_codes': [True, 'secret', -1, 10**12],
                                 'trace_id': 'private-secret', 'correlation_id': ['private-secret']}).encode()]:
            with self.subTest(body_length=len(body)):
                self.response.read.return_value = body
                with self.assertRaises(oidc.OidcExchangeError) as caught:
                    self.exchange()
                self.assertEqual(caught.exception.diagnostics, {
                    'exchange_step': 'token_endpoint', 'failure': 'HTTP_ERROR', 'http_status': 400})

    def test_network_errors_are_distinguished_and_never_retried(self):
        cases = [(socket.gaierror('private DNS details'), 'DNS_LOOKUP_FAILED'),
                 (urllib3.exceptions.SSLError('private TLS details'), 'TLS_ERROR'),
                 (urllib3.exceptions.ReadTimeoutError(None, '/secret', 'private timeout'), 'CONNECTION_TIMEOUT'),
                 (OSError('private network details'), 'CONNECTION_FAILED')]
        for error, expected in cases:
            with self.subTest(expected=expected):
                self.dns.side_effect = error if expected == 'DNS_LOOKUP_FAILED' else None
                self.pool.urlopen.side_effect = None if expected == 'DNS_LOOKUP_FAILED' else error
                self.pool.urlopen.reset_mock()
                with self.assertRaises(oidc.OidcExchangeError) as caught:
                    self.exchange()
                self.assertEqual(caught.exception.diagnostics, {'exchange_step': 'token_endpoint', 'failure': expected})
                self.assertLessEqual(self.pool.urlopen.call_count, 1)

    def test_discovery_and_credential_errors_have_separate_steps(self):
        with patch('core.oidc.discovery', side_effect=outbound_http.OutboundError('private', code='DNS_LOOKUP_FAILED')):
            with self.assertRaises(oidc.OidcExchangeError) as caught:
                self.exchange()
        self.assertEqual(caught.exception.diagnostics, {'exchange_step': 'provider_metadata', 'failure': 'DNS_LOOKUP_FAILED'})
        with patch('core.oidc.decrypt', side_effect=RuntimeError('private ciphertext')):
            with self.assertRaises(oidc.OidcExchangeError) as caught:
                self.exchange()
        self.assertEqual(caught.exception.diagnostics, {'exchange_step': 'client_credentials', 'failure': 'SECRET_DECRYPTION_FAILED'})
        self.pool.urlopen.assert_not_called()

    def test_success_response_and_local_response_validation_are_distinct(self):
        self.response.status = 200
        cases = [(b'<html>private error</html>', 'INVALID_JSON'), (b'[]', 'INVALID_RESPONSE_TYPE'),
                 (b'{}', 'MISSING_ACCESS_TOKEN'),
                 (b'{"access_token":"private-token","expires_in":true}', 'INVALID_TOKEN_LIFETIME_TYPE'),
                 (b'{"access_token":"private-token","expires_in":100800}', 'INVALID_TOKEN_LIFETIME')]
        for body, expected in cases:
            with self.subTest(expected=expected):
                self.response.read.return_value = body
                with self.assertRaises(oidc.OidcExchangeError) as caught:
                    self.exchange()
                details = caught.exception.diagnostics
                self.assertEqual(details['failure'], expected)
                self.assertNotIn('private', json.dumps(details))
                if expected == 'INVALID_TOKEN_LIFETIME':
                    self.assertEqual(details['token_lifetime_seconds'], 100800)
                    self.assertEqual(details['exchange_step'], 'token_response')
        self.response.read.return_value = b'{"access_token":"opaque","id_token":"signed","expires_in":3600}'
        self.assertEqual(self.exchange(), {'access_token': 'opaque', 'id_token': 'signed', 'expires_in': 3600})

    def test_ssrf_and_response_limits_still_apply_with_oauth_diagnostics(self):
        self.dns.return_value = [(0, 0, 0, '', ('127.0.0.1', 443))]
        with self.assertRaises(oidc.OidcExchangeError) as caught:
            self.exchange()
        self.assertEqual(caught.exception.diagnostics['failure'], 'UNSAFE_ADDRESS')
        self.pool.urlopen.assert_not_called()
        self.dns.return_value = [(0, 0, 0, '', ('8.8.8.8', 443))]
        self.response.read.return_value = b'x' * (1024 * 1024 + 1)
        with self.assertRaises(oidc.OidcExchangeError) as caught:
            self.exchange()
        self.assertEqual(caught.exception.diagnostics['failure'], 'RESPONSE_TOO_LARGE')

    def test_microsoft_reauthentication_discards_access_and_refresh_material(self):
        self.response.status = 200
        for lifetime in (0, 100800):
            with self.subTest(lifetime=lifetime):
                self.response.read.return_value = json.dumps({'id_token': 'id-evidence',
                    'access_token': 'unused-access-token', 'refresh_token': 'unused-refresh-token',
                    'expires_in': lifetime}).encode()
                result = oidc.exchange_reauthentication(self.provider, code='one-use-code', verifier='verifier')
                self.assertEqual(result, {'id_token': 'id-evidence'})
                # Normal login and refresh retain their lifetime requirements.
                with self.assertRaises(oidc.OidcExchangeError):
                    self.exchange()
                with self.assertRaises(oidc.OidcExchangeError):
                    oidc.exchange(self.provider, refresh_token='session-refresh')

    def test_keycloak_reauthentication_still_requires_usable_access_token(self):
        self.response.status = 200
        self.response.read.return_value = b'{"id_token":"id","access_token":"access","expires_in":0}'
        with self.assertRaises(oidc.OidcExchangeError) as caught:
            oidc.exchange_reauthentication({**self.provider, 'kind': 'keycloak'}, code='code', verifier='verifier')
        self.assertEqual(caught.exception.diagnostics['failure'], 'INVALID_TOKEN_LIFETIME')
