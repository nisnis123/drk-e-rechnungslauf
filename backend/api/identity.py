"""First installation and explicit, tested identity-provider cutover."""
import hmac
import re
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from core.access import access_summary, roles_for
from core.browser_sessions import (
    claims_for, cookie_name, cookie_options, create_session, find_identity, get_configuration,
    login_cookie_name, new_identity, new_user, require_same_origin, session_claims, utcnow,
)
from core.config import settings
from core.oidc import ProviderInput, authorize_url, discovery, exchange, provider_from_input, public_provider, token_identity
from core.secrets import decrypt, encrypt, random_secret, secret_hash
from core.provisioning import security_event
from database import get_db
from models.identity import BrowserSession, LoginAttempt, UserIdentity
from models.user import User

router = APIRouter(tags=["Anmeldung und Einrichtung"])


class Proposal(BaseModel):
    revision: int = Field(ge=1)
    provider: ProviderInput


class Begin(BaseModel):
    return_to: str = Field(default='/startseite', max_length=250)

    @field_validator('return_to')
    @classmethod
    def safe_return_to(cls, value):
        from core.navigation import return_path
        return return_path(value)

    purpose: Literal["login", "setup", "switch"] = "login"
    provider_revision: str = Field(min_length=36, max_length=36)


class Activation(BaseModel):
    revision: int = Field(ge=1)


def operator(request, db):
    """An existing administrator or possession of the installation-only secret."""
    config = get_configuration(db)
    if config.active_provider is None:
        supplied = request.headers.get("x-setup-token", "")
        if (not settings.SETUP_TOKEN or len(supplied) > 256
                or not hmac.compare_digest(secret_hash(supplied), secret_hash(settings.SETUP_TOKEN))):
            raise HTTPException(403, "Der Einrichtungsschlüssel ist ungültig.")
        return None
    claims = session_claims(request, db)
    if "admin" not in roles_for(claims):
        raise HTTPException(403, "Diese Funktion ist Administratoren vorbehalten.")
    return claims


def assert_authority(config, claims, db):
    # Recheck after taking the configuration lock: setup authorization cannot
    # become an administrator authorization through a concurrent activation.
    if (config.active_provider is None) != (claims is None):
        raise HTTPException(409, "Die Einrichtung wurde inzwischen geändert. Bitte neu laden.")
    if claims and claims["_provider_revision"] != config.active_provider["revision"]:
        raise HTTPException(401, "Der Anmeldedienst wurde geändert. Bitte erneut anmelden.")
    if claims:
        session = db.get(BrowserSession, claims["_session_hash"], populate_existing=True)
        identity = db.get(UserIdentity, claims["_identity_id"], populate_existing=True)
        user = db.get(User, claims["_user_id"], populate_existing=True)
        if (not session or not identity.active or not user.is_active
                or "admin" not in roles_for(claims_for(db, user, identity, session))):
            raise HTTPException(403, "Die Administratorberechtigung wurde inzwischen entzogen.")


def read_proof(request, db, *, locked=False):
    raw = request.cookies.get(login_cookie_name(), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}\.[A-Za-z0-9_-]{43}", raw):
        return None
    state, browser = raw.split(".")
    query = db.query(LoginAttempt).filter_by(state_hash=secret_hash(state))
    attempt = query.populate_existing().with_for_update().first() if locked else query.first()
    if (not attempt or not hmac.compare_digest(attempt.browser_hash, secret_hash(browser))
            or attempt.expires_at <= utcnow()):
        return None
    return attempt


def proof_matches(attempt, config, claims):
    return bool(
        attempt and attempt.consumed_at and attempt.proof and config.candidate_provider
        and attempt.provider_revision == config.candidate_provider["revision"]
        and attempt.purpose == ("setup" if claims is None else "switch")
        and attempt.actor_id == (claims["_user_id"] if claims else None)
        and attempt.actor_session_hash == (claims["_session_hash"] if claims else None)
    )


@router.get("/auth/status")
def status(db: Session = Depends(get_db)):
    config = get_configuration(db)
    provider = config.active_provider
    return {"configured": bool(provider), "setup_available": not provider and bool(settings.SETUP_TOKEN),
            "provider": {key: provider[key] for key in ("kind", "label", "revision")} if provider else None}


@router.get("/auth/session")
def session(request: Request, db: Session = Depends(get_db)):
    claims = session_claims(request, db)
    return {"user": {"id": str(claims["_user_id"]), "username": claims["preferred_username"],
                     "email": claims["email"], "firstName": claims["given_name"],
                     "lastName": claims["family_name"]},
            "access": access_summary(db, claims), "provider_kind": get_configuration(db).active_provider["kind"]}


@router.get("/admin/identity")
def configuration(request: Request, db: Session = Depends(get_db)):
    claims = operator(request, db)
    config = get_configuration(db)
    attempt = read_proof(request, db)
    valid = proof_matches(attempt, config, claims)
    return {"revision": config.revision, "active": public_provider(config.active_provider),
            "candidate": public_provider(config.candidate_provider),
            "verified": {"username": attempt.proof["username"]} if valid else None,
            "redirect_uri": settings.APP_PUBLIC_URL.rstrip("/") + "/api/v1/auth/callback"}


