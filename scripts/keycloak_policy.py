"""Shared, secret-free Keycloak defaults for local and production installations."""
from urllib.parse import urlsplit
import re

APP_ROLES = ("admin", "treasurer", "secretary", "org_reader", "org_editor", "auditor")
THEME = "drk"
SYNC_READ_ROLES = ("view-users", "query-users", "view-clients")


def origin(value, *, local=False):
    parsed = urlsplit(value)
    if (parsed.scheme != ("http" if local else "https") or not parsed.hostname
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or any(c.isspace() for c in value)
            or any(c in value for c in "*\\\"'${};,<>()`")):
        raise ValueError("An exact HTTPS origin without path, credentials or wildcards is required.")
    if local and value.rstrip("/") != "http://localhost:3000":
        raise ValueError("The HTTP exception is limited to the synthetic local application.")
    # Accessing .port also rejects invalid ports.
    parsed.port
    return value.rstrip("/")


def realm_policy(*, local=False, administrative=False, redirect_origin=None):
    # Chromium applies form-action to redirects after a successful login POST.
    # Permit only this installation's existing app/admin destination, never '*'.
    if redirect_origin is None and local and not administrative:
        redirect_origin = "http://localhost:3000"
    form_sources = "'self'"
    if redirect_origin is not None:
        form_sources += " " + origin(redirect_origin, local=local)
    return {
        "loginTheme": THEME,
        "displayName": "Rechnungsverwaltung" if not administrative else "Rechnungsverwaltung · Administration",
        "internationalizationEnabled": True, "supportedLocales": ["de", "en"], "defaultLocale": "de",
        "sslRequired": "none" if local else "all",
        "registrationAllowed": False, "registrationEmailAsUsername": False,
        "editUsernameAllowed": False, "duplicateEmailsAllowed": False,
        "rememberMe": False, "resetPasswordAllowed": False,
        "passwordPolicy": "length(15) and notUsername(undefined) and notEmail(undefined) and hashAlgorithm(argon2)",
        "bruteForceProtected": True, "permanentLockout": False,
        "maxTemporaryLockouts": 0, "failureFactor": 5,
        "waitIncrementSeconds": 60, "maxFailureWaitSeconds": 900,
        "maxDeltaTimeSeconds": 43200, "quickLoginCheckMilliSeconds": 1000,
        "minimumQuickLoginWaitSeconds": 60,
        "accessTokenLifespan": 60 if administrative else 300,
        "ssoSessionIdleTimeout": 900 if administrative else 1800,
        "ssoSessionMaxLifespan": 14400 if administrative else 28800,
        "clientSessionIdleTimeout": 900 if administrative else 1800,
        "clientSessionMaxLifespan": 14400 if administrative else 28800,
        "accessCodeLifespan": 60, "accessCodeLifespanLogin": 300,
        "accessCodeLifespanUserAction": 300,
        "actionTokenGeneratedByAdminLifespan": 3600,
        "actionTokenGeneratedByUserLifespan": 300,
        "revokeRefreshToken": True, "refreshTokenMaxReuse": 0,
        "offlineSessionMaxLifespanEnabled": True,
        "offlineSessionIdleTimeout": 1800, "offlineSessionMaxLifespan": 28800,
        "eventsEnabled": True, "eventsExpiration": 2592000,
        "eventsListeners": ["jboss-logging"],
        "enabledEventTypes": ["LOGIN", "LOGIN_ERROR", "LOGOUT", "LOGOUT_ERROR",
                              "UPDATE_PASSWORD", "UPDATE_PASSWORD_ERROR", "UPDATE_CREDENTIAL",
                              "REMOVE_CREDENTIAL", "RESET_PASSWORD", "RESET_PASSWORD_ERROR",
                              "USER_DISABLED_BY_TEMPORARY_LOCKOUT", "REFRESH_TOKEN_ERROR"],
        "adminEventsEnabled": True, "adminEventsDetailsEnabled": False,
        "webAuthnPolicyUserVerificationRequirement": "required",
        "webAuthnPolicyPasswordlessUserVerificationRequirement": "required",
        "browserSecurityHeaders": {
            "contentSecurityPolicy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action " + form_sources + ";",
            "contentSecurityPolicyReportOnly": "",
            "xFrameOptions": "SAMEORIGIN", "xContentTypeOptions": "nosniff",
            "referrerPolicy": "no-referrer", "xRobotsTag": "none",
            "strictTransportSecurity": "" if local else "max-age=31536000",
        },
    }


