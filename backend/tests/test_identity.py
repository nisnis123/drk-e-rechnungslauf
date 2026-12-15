"""Real signed JWTs and HTTP flows against a disposable database; no real tenant."""
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Response
from fastapi.testclient import TestClient
from invoice_fixture_ids import invoice_fixture_id
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import test_api  # noqa: F401 -- registers the SQLite compiler for the legacy MySQL BLOB type.
from app.app import app
from core import oidc, outbound_http
from core.browser_sessions import create_session, new_identity, utcnow
from core.config import settings
from core.secrets import decrypt
from database import Base, get_db
from models.identity import AppConfiguration, BrowserSession, LoginAttempt, UserIdentity
from models.user import User


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        cls.jwk.update(kid="test", use="sig", alg="RS256")

    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)

        def db_dependency():
            with self.sessions() as db:
                try:
                    yield db
                except BaseException:
                    db.rollback()
                    raise
        app.dependency_overrides[get_db] = db_dependency
        self.addCleanup(app.dependency_overrides.clear)
        for name, value in {"APP_PUBLIC_URL": "https://app.example.org", "LOCAL_DEMO_MODE": False,
                            "ENABLE_LEGACY_BEARER": False, "SETUP_TOKEN": "installation-secret",
                            "CONFIG_ENCRYPTION_KEY": Fernet.generate_key().decode()}.items():
            self.enterContext(patch.object(settings, name, value))
        self.provider = oidc.provider_from_input(oidc.ProviderInput(
            kind="keycloak", label="Test", issuer="https://login.example.org/realms/test", client_id="invoices"))
        metadata = {"authorization_endpoint": self.provider["issuer"] + "/auth",
                    "token_endpoint": self.provider["issuer"] + "/token"}
        self.enterContext(patch("core.oidc.discovery", return_value=(metadata, [self.jwk])))
        self.enterContext(patch("api.identity.discovery", return_value=(metadata, [self.jwk])))
        self.client = self.enterContext(TestClient(app, base_url=settings.APP_PUBLIC_URL, follow_redirects=False))
        self.origin = {"Origin": settings.APP_PUBLIC_URL}
        self.setup_headers = {**self.origin, "X-Setup-Token": settings.SETUP_TOKEN}
        with self.sessions() as db:
            db.add(AppConfiguration(id=1, revision=1, active_provider=self.provider, organization={}))
            db.commit()

    def signed(self, provider=None, **claims):
        provider = provider or self.provider
        payload = {"sub": "subject-A", "iat": int(time.time()), "exp": int(time.time()) + 300,
                   "iss": provider["issuer"], "aud": provider["client_id"], **claims}
        return jwt.encode(payload, self.key, algorithm="RS256", headers={"kid": "test"})

    def start(self, purpose="login", provider=None, headers=None):
        result = self.client.post("/api/v1/auth/begin", headers=headers or self.origin,
                                  json={"purpose": purpose, "provider_revision": (provider or self.provider)["revision"]})
        self.assertEqual(result.status_code, 200, result.text)
        return parse_qs(urlsplit(result.json()["url"]).query)

    def callback(self, query, provider=None, **claims):
        provider = provider or self.provider
        tokens = {"access_token": self.signed(provider, **claims),
                  "id_token": self.signed(provider, nonce=query["nonce"][0], **claims),
                  "refresh_token": "server-only-refresh-secret", "expires_in": 300}
        with patch("api.identity.exchange", return_value=tokens) as exchange:
            result = self.client.get("/api/v1/auth/callback", params={"state": query["state"][0], "code": "single-use-code"})
        return result, exchange

    def local_session(self, *, roles=None, provider=None, username="administrator", subject="admin-sub"):
        provider = provider or self.provider
        with self.sessions() as db:
            user = User(keycloak_id=str(uuid4()), username=username, email=username + "@example.org", is_active=True)
            db.add(user)
            db.flush()
            identity = new_identity(db, provider, subject, user, roles=roles or [])
            response = Response()
            create_session(db, identity, provider, {"roles": []},
                           {"refresh_token": "refresh", "expires_in": 300}, response)
            db.commit()
            raw = response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
            self.client.cookies.set("__Host-drk_session", raw, domain="app.example.org", path="/")
            return user.id

    def test_nonce_issuer_audience_azp_and_tenant_are_checked(self):
        for change in [{"nonce": "wrong"}, {"aud": "other"}, {"iss": "https://other.invalid"},
                       {"azp": "other"}, {"aud": [self.provider["client_id"], "extra"]}, {"exp": 1}]:
            with self.subTest(change=change), self.assertRaises((ValueError, jwt.InvalidTokenError)):
                oidc.validate_jwt(self.signed(**{**{"nonce": "expected"}, **change}), self.provider,
                                  nonce="expected", identity_token=True)
        microsoft = oidc.provider_from_input(oidc.ProviderInput(
            kind="microsoft", label="MS", tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret="private-secret"))
        for claims in [{"tid": str(uuid4()), "oid": str(uuid4())},
                       {"tid": microsoft["tenant_id"], "oid": "invalid-object-id"}]:
            with self.assertRaises(ValueError):
                oidc.validate_jwt(self.signed(microsoft, **claims), microsoft, identity_token=True)
        claims = {"tid": microsoft["tenant_id"], "oid": str(uuid4())}
        self.assertEqual(oidc.validate_jwt(self.signed(microsoft, **claims), microsoft,
                                          identity_token=True)["oid"], claims["oid"])

    def test_login_requires_same_origin_and_current_provider(self):
        body = {"purpose": "login", "provider_revision": self.provider["revision"]}
        for headers in ({}, {"Origin": "https://evil.example.org"}):
            self.assertEqual(self.client.post("/api/v1/auth/begin", json=body, headers=headers).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/begin", json={**body, "provider_revision": str(uuid4())},
                                          headers=self.origin).status_code, 409)

    def test_browser_bound_callback_single_use_and_no_token_response(self):
        query = self.start()
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertIn("HttpOnly", self.client.cookies.get("__Host-drk_login") and
                      self.client.post("/api/v1/auth/begin", headers=self.origin,
                          json={"purpose": "login", "provider_revision": self.provider["revision"]}).headers["set-cookie"])
        # Starting a second flow invalidates the first browser binding.
        result, exchange = self.callback(query)
        exchange.assert_not_called()
        self.assertIn("error=", result.headers["location"])
        query = self.start()
        result, exchange = self.callback(query)
        self.assertEqual(result.headers["location"], "/startseite")
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("Secure", result.headers["set-cookie"])
        self.assertIn("SameSite=lax", result.headers["set-cookie"])
        replay, exchange = self.callback(query)
        exchange.assert_not_called()
        self.assertIn("error=", replay.headers["location"])
        session = self.client.get("/api/v1/auth/session")
        self.assertEqual(session.status_code, 200)
        self.assertNotIn("access_token", session.text)
        self.assertNotIn("refresh_token", session.text)
        self.assertNotIn("id_token", session.text)
        with self.sessions() as db:
            stored = db.query(BrowserSession).one()
            self.assertNotIn("server-only-refresh-secret", stored.tokens_encrypted)
            self.assertEqual(decrypt(stored.tokens_encrypted)["refresh_token"], "server-only-refresh-secret")

    def test_notification_destination_survives_login_and_rejects_external_redirects(self):
        for destination in [f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(17)}',
                            f'/rechnungen/RechnungsausgangEinzelansicht?id={invoice_fixture_id(42)}', f'/rechnungen/RechnungsDetails?id={invoice_fixture_id(42)}',
                            '/budget/buchungen?budget=3', '/posteingang',
                            '/posteingang?document=00000000-1111-2222-3333-444444444444']:
            result = self.client.post('/api/v1/auth/begin', headers=self.origin,
                json={'purpose':'login', 'provider_revision':self.provider['revision'], 'return_to':destination})
            self.assertEqual(result.status_code, 200, result.text)
            query = parse_qs(urlsplit(result.json()['url']).query)
            callback, _ = self.callback(query)
            self.assertEqual(callback.headers['location'], destination)
        for destination in ['https://evil.example.org', '//evil.example.org',
                            f'/rechnungen/RechnungseingangEinzelansicht?id={invoice_fixture_id(1)}&redirect=https://evil.example.org',
                            '/%2f%2fevil.example.org', '/rechnungen/RechnungseingangEinzelansicht?id=-1',
                            '/posteingang?document=../../secret',
                            '/posteingang?document=00000000-1111-2222-3333-444444444444&redirect=https://evil.example.org']:
            result = self.client.post('/api/v1/auth/begin', headers=self.origin,
                json={'purpose':'login', 'provider_revision':self.provider['revision'], 'return_to':destination})
            self.assertEqual(result.status_code, 422, result.text)

    def test_cookie_write_requires_origin_and_logout_revokes_session(self):
        self.local_session(roles=["admin"])
        self.assertEqual(self.client.post("/api/v1/auth/logout").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/org-units/", json={"name": "CSRF"}).status_code, 403)
        cookie = self.client.cookies.get("__Host-drk_session")
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers=self.origin).status_code, 200)
        self.client.cookies.set("__Host-drk_session", cookie, domain="app.example.org", path="/")
        self.assertEqual(self.client.get("/api/v1/auth/session").status_code, 401)

    def test_deactivated_identity_and_expired_session_are_denied(self):
        self.local_session()
        with self.sessions() as db:
            identity = db.query(UserIdentity).one()
            identity.active = False
            db.commit()
        self.assertEqual(self.client.get("/api/v1/auth/session").status_code, 403)
        with self.sessions() as db:
            self.assertEqual(db.query(BrowserSession).count(), 0)
        self.local_session(username="second", subject="second")
        with self.sessions() as db:
            db.query(BrowserSession).one().last_seen_at = utcnow() - timedelta(hours=1)
            db.commit()
        self.assertEqual(self.client.get("/api/v1/auth/session").status_code, 401)

    def test_refresh_is_server_side_and_updates_provider_roles(self):
        self.local_session()
        with self.sessions() as db:
            db.query(BrowserSession).one().refresh_after = utcnow() - timedelta(seconds=1)
            db.commit()
        tokens = {"access_token": self.signed(sub="admin-sub", resource_access={"invoices": {"roles": ["org_reader"]}}),
                  "expires_in": 300, "refresh_token": "rotated"}
        with patch("core.browser_sessions.exchange", return_value=tokens) as exchange:
            result = self.client.get("/api/v1/auth/session")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["access"]["roles"], ["org_reader"])
        exchange.assert_called_once()
        with self.sessions() as db:
            self.assertEqual(decrypt(db.query(BrowserSession).one().tokens_encrypted)["refresh_token"], "rotated")

    def test_email_does_not_link_accounts(self):
        original_id = self.local_session(roles=["admin"])
        self.client.cookies.clear()
        query = self.start()
        result, _ = self.callback(query, email="administrator@example.org", preferred_username="administrator")
        self.assertEqual(result.headers["location"], "/startseite")
        session = self.client.get("/api/v1/auth/session").json()
        self.assertNotEqual(session["user"]["id"], str(original_id))
        self.assertEqual(session["access"]["roles"], [])

    def test_unknown_microsoft_identity_cannot_self_provision(self):
        provider = oidc.provider_from_input(oidc.ProviderInput(
            kind="microsoft", label="MS", tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret="private-secret"))
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = provider
            db.commit()
        query = self.start(provider=provider)
        result, _ = self.callback(query, provider=provider, tid=provider["tenant_id"], oid=str(uuid4()))
        self.assertIn("error=", result.headers["location"])
        with self.sessions() as db:
            self.assertEqual(db.query(User).count(), 0)

    def test_setup_requires_secret_and_test_before_activation(self):
        with self.sessions() as db:
            db.get(AppConfiguration, 1).active_provider = None
            db.commit()
        self.assertEqual(self.client.get("/api/v1/admin/identity").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/admin/identity/activate", headers=self.setup_headers,
                                          json={"revision": 1}).status_code, 409)
        proposal = self.client.post("/api/v1/admin/identity/proposal", headers=self.setup_headers,
                                   json={"revision": 1, "provider": {"kind": "keycloak", "label": "Prepared",
                                         "issuer": self.provider["issuer"], "client_id": "invoices", "client_secret": "secret-value"}})
        self.assertEqual(proposal.status_code, 200, proposal.text)
        self.assertNotIn("secret-value", proposal.text)
        self.assertNotIn("secret_encrypted", proposal.text)
        with self.sessions() as db:
            candidate = db.get(AppConfiguration, 1).candidate_provider
        query = self.start("setup", candidate, self.setup_headers)
        result, _ = self.callback(query, candidate)
        self.assertEqual(result.headers["location"], "/einrichtung?verified=1")
        activated = self.client.post("/api/v1/admin/identity/activate", headers=self.setup_headers, json={"revision": 2})
        self.assertEqual(activated.status_code, 200, activated.text)
        self.assertIn("admin", self.client.get("/api/v1/auth/session").json()["access"]["roles"])
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/v1/admin/identity", headers=self.setup_headers).status_code, 401)

    def test_cutover_preserves_admin_and_revokes_old_sessions(self):
        original_id = self.local_session(roles=["admin"])
        old_session = self.client.cookies.get("__Host-drk_session")
        proposal = self.client.post("/api/v1/admin/identity/proposal", headers=self.origin,
                                   json={"revision": 1, "provider": {"kind": "microsoft", "label": "New",
                                         "tenant_id": str(uuid4()), "client_id": str(uuid4()), "client_secret": "secret"}})
        self.assertEqual(proposal.status_code, 200, proposal.text)
        with self.sessions() as db:
            candidate = db.get(AppConfiguration, 1).candidate_provider
        query = self.start("switch", candidate)
        result, _ = self.callback(query, candidate, tid=candidate["tenant_id"], oid=str(uuid4()))
        self.assertEqual(result.headers["location"], "/administration/identitaet?verified=1")
        self.assertEqual(self.client.post("/api/v1/admin/identity/activate", headers=self.origin,
                                          json={"revision": 1}).status_code, 409)
        result = self.client.post("/api/v1/admin/identity/activate", headers=self.origin, json={"revision": 2})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.get("/api/v1/auth/session").json()["user"]["id"], str(original_id))
        self.client.cookies.set("__Host-drk_session", old_session, domain="app.example.org", path="/")
        self.assertEqual(self.client.get("/api/v1/auth/session").status_code, 401)

    def test_cutover_proof_cannot_be_used_by_a_different_admin_session(self):
        self.local_session(roles=["admin"])
        with self.sessions() as db:
            db.get(AppConfiguration, 1).candidate_provider = self.provider
            db.commit()
        query = self.start("switch")
        self.callback(query)
        self.local_session(roles=["admin"], username="second-admin", subject="second-admin")
        result = self.client.post("/api/v1/admin/identity/activate", headers=self.origin, json={"revision": 1})
        self.assertEqual(result.status_code, 409)

    def test_validation_does_not_echo_secrets(self):
        self.local_session(roles=["admin"])
        result = self.client.post("/api/v1/admin/identity/proposal", headers=self.origin,
                                  json={"revision": 1, "provider": {"kind": "microsoft", "label": "MS",
                                        "client_id": "invalid", "client_secret": "never-echo-this"}})
        self.assertEqual(result.status_code, 422)
        self.assertNotIn("never-echo-this", result.text)

    def test_discard_invalidates_test_proof_but_preserves_active_session(self):
        self.local_session(roles=["admin"])
        with self.sessions() as db:
            db.get(AppConfiguration, 1).candidate_provider = self.provider
            db.commit()
        query = self.start("switch")
        self.callback(query)
        response = self.client.request("DELETE", "/api/v1/admin/identity/proposal",
                                       json={"revision": 1}, headers=self.origin)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/session").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/admin/identity/activate", headers=self.origin,
                                          json={"revision": 2}).status_code, 409)
        with self.sessions() as db:
            self.assertIsNone(db.get(AppConfiguration, 1).candidate_provider)
            self.assertEqual(db.query(LoginAttempt).count(), 0)