@router.post("/admin/identity/proposal")
def propose(value: Proposal, request: Request, db: Session = Depends(get_db)):
    require_same_origin(request)
    claims = operator(request, db)
    config = get_configuration(db, locked=True)
    assert_authority(config, claims, db)
    if config.revision != value.revision:
        raise HTTPException(409, "Die Konfiguration wurde geändert. Bitte neu laden.")
    try:
        provider = provider_from_input(value.provider, config.candidate_provider or config.active_provider)
        discovery(provider)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(422, str(error))
    config.candidate_provider = provider
    config.revision += 1
    security_event(db, "identity.provider_prepared", actor_type="user" if claims else "setup",
                   actor_id=claims["_user_id"] if claims else None, provider_key=provider["key"],
                   details={"kind": provider["kind"]})
    db.commit()
    return {"revision": config.revision, "candidate": public_provider(provider)}


@router.post("/auth/begin")
def begin(value: Begin, request: Request, response: Response, db: Session = Depends(get_db)):
    require_same_origin(request)
    claims = operator(request, db) if value.purpose != "login" else None
    config = get_configuration(db, locked=True)
    if value.purpose != "login":
        assert_authority(config, claims, db)
        if value.purpose != ("setup" if claims is None else "switch"):
            raise HTTPException(409, "Dieser Anmeldevorgang passt nicht zur Einrichtung.")
    provider = config.active_provider if value.purpose == "login" else config.candidate_provider
    if not provider or provider["revision"] != value.provider_revision:
        raise HTTPException(409, "Der Anmeldedienst wurde geändert. Bitte neu laden.")
    now = utcnow()
    # Bounded storage and a shared database limit, also effective across workers.
    db.query(LoginAttempt).filter(LoginAttempt.expires_at < now - timedelta(minutes=10)).delete()
    db.query(BrowserSession).filter(BrowserSession.expires_at < now).delete()
    client_hash = secret_hash(request.client.host if request.client else "unknown")
    count = db.query(LoginAttempt).filter(
        LoginAttempt.client_hash == client_hash, LoginAttempt.created_at > now - timedelta(minutes=10)).count()
    if count >= 100:
        raise HTTPException(429, "Zu viele Anmeldeversuche. Bitte später erneut versuchen.")
    state, browser, verifier, nonce = (random_secret() for _ in range(4))
    try:
        url = authorize_url(provider, state, verifier, nonce)
    except (ValueError, RuntimeError):
        raise HTTPException(503, "Der Anmeldedienst ist derzeit nicht erreichbar.")
    db.add(LoginAttempt(
        state_hash=secret_hash(state), browser_hash=secret_hash(browser),
        provider_revision=provider["revision"], purpose=value.purpose,
        actor_session_hash=claims["_session_hash"] if claims else None,
        actor_id=claims["_user_id"] if claims else None,
        verifier_encrypted=encrypt(verifier), nonce=nonce,
        proof={"return_to":value.return_to} if value.purpose == "login" else None,
        expires_at=now + timedelta(minutes=10), created_at=now, client_hash=client_hash,
    ))
    db.commit()
    response.set_cookie(login_cookie_name(), state + "." + browser, max_age=600, **cookie_options())
    return {"url": url}


@router.delete("/admin/identity/proposal")
def discard(value: Activation, request: Request, response: Response, db: Session = Depends(get_db)):
    require_same_origin(request)
    claims = operator(request, db)
    config = get_configuration(db, locked=True)
    assert_authority(config, claims, db)
    if config.revision != value.revision:
        raise HTTPException(409, "Die Konfiguration wurde geändert. Bitte neu laden.")
    config.candidate_provider = None
    config.revision += 1
    security_event(db, "identity.provider_discarded", actor_type="user" if claims else "setup",
                   actor_id=claims["_user_id"] if claims else None)
    db.query(LoginAttempt).filter(LoginAttempt.purpose != "login").delete()
    db.commit()
    response.delete_cookie(login_cookie_name(), **cookie_options())
    return {"revision": config.revision}


