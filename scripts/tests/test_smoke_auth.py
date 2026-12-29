"""Offline checks for the local-only login harness. No credentials or Keycloak required."""
import base64
import hashlib
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smoke_auth as auth


def login_url(**overrides):
    query = dict(state="state", nonce="nonce", client_id="backend", redirect_uri=auth.CALLBACK,
                 code_challenge_method="S256", code_challenge="challenge", response_type="code")
    return auth.OIDC + "/auth?" + urlencode({**query, **overrides})


ACTION = auth.REALM + "/login-actions/authenticate?client_id=backend&amp;session_code=example"
FORM = f'<form id="kc-form-login" method="post" action="{ACTION}"></form>'.encode()
CALLBACK = auth.CALLBACK + "?state=state&code=test-code"


class SmokeAuthTests(unittest.TestCase):
    def test_keycloak_destination_and_pkce_checked_before_any_request(self):
        for url in (login_url().replace("localhost:8080", "localhost:8080@outside.invalid"),
                    login_url().replace("DRK-local", "master"), login_url(client_id="other"),
                    login_url(redirect_uri="https://outside.invalid/"), login_url(code_challenge_method="plain"),
                    login_url(code_challenge=""), login_url() + "&state=duplicate"):
            with self.subTest(url=url), patch.object(auth, "send") as send, self.assertRaises(ValueError):
                auth.authorize(url, "treasurer")
            send.assert_not_called()

    def test_form_destination_is_checked_before_reading_credentials(self):
        for page in (b"", FORM + FORM, FORM.replace(b"post", b"get"),
                     FORM.replace(b"localhost:8080", b"outside.invalid"),
                     FORM.replace(b"backend", b"admin-cli"), FORM.replace(b"DRK-local", b"master")):
            with self.subTest(page=page), patch.object(auth, "send", return_value=({}, page)) as send, \
                    patch.object(auth, "ACCESS") as access, self.assertRaises((ValueError, RuntimeError)):
                auth.authorize(login_url(), "treasurer")
            self.assertEqual(send.call_count, 1)
            access.read_text.assert_not_called()

    def test_callback_code_state_issuer_and_exact_destination(self):
        for url in (CALLBACK.replace("localhost:3000", "outside.invalid"), CALLBACK + "&state=state",
                    CALLBACK.replace("state=state", "state=other"), CALLBACK + "&error=denied",
                    CALLBACK + "&iss=https://example.org", CALLBACK.replace("code=test-code", "code=")):
            with self.subTest(url=url), patch.object(auth, "ACCESS") as access, patch.object(
                    auth, "send", side_effect=[({}, FORM), ({"Location": url}, b"")]) as send:
                access.read_text.return_value = json.dumps({"users": {"member": {"password": "synthetic"}}})
                with self.assertRaises(ValueError):
                    auth.authorize(login_url(), "member")
                self.assertEqual(send.call_count, 2)
                self.assertEqual(send.call_args.args[1], ACTION.replace("&amp;", "&"))

    def test_cookie_exception_does_not_apply_to_other_hosts_ports_or_realms(self):
        policy = auth.LocalKeycloakCookies()
        cookie = next(iter(self._cookies()))
        self.assertTrue(policy.return_ok_secure(cookie, Request(auth.REALM + "/login-actions/authenticate")))
        for url in (auth.APP, auth.API, auth.REALM + "-other/", "http://localhost:8080/realms/master/",
                    "http://localhost:8080.evil.invalid/realms/DRK-local/"):
            with self.subTest(url=url):
                self.assertFalse(policy.return_ok_secure(cookie, Request(url)))

    @staticmethod
    def _cookies():
        from email.message import Message
        from types import SimpleNamespace
        headers = Message()
        headers.add_header("Set-Cookie", "AUTH_SESSION_ID=example; Secure; HttpOnly; Path=/realms/DRK-local/")
        jar = CookieJar()
        jar.extract_cookies(SimpleNamespace(info=lambda: headers), Request(auth.OIDC + "/auth"))
        return jar

    def test_api_tokens_use_one_time_pkce_verifier_and_not_the_password(self):
        with patch.object(auth, "authorize", return_value=CALLBACK) as login, patch.object(
                auth, "send", return_value=({}, b'{"access_token":"synthetic"}')) as send:
            self.assertEqual(auth.api_tokens("member")["access_token"], "synthetic")
            query = parse_qs(urlsplit(login.call_args.args[0]).query)
            body = parse_qs(send.call_args.kwargs["body"].decode())
            self.assertEqual(send.call_args.args[1], auth.OIDC + "/token")
            self.assertEqual(body["grant_type"], ["authorization_code"])
            self.assertNotIn("password", body)
            self.assertEqual(query["code_challenge_method"], ["S256"])
            digest = hashlib.sha256(body["code_verifier"][0].encode()).digest()
            self.assertEqual(query["code_challenge"], [base64.urlsafe_b64encode(digest).decode().rstrip("=")])

    def test_session_validates_identity_and_logs_out_even_when_upload_fails(self):
        for user in ("treasurer", "other"):
            responses = [{"provider": {"revision": "rev", "kind": "keycloak"}}, {"url": login_url()},
                         {"user": {"username": user}, "provider_kind": "keycloak"}, {"signed_out": True}]
            with self.subTest(user=user), patch.object(auth, "api_request", side_effect=responses) as api, \
                    patch.object(auth, "authorize", return_value=CALLBACK), patch.object(
                        auth, "send", return_value=({"Location": "/startseite"}, b"")) as send:
                with self.assertRaisesRegex(RuntimeError, "upload" if user == "treasurer" else "identity"):
                    with auth.app_session("treasurer"):
                        raise RuntimeError("upload")
                self.assertEqual([c.args[1] for c in api.call_args_list],
                                 ["auth/status", "auth/begin", "auth/session", "auth/logout"])
                self.assertEqual(send.call_args.args[1], auth.APP + "/api/v1/auth/session")
                self.assertEqual(send.call_args.kwargs["expected"], (401,))
