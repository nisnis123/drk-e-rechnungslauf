"""Integration clients for the five synthetic DRK-local users. No realm changes."""
import base64
from contextlib import contextmanager
import hashlib
from html.parser import HTMLParser
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
from pathlib import Path
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPErrorProcessor, ProxyHandler, Request, build_opener

APP = "http://localhost:3000"
API = "http://localhost:8000"
REALM = "http://localhost:8080/realms/DRK-local"
OIDC = REALM + "/protocol/openid-connect"
CALLBACK = APP + "/api/v1/auth/callback"
ACCESS = Path(__file__).resolve().parents[1] / ".local/access.json"


class NoRedirect(HTTPErrorProcessor):
    # Inspect every redirect before sending cookies, credentials or codes.
    def http_response(self, request, response):
        return response

    https_response = http_response


class LocalKeycloakCookies(DefaultCookiePolicy):
    # Keycloak emits Secure cookies on http://localhost. Mirror the browser
    # exception only for this exact synthetic realm, never for the app or API.
    def return_ok_secure(self, cookie, request):
        if request.full_url.startswith(REALM + "/"):
            return True
        return super().return_ok_secure(cookie, request)


def client(*, keycloak=False):
    jar = CookieJar(LocalKeycloakCookies()) if keycloak else CookieJar()
    return build_opener(ProxyHandler({}), HTTPCookieProcessor(jar), NoRedirect())


def send(http, url, *, body=None, headers=None, expected=(200,), timeout=30):
    request = Request(url, data=body, headers=headers or {})
    with http.open(request, timeout=timeout) as response:
        if response.status not in expected:
            raise RuntimeError(f"Local smoke request failed at {urlsplit(url).path} (HTTP {response.status})")
        return response.headers, response.read()


def parameters(url, endpoint):
    if not url or url.partition("?")[0] != endpoint or "#" in url or any(c.isspace() for c in url):
        raise ValueError("Unexpected local OIDC endpoint")
    query = parse_qs(urlsplit(url).query, keep_blank_values=True, max_num_fields=32)
    if any(len(values) != 1 for values in query.values()):
        raise ValueError("Ambiguous OIDC parameters")
    return {key: values[0] for key, values in query.items()}


class LoginForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.actions = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if (tag == "form" and fields.get("id") == "kc-form-login"
                and fields.get("method", "").lower() == "post"):
            self.actions.append(fields.get("action"))


def authorize(url, username):
    query = parameters(url, OIDC + "/auth")
    if (username not in {"treasurer", "secretary", "member", "outsider", "admin"}
            or query.get("client_id") != "backend" or query.get("redirect_uri") != CALLBACK
            or query.get("response_type") != "code" or query.get("code_challenge_method") != "S256"
            or not all(query.get(key) for key in ("code_challenge", "state", "nonce"))):
        raise ValueError("Expected the local backend authorization code flow with PKCE")
    # Keep Keycloak cookies separate. All three demo services share a hostname.
    provider = client(keycloak=True)
    _, page = send(provider, url)
    form = LoginForm()
    form.feed(page.decode("utf-8"))
    form.close()
    if len(form.actions) != 1:
        raise RuntimeError("Expected exactly one DRK-local login form")
    action = form.actions[0]
    target = parameters(action, REALM + "/login-actions/authenticate")
    if target.get("client_id") != "backend" or not target.get("session_code"):
        raise ValueError("Unexpected Keycloak form destination")
    password = json.loads(ACCESS.read_text())["users"][username]["password"]
    headers, _ = send(provider, action, expected=(302, 303),
                      body=urlencode({"username": username, "password": password, "credentialId": ""}).encode(),
                      headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://localhost:8080"})
    callback = headers.get("Location")
    result = parameters(callback, CALLBACK)
    if ("error" in result or not result.get("code") or result.get("state") != query["state"]
            or result.get("iss", REALM) != REALM):
        raise ValueError("Invalid local login callback")
    return callback


def api_request(http, path, *, body=None, content_type="application/json", direct=False, timeout=30):
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    headers = {"Origin": APP, "Content-Type": content_type} if data is not None else {}
    _, raw = send(http, (API if direct else APP) + "/api/v1/" + path,
                  body=data, headers=headers, timeout=timeout)
    return json.loads(raw)


@contextmanager
def app_session(username):
    """The backend owns PKCE, token exchange and session lifetime, just as in the UI."""
    http = client()
    provider = api_request(http, "auth/status").get("provider")
    if not provider or provider.get("kind") != "keycloak":
        raise RuntimeError("The local application is not configured for Keycloak")
    begin = api_request(http, "auth/begin", body={"purpose": "login", "provider_revision": provider["revision"],
                                                 "return_to": "/startseite"})
    callback = authorize(begin["url"], username)
    headers, _ = send(http, callback, expected=(303,))
    try:
        if headers.get("Location") != "/startseite":
            raise RuntimeError("Application rejected the login callback")
        session = api_request(http, "auth/session")
        if session["user"]["username"] != username or session["provider_kind"] != "keycloak":
            raise RuntimeError("Unexpected local session identity")
        yield http
    finally:
        if not api_request(http, "auth/logout", body={}).get("signed_out"):
            raise RuntimeError("Local session logout failed")
        send(http, APP + "/api/v1/auth/session", expected=(401,))


def api_tokens(username):
    """Only for tests specifically exercising the local bearer API and refresh rotation."""
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({"client_id": "backend", "redirect_uri": CALLBACK, "response_type": "code",
                       "scope": "openid profile email", "state": secrets.token_urlsafe(32),
                       "nonce": secrets.token_urlsafe(32), "code_challenge_method": "S256",
                       "code_challenge": challenge})
    result = parameters(authorize(OIDC + "/auth?" + query, username), CALLBACK)
    form = urlencode({"grant_type": "authorization_code", "client_id": "backend", "redirect_uri": CALLBACK,
                      "code": result["code"], "code_verifier": verifier})
    _, data = send(client(), OIDC + "/token", body=form.encode(),
                   headers={"Content-Type": "application/x-www-form-urlencoded"})
    return json.loads(data)
