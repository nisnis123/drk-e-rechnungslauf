"""OIDC validation for one configured Keycloak realm or Microsoft Entra tenant."""
import base64
import hashlib
import hmac
import json
import re
import time
from functools import lru_cache
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

import jwt
from pydantic import BaseModel, Field, model_validator

from core.access import ROLE_PERMISSIONS
from core.config import settings
from core.outbound_http import OutboundError, canonical_origin, request_json
from core.secrets import decrypt, encrypt, secret_hash


class OidcExchangeError(ValueError):
    """Diagnostic fields contain only application codes and sanitized HTTP metadata."""
    def __init__(self, step, failure, **details):
        self.diagnostics = {'exchange_step': step, 'failure': failure, **details}
        super().__init__('Der Austausch mit dem Anmeldedienst ist fehlgeschlagen.')


class ProviderInput(BaseModel):
    kind: str = Field(pattern="^(keycloak|microsoft)$")
    label: str = Field(min_length=1, max_length=80)
    issuer: str | None = Field(default=None, max_length=512)
    tenant_id: str | None = None
    client_id: str = Field(min_length=1, max_length=128)
    client_secret: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def validate_provider(self):
        if self.kind == "microsoft":
            self.tenant_id = str(UUID(self.tenant_id or ""))
            self.client_id = str(UUID(self.client_id))
            self.issuer = f"https://login.microsoftonline.com/{self.tenant_id}/v2.0"
        else:
            self.issuer = (self.issuer or "").rstrip("/")
            parsed = urlsplit(self.issuer)
            if (parsed.query or parsed.fragment or parsed.username or parsed.password
                    or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/realms/[A-Za-z0-9._~-]+", parsed.path)):
                raise ValueError("Bitte die vollständige Keycloak-Realm-Adresse angeben.")
            canonical_origin(self.issuer)
            if parsed.scheme != "https" and not (
                    settings.LOCAL_DEMO_MODE and self.issuer == settings.KEYCLOAK_ISSUER):
                raise ValueError("Keycloak muss HTTPS verwenden.")
        return self


def provider_key(provider):
    return secret_hash(provider["kind"] + "\n" + provider["issuer"])


def provider_from_input(value, previous=None):
    provider = value.model_dump(exclude={"client_secret"}, exclude_none=True)
    provider["revision"] = str(uuid4())
    provider["key"] = provider_key(provider)
    if value.client_secret:
        provider["secret_encrypted"] = encrypt(value.client_secret)
    elif (previous and previous["key"] == provider["key"]
          and previous["client_id"] == provider["client_id"]):
        provider["secret_encrypted"] = previous.get("secret_encrypted")
    if value.kind == "microsoft" and not provider.get("secret_encrypted"):
        raise ValueError("Für die Microsoft-Webanwendung wird ein Client-Geheimnis benötigt.")
    return provider


def public_provider(provider):
    if not provider:
        return None
    return {**{key: provider[key] for key in
               ("kind", "label", "issuer", "client_id", "tenant_id", "revision") if key in provider},
            "client_secret_configured": bool(provider.get("secret_encrypted"))}


def transport_url(provider, url):
    private_realm = ((settings.LOCAL_DEMO_MODE or settings.OIDC_ALLOW_PRIVATE_KEYCLOAK)
                     and provider["kind"] == "keycloak" and provider["issuer"] == settings.KEYCLOAK_ISSUER)
    # Keycloak's dynamic backchannel publishes the operator-configured internal
    # origin for server endpoints while retaining the public issuer/auth URL.
    if private_realm and canonical_origin(url) == canonical_origin(settings.KEYCLOAK_URL):
        return url
    if canonical_origin(url) != canonical_origin(provider["issuer"]):
        raise OutboundError("OIDC-Endpunkt gehört nicht zum konfigurierten Anbieter.")
    if private_realm:
        internal = urlsplit(settings.KEYCLOAK_URL)
        original = urlsplit(url)
        public_base = urlsplit(settings.KEYCLOAK_PUBLIC_URL).path.rstrip("/")
        if public_base and not original.path.startswith(public_base + "/"):
            raise OutboundError("OIDC-Endpunkt gehört nicht zum konfigurierten Pfad.")
        path = internal.path.rstrip("/") + original.path[len(public_base):]
        return urlunsplit((internal.scheme, internal.netloc, path, original.query, ""))
    return url


@lru_cache(maxsize=32)
def cached_discovery(issuer, kind, revision, minute):
    provider = {"issuer": issuer, "kind": kind}
    metadata = request_json(transport_url(provider, issuer + "/.well-known/openid-configuration"))
    expected_issuer = metadata.get("issuer")
    if kind == "microsoft":
        expected_issuer = (expected_issuer or "").replace("{tenantid}", issuer.split("/")[3])
    if expected_issuer != issuer:
        raise OutboundError("Der Anmeldedienst meldet einen anderen Aussteller.")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(metadata.get(key), str):
            raise OutboundError("Der Anmeldedienst ist unvollständig konfiguriert.")
        transport_url(provider, metadata[key])
    if canonical_origin(metadata["authorization_endpoint"]) != canonical_origin(issuer):
        raise OutboundError("Die Browser-Anmeldung muss die öffentliche Anbieteradresse verwenden.")
    jwks = request_json(transport_url(provider, metadata["jwks_uri"]))
    keys = jwks.get("keys", [])
    if not isinstance(keys, list) or not 1 <= len(keys) <= 64:
        raise OutboundError("Ungültige Signaturschlüssel des Anmeldedienstes.")
    return metadata, keys


def discovery(provider):
    return cached_discovery(provider["issuer"], provider["kind"], provider["revision"],
                            int(time.monotonic() // 60))


def validate_jwt(token, provider, *, audience=None, nonce=None, identity_token=False):
    if not isinstance(token, str) or len(token) > 32768:
        raise ValueError("Ungültiges Anmeldetoken.")
    header = jwt.get_unverified_header(token)
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
        raise ValueError("Ungültige Signaturparameter.")
    _, keys = discovery(provider)
    matching = [key for key in keys if key.get("kid") == header["kid"]
                and key.get("kty") == "RSA" and key.get("use", "sig") == "sig"
                and key.get("alg", "RS256") == "RS256"]
    if len(matching) != 1:
        raise ValueError("Kein eindeutiger Signaturschlüssel.")
    data = jwt.decode(token, jwt.PyJWK.from_dict(matching[0]).key, algorithms=["RS256"],
                      audience=audience or provider["client_id"], issuer=provider["issuer"],
                      leeway=30, options={"require": ["exp", "iat", "iss", "sub", "aud"]})
    if data.get("azp") and data["azp"] != provider["client_id"]:
        raise ValueError("Das Token gehört zu einer anderen Anwendung.")
    if identity_token and isinstance(data["aud"], list) and len(data["aud"]) > 1 and not data.get("azp"):
        raise ValueError("Das Token nennt keine eindeutige Anwendung.")
    if nonce is not None and (not isinstance(data.get("nonce"), str) or not hmac.compare_digest(data["nonce"], nonce)):
        raise ValueError("Die Anmeldung gehört nicht zu diesem Browser-Vorgang.")
    if identity_token and provider["kind"] == "microsoft":
        if str(UUID(data.get("tid", ""))) != provider["tenant_id"]:
            raise ValueError("Falscher Microsoft-Mandant.")
        data["oid"] = str(UUID(data.get("oid", "")))
    if not isinstance(data["sub"], str) or not 1 <= len(data["sub"]) <= 255:
        raise ValueError("Ungültige Benutzerkennung.")
    return data


def token_identity(tokens, provider, nonce):
    data = validate_jwt(tokens.get("id_token"), provider, nonce=nonce, identity_token=True)
    roles = []
    subject = data["sub"]
    if provider["kind"] == "keycloak":
        access = validate_jwt(tokens.get("access_token"), provider)
        if access["sub"] != subject:
            raise ValueError("Token gehören zu unterschiedlichen Benutzern.")
        roles = sorted(set(access.get("resource_access", {}).get(
            provider["client_id"], {}).get("roles", [])) & ROLE_PERMISSIONS.keys())
    else:
        subject = data["oid"]
    return {
        "subject": subject, "roles": roles,
        "username": data.get("preferred_username") or data.get("name") or subject,
        "email": data.get("email"),
        "first_name": data.get("given_name"), "last_name": data.get("family_name"),
    }


def _exchange_response(provider, *, code=None, verifier=None, refresh_token=None):
    """Redeem once over the pinned backchannel; validation depends on intended use."""
    step = 'provider_metadata'
    try:
        metadata, _ = discovery(provider)
        form = {"client_id": provider["client_id"]}
        if provider.get("secret_encrypted"):
            step = 'client_credentials'
            try:
                form["client_secret"] = decrypt(provider["secret_encrypted"])
            except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
                raise OidcExchangeError(step, 'SECRET_DECRYPTION_FAILED') from exc
        if refresh_token:
            form.update(grant_type="refresh_token", refresh_token=refresh_token)
        else:
            form.update(grant_type="authorization_code", code=code, code_verifier=verifier,
                        redirect_uri=settings.APP_PUBLIC_URL.rstrip("/") + "/api/v1/auth/callback")
        step = 'token_endpoint'
        tokens = request_json(transport_url(provider, metadata["token_endpoint"]), method="POST", form=form,
                              oauth_errors=True)
    except OutboundError as exc:
        details = dict(exc.oauth_details)
        if exc.status_code is not None:
            details['http_status'] = exc.status_code
        raise OidcExchangeError(step, exc.code or 'OUTBOUND_ERROR', **details) from exc
    return tokens


def exchange(provider, *, code=None, verifier=None, refresh_token=None):
    """Session creation/refresh requires usable access-token lifetime metadata."""
    tokens = _exchange_response(provider, code=code, verifier=verifier, refresh_token=refresh_token)
    if not isinstance(tokens.get("access_token"), str) or not tokens['access_token']:
        raise OidcExchangeError('token_response', 'MISSING_ACCESS_TOKEN')
    if type(tokens.get("expires_in")) not in (int, float):
        raise OidcExchangeError('token_response', 'INVALID_TOKEN_LIFETIME_TYPE')
    if not 0 < tokens["expires_in"] <= 86400:
        # Duration metadata is safe to diagnose; never expose token contents.
        details = {'token_lifetime_seconds': tokens['expires_in']} if 0 <= tokens['expires_in'] <= 31_536_000 else {}
        raise OidcExchangeError('token_response', 'INVALID_TOKEN_LIFETIME', **details)
    return tokens


def exchange_reauthentication(provider, *, code, verifier):
    """Evidence for one operation; never replace or extend the existing session.

    Entra's expires_in describes its access token, not the signed ID token.
    Reauthentication uses no Microsoft API and must not depend on that unused
    access token. Return only the ID token for full nonce, identity, expiry and
    auth_time validation by the process callback. Keycloak additionally needs
    a valid access token for its provider roles, so keeps the session checks.
    """
    if provider['kind'] != 'microsoft':
        return exchange(provider, code=code, verifier=verifier)
    tokens = _exchange_response(provider, code=code, verifier=verifier)
    return {'id_token': tokens.get('id_token')}


def authorize_url(provider, state, verifier, nonce, *, reauthenticate=False):
    metadata, _ = discovery(provider)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    parameters = {
        "client_id": provider["client_id"],
        "redirect_uri": settings.APP_PUBLIC_URL.rstrip("/") + "/api/v1/auth/callback",
        "response_type": "code", "response_mode": "query",
        "scope": "openid profile email" + (" offline_access" if provider["kind"] == "microsoft" and not reauthenticate else ""),
        "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account" if provider["kind"] == "microsoft" else "login",
    }
    if reauthenticate:
        parameters.update(prompt='login', max_age=0,
                          claims=json.dumps({'id_token': {'auth_time': {'essential': True}}}))
    return metadata["authorization_endpoint"] + "?" + urlencode(parameters)
