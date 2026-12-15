"""Bounded HTTPS requests with DNS pinning and no redirects or environment proxy.

The only development exception is the exact Keycloak origin configured by the
operator in the local Docker environment, never a user-supplied internal URL.
"""
import ipaddress
import json
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import certifi
import urllib3

from core.config import settings


class OutboundError(ValueError):
    def __init__(self, message, *, status_code=None, code=None, oauth_details=None):
        self.status_code = status_code
        self.code = code
        self.oauth_details = oauth_details or {}
        super().__init__(message)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict
    body: bytes


def oauth_error_details(body):
    """Allowlist diagnostics, never retain provider prose, URLs or credentials."""
    if len(body) > 16384:
        return {}
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    result = {}
    known_errors = {'invalid_request', 'invalid_client', 'invalid_grant', 'unauthorized_client',
                    'unsupported_grant_type', 'invalid_scope', 'access_denied', 'interaction_required',
                    'login_required', 'consent_required', 'temporarily_unavailable', 'server_error'}
    if isinstance(data.get('error'), str) and data['error'] in known_errors:
        result['oauth_error'] = data['error']
    codes = data.get('error_codes')
    if isinstance(codes, list):
        safe_codes = [code for code in codes[:5] if type(code) is int and 0 < code < 1_000_000_000]
        if safe_codes:
            result['aadsts_codes'] = safe_codes
    for field in ('trace_id', 'correlation_id'):
        value = data.get(field)
        if isinstance(value, str) and len(value) == 36:
            try:
                result[field] = str(UUID(value))
            except ValueError:
                pass
    return result


def canonical_origin(url):
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.fragment or not parsed.hostname:
        raise OutboundError("Ungültige Dienstadresse.")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise OutboundError("Ungültiger Dienstport.") from exc
    return f"{parsed.scheme}://{parsed.hostname.lower()}:{port}"


def request_bytes(url, *, method="GET", form=None, body=None, headers=None, max_bytes=1024 * 1024,
                  return_response=False, read_timeout=10, max_url_length=4096, oauth_errors=False):
    parsed = urlsplit(url)
    origin = canonical_origin(url)
    trusted_private = ((settings.LOCAL_DEMO_MODE or settings.OIDC_ALLOW_PRIVATE_KEYCLOAK) and
                     origin == canonical_origin(settings.KEYCLOAK_URL))
    if parsed.scheme != "https" and not (
            settings.LOCAL_DEMO_MODE and trusted_private and parsed.scheme == "http"):
        raise OutboundError("Der Dienst muss HTTPS verwenden.")
    if parsed.fragment or len(url) > max_url_length or any(ord(char) < 33 for char in url):
        raise OutboundError("Ungültige Dienstadresse.")
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = sorted({answer[4][0] for answer in socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM)})
    except OSError as exc:
        raise OutboundError("Der Dienstname konnte nicht aufgelöst werden.", code="DNS_LOOKUP_FAILED") from exc
    if not addresses or (not trusted_private and any(
            not ipaddress.ip_address(address).is_global for address in addresses)):
        raise OutboundError("Interne oder reservierte Dienstadressen sind nicht zulässig.", code="UNSAFE_ADDRESS")
    request_headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    request_headers.update(headers or {})
    # Preserve the original TLS name and Host while connecting to the checked IP.
    request_headers["Host"] = parsed.netloc
    if form is not None:
        body = urlencode(form).encode("utf-8")
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    options = {"timeout": urllib3.Timeout(connect=5, read=read_timeout), "maxsize": 1}
    if parsed.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(
            addresses[0], port=port, server_hostname=host, assert_hostname=host,
            cert_reqs=ssl.CERT_REQUIRED, ca_certs=certifi.where(), **options)
    else:
        pool = urllib3.HTTPConnectionPool(addresses[0], port=port, **options)
    response = None
    try:
        target = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
        response = pool.urlopen(method, target, body=body, headers=request_headers,
                                preload_content=False, redirect=False, retries=False)
        content = response.read(max_bytes + 1, decode_content=False)
        if len(content) > max_bytes:
            raise OutboundError("Antwort des Dienstes ist zu groß.", code="RESPONSE_TOO_LARGE")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise OutboundError("Unerwartete komprimierte Dienstantwort.", code="UNEXPECTED_COMPRESSION")
        if response.status not in range(200, 300):
            # Only OIDC token requests opt in to narrowly allowlisted diagnostics.
            # Never include a response body, error_description, request or URL query.
            raise OutboundError(f"Dienst antwortet mit HTTP {response.status}.", status_code=response.status,
                                code="HTTP_ERROR", oauth_details=oauth_error_details(content) if oauth_errors else None)
        return HttpResponse(response.status, dict(response.headers), content) if return_response else content
    except (urllib3.exceptions.SSLError, ssl.SSLError) as exc:
        raise OutboundError("TLS-Verbindung fehlgeschlagen.", code="TLS_ERROR") from exc
    except (urllib3.exceptions.TimeoutError, TimeoutError) as exc:
        raise OutboundError("Zeitüberschreitung bei der Dienstverbindung.", code="CONNECTION_TIMEOUT") from exc
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        raise OutboundError("Dienstverbindung fehlgeschlagen.", code="CONNECTION_FAILED") from exc
    finally:
        if response:
            response.close()
        pool.close()


def request_json(url, **kwargs):
    # OutboundError subclasses ValueError. Do not erase its HTTP status/category
    # by accidentally catching it as a JSON decoding error.
    body = request_bytes(url, **kwargs)
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise OutboundError("Ungültige Antwort des Dienstes.", code="INVALID_JSON") from exc
    if not isinstance(result, dict):
        raise OutboundError("Unerwartetes Antwortformat des Dienstes.", code="INVALID_RESPONSE_TYPE")
    return result
