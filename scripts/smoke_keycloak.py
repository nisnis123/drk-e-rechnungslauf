#!/usr/bin/env python3
"""Local Admin/token API checks; no browser, login-page scraping or real-user mutations.

Requires hardened DRK-local. Creates/removes only a random synthetic realm.
Temporarily permits the existing synthetic app's test password grant, reverting
it in finally, to check token audience, roles and refresh replay protection.
"""
import base64
import json
from pathlib import Path
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from keycloak_policy import production_realm

ORIGIN = "http://localhost:8080"
EXPECTED_VERSION = "26.8.4"


def request(path, *, token=None, method="GET", data=None, form=None):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if form is not None:
        body = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        body = json.dumps(data).encode() if data is not None else None
        headers["Content-Type"] = "application/json"
    req = Request(ORIGIN + path, method=method, data=body, headers=headers)
    try:
        with urlopen(req, timeout=20) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None
    except HTTPError as error:
        body = error.read()
        try:
            value = json.loads(body)
        except ValueError:
            value = {}
        return error.code, value


def main():
    access = json.loads((Path(__file__).resolve().parents[1] / ".local/access.json").read_text())
    status, tokens = request("/realms/master/protocol/openid-connect/token", method="POST", form={
        "grant_type": "password", "client_id": "admin-cli", "username": "local-admin", "password": access["keycloak_admin_password"]})
    assert status == 200, "Local administrator authentication failed"
    token = tokens["access_token"]

    def admin(path, method="GET", data=None, expected=200):
        status, value = request("/admin/" + path, token=token, method=method, data=data)
        assert status == expected, f"Admin API {method} {path} returned {status}, expected {expected}"
        return value

    info = admin("serverinfo")
    version = info["systemInfo"]["version"]
    assert version == EXPECTED_VERSION, f"Expected Keycloak {EXPECTED_VERSION}, found {version}"
    assert any(t["name"] == "drk" for t in info["themes"]["login"])
    for name in ("master", "DRK-local"):
        realm = admin("realms/" + name)
        assert realm["loginTheme"] == "drk"
        assert realm["bruteForceProtected"] and realm["failureFactor"] == 5
        assert "length(15)" in realm["passwordPolicy"]
        assert realm["eventsEnabled"] and realm["adminEventsEnabled"] and not realm["adminEventsDetailsEnabled"]
        assert realm["ssoSessionMaxLifespan"] <= 28800
        assert realm["refreshTokenMaxReuse"] == 0 and realm["revokeRefreshToken"]

    path = "realms/DRK-local/clients/"
    client = admin(path + "?clientId=backend")[0]
    assert not client["directAccessGrantsEnabled"] and not client["implicitFlowEnabled"]
    assert not client["fullScopeAllowed"]
    assert client["redirectUris"] == ["http://localhost:3000/api/v1/auth/callback"]
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"
    assert not admin(path + client["id"] + "/optional-client-scopes")
    assert "kc-admin-api" not in client["defaultClientScopes"]
    sync = admin(path + "?clientId=drk-user-sync")[0]
    assert not sync["fullScopeAllowed"] and "kc-admin-api" in sync["defaultClientScopes"]
    endpoint = "/realms/DRK-local/protocol/openid-connect/token"
    form = {"grant_type": "password", "client_id": "backend", "username": "treasurer", "password": access["users"]["treasurer"]["password"]}
    status, error = request(endpoint, method="POST", form=form)
    assert status == 400 and error.get("error") == "unauthorized_client", "Password grant must be blocked by default"
    try:
        admin(path + client["id"], "PUT", {"directAccessGrantsEnabled": True}, expected=204)
        status, tokens = request(endpoint, method="POST", form=form)
        assert status == 200, "Explicit local test grant failed"
        # Decode only to inspect a token obtained directly from the local issuer;
        # real application signature verification is tested by the backend suite.
        payload = tokens["access_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        assert "backend" in claims["aud"]
        assert claims["resource_access"]["backend"]["roles"] == ["treasurer"]
        assert "realm-management" not in claims.get("resource_access", {})
        assert claims["exp"] - claims["iat"] <= 300
        refresh = {"grant_type": "refresh_token", "client_id": "backend", "refresh_token": tokens["refresh_token"]}
        assert request(endpoint, method="POST", form=refresh)[0] == 200
        assert request(endpoint, method="POST", form=refresh)[0] == 400, "Used refresh token was accepted again"
    finally:
        admin(path + client["id"], "PUT", {"directAccessGrantsEnabled": False}, expected=204)

    name = "drk-test-" + secrets.token_hex(6)
    created = False
    try:
        value = production_realm(name, "https://app.example.org", secrets.token_urlsafe(32))
        admin("realms", "POST", value, expected=201)
        created = True
        imported = admin("realms/" + name)
        assert imported["sslRequired"] == "all" and imported["browserFlow"] == "drk-browser-mfa"
        flow = admin("realms/" + name + "/authentication/flows/drk-password-otp/executions")
        assert any(e.get("providerId") == "auth-otp-form" and e["requirement"] == "REQUIRED" for e in flow)
        assert not admin("realms/" + name + "/users")
        client = admin("realms/" + name + "/clients?clientId=backend")[0]
        assert not client["publicClient"] and not client["directAccessGrantsEnabled"]
        for other in admin("realms/" + name + "/clients"):
            assert not (other.get("enabled") and other.get("directAccessGrantsEnabled")), "A built-in client allows a password-only shortcut"
        # Test lockout on a disposable user/realm only. HTTPS requirement stays
        # asserted above; HTTP is enabled only for this short-lived synthetic test.
        admin("realms/" + name, "PUT", {"sslRequired": "none", "quickLoginCheckMilliSeconds": 0}, expected=204)
        admin("realms/" + name + "/clients/" + client["id"], "PUT", {"directAccessGrantsEnabled": True}, expected=204)
        admin("realms/" + name + "/users", "POST", {"username": "lockout-test", "enabled": True,
              "firstName": "Test", "lastName": "Test", "email": "test@example.org",
              "credentials": [{"type": "password", "value": secrets.token_urlsafe(24), "temporary": False}]}, expected=201)
        user = admin("realms/" + name + "/users?username=lockout-test&exact=true")[0]
        admin("realms/" + name + "/users/" + user["id"] + "/reset-password", "PUT",
              {"type": "password", "value": "short", "temporary": False}, expected=400)
        for _ in range(5):
            status, failure = request("/realms/" + name + "/protocol/openid-connect/token", method="POST", form={
                "grant_type": "password", "client_id": "backend", "client_secret": value["clients"][0]["secret"],
                "username": "lockout-test", "password": "incorrect"})
            assert status in (400, 401) and failure.get("error") == "invalid_grant", f"Unexpected failure status {status}: {failure.get('error')}"
        time.sleep(1)  # Failure processing is asynchronous in Keycloak.
        attack = admin("realms/" + name + "/attack-detection/brute-force/users/" + user["id"])
        assert attack["disabled"], "Repeated failures did not trigger temporary lockout"
    finally:
        if created:
            admin("realms/" + name, "DELETE", expected=204)
    print(f"Keycloak {version}: theme discovery, realm/client defenses, exact scopes, refresh replay, production realm/MFA import, weak-password rejection and temporary lockout passed.")
    print("Temporary test realm removed; synthetic password grant disabled. Interactive login/passkey/OTP visual checks remain separate.")


if __name__ == "__main__":
    main()