@router.get("/auth/callback")
def callback(request: Request, db: Session = Depends(get_db)):
    failure = RedirectResponse("/login?error=anmeldung", status_code=303)
    attempt = read_proof(request, db, locked=True)
    state = request.query_params.get("state", "")
    if (not attempt or len(state) != 43 or attempt.consumed_at
            or not hmac.compare_digest(attempt.state_hash, secret_hash(state))):
        return failure
    if attempt.purpose == 'process_sign':
        from processes.reauth import complete_callback
        return complete_callback(request, db, attempt)
    if attempt.purpose != "login":
        failure = RedirectResponse("/einrichtung?error=anmeldung" if attempt.purpose == "setup"
                                   else "/administration/identitaet?error=anmeldung", status_code=303)
    attempt.consumed_at = utcnow()
    config = get_configuration(db)
    provider = config.active_provider if attempt.purpose == "login" else config.candidate_provider
    # Persist consumption before talking to the provider: callback replay fails.
    db.commit()
    if not provider or provider["revision"] != attempt.provider_revision:
        return failure
    code = request.query_params.get("code", "")
    if not 1 <= len(code) <= 8192 or request.query_params.get("error"):
        return failure
    try:
        tokens = exchange(provider, code=code, verifier=decrypt(attempt.verifier_encrypted))
        proof = token_identity(tokens, provider, attempt.nonce)
        config = get_configuration(db, locked=True)
        current = config.active_provider if attempt.purpose == "login" else config.candidate_provider
        if not current or current["revision"] != provider["revision"]:
            raise ValueError("Der Anbieter wurde geändert.")
        if attempt.purpose != "login":
            from core.browser_sessions import token_material
            attempt.proof = proof
            attempt.tokens_encrypted = encrypt({**token_material(tokens), "expires_in": tokens["expires_in"]})
            attempt.expires_at = min(attempt.expires_at, utcnow() + timedelta(
                seconds=max(1, tokens["expires_in"] - 30)))
            db.commit()
            return RedirectResponse("/einrichtung?verified=1" if attempt.purpose == "setup"
                                    else "/administration/identitaet?verified=1", status_code=303)
        identity = find_identity(db, provider, proof["subject"])
        if identity is None:
            if provider["kind"] != "keycloak":
                raise ValueError("Dieses Konto wurde noch nicht bereitgestellt.")
            identity = new_identity(db, provider, proof["subject"], new_user(db, proof))
        user = db.get(User, identity.user_id)
        if not identity.active or not user.is_active:
            raise ValueError("Dieses Konto ist deaktiviert.")
        old_cookie = request.cookies.get(cookie_name(), "")
        if old_cookie:
            db.query(BrowserSession).filter_by(token_hash=secret_hash(old_cookie)).delete()
        from core.navigation import return_path
        response = RedirectResponse(return_path((attempt.proof or {}).get("return_to", "/startseite")), status_code=303)
        create_session(db, identity, provider, proof, tokens, response)
        response.delete_cookie(login_cookie_name(), **cookie_options())
        response.delete_cookie("auth-token", path="/")
        response.delete_cookie("refresh-token", path="/")
        db.commit()
        return response
    except Exception:
        db.rollback()
        return failure


@router.post("/admin/identity/activate")
def activate(value: Activation, request: Request, response: Response, db: Session = Depends(get_db)):
    require_same_origin(request)
    claims = operator(request, db)
    config = get_configuration(db, locked=True)
    assert_authority(config, claims, db)
    attempt = read_proof(request, db, locked=True)
    if config.revision != value.revision or not proof_matches(attempt, config, claims):
        raise HTTPException(409, "Bitte den vorgesehenen Anbieter in diesem Browser erneut testen.")
    provider = config.candidate_provider
    identity = find_identity(db, provider, attempt.proof["subject"])
    if identity and claims and identity.user_id != claims["_user_id"]:
        raise HTTPException(409, "Das geprüfte externe Konto ist bereits einem anderen Benutzer zugeordnet.")
    user = (db.get(User, claims["_user_id"]) if claims else
            db.get(User, identity.user_id) if identity else new_user(db, attempt.proof))
    if identity is None:
        identity = new_identity(db, provider, attempt.proof["subject"], user, roles=["admin"])
    else:
        if not identity.active or not user.is_active:
            raise HTTPException(403, "Das geprüfte Konto ist deaktiviert.")
        identity.local_roles = sorted(set(identity.local_roles) | {"admin"})
    tokens = decrypt(attempt.tokens_encrypted)
    tokens["expires_in"] = min(tokens["expires_in"], max(1, int((attempt.expires_at - utcnow()).total_seconds())))
    config.active_provider, config.candidate_provider = provider, None
    config.revision += 1
    security_event(db, "identity.provider_activated", actor_type="user" if claims else "setup",
                   actor_id=user.id, target_id=identity.id, provider_key=provider["key"],
                   details={"kind": provider["kind"], "sessions_revoked": True})
    db.query(BrowserSession).delete()
    create_session(db, identity, provider, attempt.proof, tokens, response)
    # No unused proof can activate a subsequent configuration.
    db.query(LoginAttempt).delete()
    db.commit()
    response.delete_cookie(login_cookie_name(), **cookie_options())
    return {"configured": True, "revision": config.revision}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    require_same_origin(request)
    raw = request.cookies.get(cookie_name(), "")
    if raw:
        db.query(BrowserSession).filter_by(token_hash=secret_hash(raw)).delete()
    db.commit()
    response.delete_cookie(cookie_name(), **cookie_options())
    response.delete_cookie(login_cookie_name(), **cookie_options())
    response.delete_cookie("auth-token", path="/")
    response.delete_cookie("refresh-token", path="/")
    return {"signed_out": True}
