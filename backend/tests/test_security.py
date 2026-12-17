"""Focused regression tests; no database or identity provider is contacted."""
import io
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, UploadFile
from core import security
from core.config import settings
from core.uploads import read_document, parse_invoice_xml


class KeycloakAvailabilityTests(unittest.TestCase):
    def test_unavailable_admin_provider_returns_503_without_details(self):
        import keycloak_service as service
        provider = {"kind": "keycloak", "issuer": settings.KEYCLOAK_ISSUER}
        with patch.object(service, "get_configuration", return_value=SimpleNamespace(active_provider=provider)), \
             patch.object(service, "KEYCLOAK_CLIENT_SECRET", "synthetic-secret"), \
             patch.object(service, "KEYCLOAK_SERVER_URL", "https://example.org"), \
             patch.object(service, "KEYCLOAK_REALM_NAME", "test"), \
             patch.object(service, "KeycloakAdmin", side_effect=OSError("private-provider-diagnostics")):
            with self.assertRaises(HTTPException) as error:
                service.get_keycloak_admin_client(Mock())
        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn("private-provider-diagnostics", error.exception.detail)

    def test_unavailable_user_list_returns_503(self):
        from keycloak_service import get_all_keycloak_users
        client = Mock()
        client.get_users.side_effect = OSError("private-provider-diagnostics")
        with self.assertRaises(HTTPException) as error:
            get_all_keycloak_users(client)
        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn("private-provider-diagnostics", error.exception.detail)


class DemoSeedSafetyTests(unittest.TestCase):
    def test_production_cannot_seed_demo_data_even_with_default_realm_name(self):
        from app.seed_local import seed
        with patch.object(settings, "LOCAL_DEMO_MODE", False), \
             patch.object(settings, "KEYCLOAK_REALM", "DRK-local"), \
             patch("app.seed_local.SessionLocal") as session:
            # The legacy realm name alone must never authorize inserting demos.
            with self.assertRaises(RuntimeError):
                seed()
            session.assert_not_called()


class JWTValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.enterContext(patch.object(settings, 'LOCAL_DEMO_MODE', True))
        self.enterContext(patch.object(settings, 'ENABLE_LEGACY_BEARER', True))
        self.db = Mock()
        self.db.query.return_value.filter_by.return_value.first.return_value = None
        self.claims = {'sub': 'test-user', 'iat': int(time.time()), 'exp': int(time.time()) + 300,
                       'iss': settings.KEYCLOAK_ISSUER, 'aud': settings.KEYCLOAK_CLIENT_ID}

    def validate(self, claims):
        token = jwt.encode(claims, self.key, algorithm='RS256')
        with patch.object(security.jwks_client, 'get_signing_key_from_jwt',
                          return_value=SimpleNamespace(key=self.key.public_key())):
            return security.valid_access_token(token, self.db)

    def test_valid_token(self):
        self.assertEqual(self.validate(self.claims)['sub'], 'test-user')

    def test_wrong_issuer(self):
        with self.assertRaises(HTTPException) as error:
            self.validate({**self.claims, 'iss': 'https://attacker.invalid/realm'})
        self.assertEqual(error.exception.status_code, 401)

    def test_wrong_audience(self):
        with self.assertRaises(HTTPException) as error:
            self.validate({**self.claims, 'aud': 'account'})
        self.assertEqual(error.exception.status_code, 401)

    def test_expired_token(self):
        with self.assertRaises(HTTPException) as error:
            self.validate({**self.claims, 'exp': int(time.time()) - 1})
        self.assertEqual(error.exception.status_code, 401)

    def test_required_claims(self):
        for claim in ['exp', 'iat', 'iss', 'aud', 'sub']:
            with self.subTest(claim=claim), self.assertRaises(HTTPException):
                self.validate({key: value for key, value in self.claims.items() if key != claim})

    def test_disabled_local_user(self):
        self.db.query.return_value.filter_by.return_value.first.return_value = SimpleNamespace(is_active=False)
        with self.assertRaises(HTTPException) as error:
            self.validate(self.claims)
        self.assertEqual(error.exception.status_code, 403)

    def test_role_required_on_server(self):
        check = security.require_role('admin')
        with self.assertRaises(HTTPException) as error:
            check({'resource_access': {settings.KEYCLOAK_CLIENT_ID: {'roles': ['secretary']}}})
        self.assertEqual(error.exception.status_code, 403)
        self.assertTrue(check({'resource_access': {settings.KEYCLOAK_CLIENT_ID: {'roles': ['admin']}}}))


class UploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_size_limit_is_applied_before_full_read(self):
        stream = io.BytesIO(b'%PDF-' + b'x' * (settings.MAX_UPLOAD_SIZE + 100))
        with self.assertRaises(HTTPException) as error:
            await read_document(UploadFile(stream, filename='invoice.pdf'), {'.pdf'})
        self.assertEqual(error.exception.status_code, 413)
        self.assertEqual(stream.tell(), settings.MAX_UPLOAD_SIZE + 1)

    async def test_extension_does_not_replace_content_validation(self):
        with self.assertRaises(HTTPException) as error:
            await read_document(UploadFile(io.BytesIO(b'<html>payload</html>'), filename='invoice.pdf'), {'.pdf'})
        self.assertEqual(error.exception.status_code, 400)

    async def test_empty_file(self):
        with self.assertRaises(HTTPException):
            await read_document(UploadFile(io.BytesIO(), filename='invoice.pdf'), {'.pdf'})

    async def test_valid_xml(self):
        data = b'<?xml version="1.0"?><Invoice><ID>TEST</ID></Invoice>'
        self.assertEqual(await read_document(UploadFile(io.BytesIO(data), filename='invoice.xml'), {'.xml'}), data)

    async def test_external_entities_are_rejected(self):
        data = b'<!DOCTYPE Invoice [<!ENTITY x SYSTEM "file:///etc/passwd">]><Invoice>&x;</Invoice>'
        with self.assertRaises(HTTPException) as error:
            await read_document(UploadFile(io.BytesIO(data), filename='invoice.xml'), {'.xml'})
        self.assertEqual(error.exception.status_code, 400)

    def test_embedded_xml_rejects_dtd(self):
        with self.assertRaises(ValueError):
            parse_invoice_xml(b'<!DOCTYPE Invoice [<!ENTITY x "test">]><Invoice>&x;</Invoice>')


class MailFailureTests(unittest.TestCase):
    def test_international_domains_use_idna_for_smtp_and_preserve_graph_recipients(self):
        from email import policy
        from email.parser import BytesParser
        from core.mailbox_mime import outgoing_graph_message
        from workflows.mail import Mail, send_smtp_message

        sender = 'kasse@bücher.example.org'
        mail = Mail('Prüfung', text_body='Rechnung')
        for field in ('to', 'cc', 'bcc'):
            mail.add_address(field, f'{field}@bücher.example.org')
        recipients, raw = mail.build(sender, 'test-id')
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(parsed['From'], 'kasse@xn--bcher-kva.example.org')
        self.assertEqual(parsed['To'], 'to@xn--bcher-kva.example.org')
        self.assertEqual(parsed['Cc'], 'cc@xn--bcher-kva.example.org')
        self.assertEqual(parsed['Message-ID'], '<drk.test-id@xn--bcher-kva.example.org>')
        self.assertIsNone(parsed['Bcc'])
        self.assertNotIn(b'bcc@', raw)
        server = Mock()
        server.sendmail.return_value = {}
        send_smtp_message(server, sender, recipients, raw)
        server.sendmail.assert_called_once_with('kasse@xn--bcher-kva.example.org',
            [f'{field}@xn--bcher-kva.example.org' for field in ('to', 'cc', 'bcc')], raw)
        graph, _ = outgoing_graph_message(sender, recipients, raw, 'test-id')
        for field in ('to', 'cc', 'bcc'):
            self.assertEqual(graph[field + 'Recipients'], [{'emailAddress': {'address': f'{field}@bücher.example.org'}}])

    def test_failed_smtp_connection_never_reports_success(self):
        from workflows.mail import Mail
        with patch.object(settings, 'MAIL_ENABLED', True), patch('smtplib.SMTP', side_effect=OSError('unreachable')):
            mail = Mail('Test', text_body='Synthetic')
            mail.add_address('to', 'test@example.org')
            with self.assertRaises(RuntimeError):
                mail.send()

    def test_send_failure_propagates_to_workflow(self):
        from workflows.mail import Mail
        server = Mock()
        server.sendmail.side_effect = OSError('delivery failed')
        with patch.object(settings, 'MAIL_ENABLED', True), patch('smtplib.SMTP', return_value=server):
            mail = Mail('Test', text_body='Synthetic')
            mail.add_address('to', 'test@example.org')
            with self.assertRaises(RuntimeError):
                mail.send()


if __name__ == '__main__':
    unittest.main()
