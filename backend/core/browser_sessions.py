"""Opaque, revocable sessions. Browser requests never receive provider tokens."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException

from core.access import ROLE_PERMISSIONS
from core.config import settings
from core.oidc import exchange, token_identity, validate_jwt
from core.secrets import decrypt, encrypt, random_secret, secret_hash
from models.identity import AppConfiguration, BrowserSession, UserIdentity
from models.user import User


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def cookie_name():
    return "__Host-drk_session" if settings.APP_PUBLIC_URL.startswith("https://") else "drk_session"


def login_cookie_name():
    return "__Host-drk_login" if settings.APP_PUBLIC_URL.startswith("https://") else "drk_login"


def cookie_options():
    secure = settings.APP_PUBLIC_URL.startswith("https://")
    if not secure and not settings.LOCAL_DEMO_MODE:
        raise RuntimeError("APP_PUBLIC_URL muss im Produktivbetrieb HTTPS verwenden.")
    return {"httponly": True, "secure": secure, "samesite": "lax", "path": "/"}


def require_same_origin(request):
    if request.headers.get("origin") != settings.APP_PUBLIC_URL.rstrip("/"):
        raise HTTPException(403, "Diese Aktion muss in der Anwendung gestartet werden.")


def get_configuration(db, *, locked=False):
    query = db.query(AppConfiguration).filter_by(id=1)
    return query.populate_existing().with_for_update().one() if locked else query.one()


def token_material(tokens):
    values = {key: tokens[key] for key in ("refresh_token", "id_token")
              if isinstance(tokens.get(key), str)}
    if sum(len(value) for value in values.values()) > 40000:
        raise ValueError("Tokenantwort ist zu groß.")
    return values


def create_session(db, identity, provider, proof, tokens, response):
    now = utcnow()
    value = random_secret()
    duration = timedelta(hours=min(max(settings.SESSION_MAX_HOURS, 1), 24))
    session = BrowserSession(
        token_hash=secret_hash(value), identity_id=identity.id,
        provider_revision=provider["revision"], provider_roles=proof["roles"],
        tokens_encrypted=encrypt(token_material(tokens)),
        refresh_after=now + timedelta(seconds=min(max(int(tokens["expires_in"]) - 30, 1), 300)),
        expires_at=now + duration, last_seen_at=now,
    )
    db.add(session)
    response.set_cookie(cookie_name(), value, max_age=int(duration.total_seconds()), **cookie_options())
    return session


def claims_for(db, user, identity, session):
    from core.provisioning import group_roles
    roles = (set(identity.local_roles) | set(session.provider_roles) | group_roles(db, identity)) & ROLE_PERMISSIONS.keys()
    return {"sub": user.keycloak_id, "preferred_username": user.username,
            "email": user.email, "given_name": user.first_name, "family_name": user.last_name,
            "resource_access": {settings.KEYCLOAK_CLIENT_ID: {"roles": sorted(roles)}},
            "_session_hash": session.token_hash, "_identity_id": identity.id, "_user_id": user.id,
            "_provider_revision": session.provider_revision}


def session_claims(request, db):
    raw = request.cookies.get(cookie_name())
    if not raw or len(raw) > 128:
        raise HTTPException(401, "Bitte anmelden.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        require_same_origin(request)
    now = utcnow()
    # Serializes refresh-token rotation for simultaneous requests from one browser.
    session = db.query(BrowserSession).filter_by(token_hash=secret_hash(raw)).with_for_update().first()
    config = get_configuration(db)
    provider = config.active_provider
    if (session is None or provider is None or session.provider_revision != provider["revision"]
            or session.expires_at <= now
            or session.last_seen_at + timedelta(minutes=settings.SESSION_IDLE_MINUTES) <= now):
        if session:
            db.delete(session)
            db.commit()
        raise HTTPException(401, "Die Sitzung ist abgelaufen. Bitte erneut anmelden.")
    identity = db.get(UserIdentity, session.identity_id)
    user = db.get(User, identity.user_id) if identity else None
    if (not identity or not user or not identity.active or not user.is_active
            or identity.provider_key != provider["key"]):
        db.delete(session)
        db.commit()
        raise HTTPException(403, "Benutzerkonto deaktiviert.")
    if session.refresh_after <= now:
        previous = decrypt(session.tokens_encrypted)
        if not previous.get("refresh_token"):
            db.delete(session)
            db.commit()
            raise HTTPException(401, "Bitte erneut anmelden.")
        try:
            tokens = exchange(provider, refresh_token=previous["refresh_token"])
            if provider["kind"] == "keycloak":
                access = validate_jwt(tokens["access_token"], provider)
                if access["sub"] != identity.subject:
                    raise ValueError("Die Sitzung gehört zu einem anderen Konto.")
                session.provider_roles = sorted(set(access.get("resource_access", {}).get(
                    provider["client_id"], {}).get("roles", [])) & ROLE_PERMISSIONS.keys())
            else:
                # Entra roles are provisioned locally through SCIM or explicit admin
                # assignment. An optional fresh ID token must identify the same object.
                if tokens.get("id_token"):
                    proof = token_identity(tokens, provider, nonce=None)
                    if proof["subject"] != identity.subject:
                        raise ValueError("Die Sitzung gehört zu einem anderen Konto.")
            material = token_material(tokens)
            material.setdefault("refresh_token", previous["refresh_token"])
            session.tokens_encrypted = encrypt(material)
            session.refresh_after = now + timedelta(seconds=min(max(int(tokens["expires_in"]) - 30, 1), 300))
        except Exception:
            # A failed rotating refresh cannot be safely replayed with the old token.
            db.delete(session)
            db.commit()
            raise HTTPException(401, "Die Anmeldung muss erneuert werden.")
    if not getattr(request.state, "background_poll", False):
        session.last_seen_at = now
    claims = claims_for(db, user, identity, session)
    # Release the session lock before business code locks invoices or budgets.
    db.commit()
    request.state.session_claims = claims
    return claims


def find_identity(db, provider, subject):
    return db.query(UserIdentity).filter_by(provider_key=provider["key"], subject=subject).first()


def new_user(db, proof):
    def field(name):
        value = proof.get(name)
        return value.strip()[:100] if isinstance(value, str) else None
    username = field("username") or "benutzer"
    if db.query(User).filter_by(username=username).first():
        username = username[:60] + "-" + str(uuid4())
    email = proof.get("email")
    email = email.strip()[:254] if isinstance(email, str) else None
    # Email is descriptive, never an account-linking key or uniqueness condition.
    user = User(keycloak_id=str(uuid4()), username=username, email=email,
                first_name=field("first_name"), last_name=field("last_name"), is_active=True)
    db.add(user)
    db.flush()
    return user


def new_identity(db, provider, subject, user, *, roles=None):
    identity = UserIdentity(id=str(uuid4()), provider_key=provider["key"],
                            subject=subject, user_id=user.id, local_roles=roles or [], active=True)
    db.add(identity)
    db.flush()
    return identity