class OutboundTests(unittest.TestCase):
    def test_keycloak_backchannel_exception_is_exact_and_provider_bound(self):
        provider = {"kind": "keycloak", "issuer": "http://localhost:8080/realms/DRK-local"}
        with patch.object(settings, "LOCAL_DEMO_MODE", True), \
                patch.object(settings, "KEYCLOAK_ISSUER", provider["issuer"]), \
                patch.object(settings, "KEYCLOAK_URL", "http://keycloak:8080"), \
                patch.object(settings, "KEYCLOAK_PUBLIC_URL", "http://localhost:8080"):
            path = "/realms/DRK-local/protocol/openid-connect/token"
            self.assertEqual(oidc.transport_url(provider, "http://keycloak:8080" + path),
                             "http://keycloak:8080" + path)
            self.assertEqual(oidc.transport_url(provider, "http://localhost:8080" + path),
                             "http://keycloak:8080" + path)
            for target in ["http://db:3306", "http://169.254.169.254", "http://keycloak:8081"]:
                with self.assertRaises(outbound_http.OutboundError):
                    oidc.transport_url(provider, target)
            with self.assertRaises(outbound_http.OutboundError):
                oidc.transport_url({**provider, "issuer": "https://other.example.org/realms/test"},
                                   "http://keycloak:8080" + path)

    def test_production_startup_needs_no_keycloak_configuration(self):
        environment = {key: value for key, value in os.environ.items() if not key.startswith("KEYCLOAK_")}
        environment.update(DATABASE_URL="sqlite://", LOCAL_DEMO_MODE="false", ENABLE_LEGACY_BEARER="false",
                           APP_PUBLIC_URL="https://app.example.org", CONFIG_ENCRYPTION_KEY=Fernet.generate_key().decode())
        result = subprocess.run([sys.executable, "-c",
            "from app.identity_bootstrap import initialize; from sqlalchemy.orm import configure_mappers; "
            "configure_mappers(); initialize(); import app.app"], env=environment, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_internal_ipv4_ipv6_and_mixed_dns_are_rejected(self):
        for addresses in [["127.0.0.1"], ["169.254.169.254"], ["::1"], ["8.8.8.8", "10.1.2.3"]]:
            with self.subTest(addresses=addresses), patch.object(settings, "LOCAL_DEMO_MODE", False), \
                    patch.object(settings, "OIDC_ALLOW_PRIVATE_KEYCLOAK", False), \
                    patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", (ip, 443)) for ip in addresses]), \
                    self.assertRaises(outbound_http.OutboundError):
                outbound_http.request_bytes("https://service.example.org/token")

    def test_dns_is_pinned_and_tls_identity_stays_original(self):
        response = Mock(status=200, headers={})
        response.read.return_value = b"{}"
        pool = Mock()
        pool.urlopen.return_value = response
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("8.8.8.8", 443))]), \
                patch("urllib3.HTTPSConnectionPool", return_value=pool) as connection:
            self.assertEqual(outbound_http.request_json("https://service.example.org/token"), {})
        self.assertEqual(connection.call_args.args, ("8.8.8.8",))
        self.assertEqual(connection.call_args.kwargs["assert_hostname"], "service.example.org")
        self.assertEqual(connection.call_args.kwargs["server_hostname"], "service.example.org")
        self.assertFalse(pool.urlopen.call_args.kwargs["redirect"])
        self.assertFalse(pool.urlopen.call_args.kwargs["retries"])