def app_client(app_origin, *, local=False, test_password_grant=False, secret=None):
    app_origin = origin(app_origin, local=local)
    if test_password_grant and not local:
        raise ValueError("Password grant is restricted to explicit synthetic local tests.")
    if not local and not secret:
        raise ValueError("The production backend requires a confidential client secret.")
    result = {
        "clientId": "backend", "enabled": True, "protocol": "openid-connect",
        "publicClient": local, "standardFlowEnabled": True,
        "implicitFlowEnabled": False, "directAccessGrantsEnabled": bool(test_password_grant),
        "serviceAccountsEnabled": False, "fullScopeAllowed": False,
        "redirectUris": [app_origin + "/api/v1/auth/callback"], "webOrigins": [app_origin],
        "attributes": {"pkce.code.challenge.method": "S256",
                       "post.logout.redirect.uris": app_origin,
                       "oauth2.device.authorization.grant.enabled": "false",
                       "oidc.ciba.grant.enabled": "false",
                       "standard.token.exchange.enabled": "false"},
        "defaultClientScopes": ["basic", "profile", "email", "roles", "web-origins"],
        "optionalClientScopes": [],
        "protocolMappers": [{"name": "backend-audience", "protocol": "openid-connect",
                             "protocolMapper": "oidc-audience-mapper",
                             "config": {"included.client.audience": "backend", "id.token.claim": "false",
                                        "access.token.claim": "true"}}],
    }
    if secret:
        result["secret"] = secret
        result["clientAuthenticatorType"] = "client-secret"
    return result


def production_realm(name, app_origin, client_secret):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", name) or name.lower() in ("master", "drk-local"):
        raise ValueError("Choose a distinct production realm name (letters, digits, dash, underscore).")
    # Mandatory OTP after the password. Keycloak's built-in OTP authenticator
    # enrolls a missing credential; removing an OTP does not bypass this flow.
    return {
        "realm": name, "enabled": True, **realm_policy(redirect_origin=app_origin),
        "roles": {"client": {"backend": [{"name": role} for role in APP_ROLES]}},
        "clients": [app_client(app_origin, secret=client_secret),
                    # No password-only shortcut through Keycloak's built-in CLI
                    # client. Realm administration belongs to private master.
                    {"clientId": "admin-cli", "enabled": False, "protocol": "openid-connect",
                     "publicClient": True, "standardFlowEnabled": False, "implicitFlowEnabled": False,
                     "directAccessGrantsEnabled": False, "serviceAccountsEnabled": False},
                    {"clientId": "security-admin-console", "enabled": False, "protocol": "openid-connect",
                     "publicClient": True, "standardFlowEnabled": False, "implicitFlowEnabled": False,
                     "directAccessGrantsEnabled": False, "serviceAccountsEnabled": False}],
        "clientScopeMappings": {"backend": [{"client": "backend", "roles": list(APP_ROLES)}]},
        "users": [],
        "browserFlow": "drk-browser-mfa",
        "authenticationFlows": [
            {"alias": "drk-browser-mfa", "providerId": "basic-flow", "topLevel": True, "builtIn": False,
             "authenticationExecutions": [
                 {"authenticator": "auth-cookie", "requirement": "ALTERNATIVE", "priority": 10, "userSetupAllowed": False, "authenticatorFlow": False},
                 {"flowAlias": "drk-password-otp", "requirement": "ALTERNATIVE", "priority": 20, "userSetupAllowed": False, "authenticatorFlow": True}]},
            {"alias": "drk-password-otp", "providerId": "basic-flow", "topLevel": False, "builtIn": False,
             "authenticationExecutions": [
                 {"authenticator": "auth-username-password-form", "requirement": "REQUIRED", "priority": 10, "userSetupAllowed": False, "authenticatorFlow": False},
                 {"authenticator": "auth-otp-form", "requirement": "REQUIRED", "priority": 20, "userSetupAllowed": True, "authenticatorFlow": False}]},
        ],
    }
