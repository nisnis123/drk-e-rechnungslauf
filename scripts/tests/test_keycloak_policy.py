import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keycloak_policy import APP_ROLES, app_client, origin, production_realm, realm_policy
from prepare_keycloak_production import prepare


class KeycloakPolicyTests(unittest.TestCase):
    def test_production_rejects_insecure_or_ambiguous_origins(self):
        for bad in ("http://login.example.org", "https://*.example.org", "https://a:b@example.org",
                    "https://example.org/callback", "https://example.org?x=1", "https://example.org/#x",
                    "https://example.org\nINJECT=true", "https://example.org:bad", "https://example.org/${bad}"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                origin(bad)
        self.assertEqual(origin("https://example.org:8443/"), "https://example.org:8443")

    def test_password_grant_never_enabled_by_default(self):
        self.assertFalse(app_client("http://localhost:3000", local=True)["directAccessGrantsEnabled"])
        self.assertTrue(app_client("http://localhost:3000", local=True, test_password_grant=True)["directAccessGrantsEnabled"])
        with self.assertRaises(ValueError):
            app_client("https://app.example.org", secret="secret", test_password_grant=True)
        with self.assertRaises(ValueError):
            app_client("http://untrusted.example.org", local=True)

    def test_form_redirects_allow_only_the_configured_application(self):
        def csp(policy):
            return policy["browserSecurityHeaders"]["contentSecurityPolicy"]
        self.assertIn("form-action 'self' http://localhost:3000;", csp(realm_policy(local=True)))
        self.assertIn("form-action 'self';", csp(realm_policy(local=True, administrative=True)))
        self.assertIn("form-action 'self' https://app.example.org;", csp(production_realm("verein", "https://app.example.org", "secret")))
        self.assertIn("form-action 'self' https://admin.example.org;", csp(realm_policy(administrative=True, redirect_origin="https://admin.example.org")))
        for invalid in ("https://*.example.org", "https://app.example.org;", "https://app.example.org,https://evil.example", "https://app.example.org; form-action *", "http://app.example.org"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                realm_policy(redirect_origin=invalid)

    def test_production_client_constrains_redirect_grants_and_roles(self):
        client = app_client("https://app.example.org", secret="secret")
        self.assertFalse(client["publicClient"])
        self.assertEqual(client["redirectUris"], ["https://app.example.org/api/v1/auth/callback"])
        self.assertEqual(client["attributes"]["pkce.code.challenge.method"], "S256")
        self.assertFalse(client["implicitFlowEnabled"])
        self.assertFalse(client["fullScopeAllowed"])
        self.assertEqual(client["optionalClientScopes"], [])
        self.assertFalse(client["serviceAccountsEnabled"])

    def test_security_policy_has_bounded_sessions_and_safe_event_details(self):
        for local in (False, True):
            policy = realm_policy(local=local)
            self.assertTrue(policy["bruteForceProtected"])
            self.assertEqual(policy["failureFactor"], 5)
            self.assertFalse(policy["permanentLockout"])
            self.assertLessEqual(policy["accessTokenLifespan"], 300)
            self.assertLessEqual(policy["ssoSessionMaxLifespan"], 28800)
            self.assertFalse(policy["adminEventsDetailsEnabled"])
            self.assertFalse(policy["registrationAllowed"])
            self.assertTrue(policy["revokeRefreshToken"])
            self.assertEqual(policy["refreshTokenMaxReuse"], 0)
            self.assertEqual(policy["sslRequired"], "none" if local else "all")
        self.assertIn("length(15)", realm_policy()["passwordPolicy"])

    def test_production_has_no_test_users_and_no_optional_second_factor(self):
        realm = production_realm("verein", "https://app.example.org", "secret")
        self.assertEqual(realm["users"], [])
        self.assertEqual([c["clientId"] for c in realm["clients"] if c["enabled"]], ["backend"])
        self.assertTrue(all(not c["directAccessGrantsEnabled"] for c in realm["clients"]))
        self.assertEqual(realm["clientScopeMappings"]["backend"][0]["roles"], list(APP_ROLES))
        executions = realm["authenticationFlows"][1]["authenticationExecutions"]
        self.assertEqual([e["requirement"] for e in executions], ["REQUIRED", "REQUIRED"])
        self.assertEqual(executions[-1]["authenticator"], "auth-otp-form")
        for bad in ("master", "DRK-local", "../../other", "", "name\n"):
            with self.assertRaises(ValueError):
                production_realm(bad, "https://app.example.org", "secret")

    def test_generator_preserves_existing_installation_and_separates_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "production"
            params = dict(realm="verein", app_origin="https://app.example.org", login_origin="https://login.example.org", admin_origin="https://admin.example.org")
            prepare(output, **params)
            original = (output / "app-client.json").read_bytes()
            with self.assertRaises(FileExistsError):
                prepare(output, **params)
            self.assertEqual(original, (output / "app-client.json").read_bytes())
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            self.assertEqual((output / "keycloak.env").stat().st_mode & 0o777, 0o600)
            self.assertEqual((output / "app-client.json").stat().st_mode & 0o777, 0o600)
            self.assertGreater(len(json.loads(original)["client_secret"]), 40)
            master = json.loads((output / "master-realm-settings.json").read_text())
            self.assertIn("form-action 'self' https://admin.example.org;", master["browserSecurityHeaders"]["contentSecurityPolicy"])
            with self.assertRaises(ValueError):
                prepare(Path(directory) / "other", **{**params, "admin_origin": params["login_origin"]})


if __name__ == "__main__":
    unittest.main()
