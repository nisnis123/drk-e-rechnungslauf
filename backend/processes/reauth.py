"""Single-use OIDC confirmation, bound to editor, browser and exact draft."""
import hmac
from datetime import timedelta, timezone
from fastapi import HTTPException
from fastapi.responses import RedirectResponse
from core.access import roles_for
from core.config import settings
from core.browser_sessions import (claims_for, cookie_name, cookie_options, get_configuration,
    login_cookie_name, utcnow)
from core.oidc import OidcExchangeError, authorize_url, exchange_reauthentication, token_identity, validate_jwt
from core.provisioning import security_event
from core.secrets import decrypt, encrypt, random_secret, secret_hash
from models.identity import BrowserSession, LoginAttempt, UserIdentity
from models.user import User
from processes.signing import digest
from processes.store import content_identity, draft


class MissingMicrosoftAuthTime(ValueError):
    """Entra app registration must include the optional ID-token auth_time claim."""


def begin(db, config, claims, version, request, response):
    now = utcnow()
    count = db.query(LoginAttempt).filter(LoginAttempt.actor_id == claims['_user_id'],
        LoginAttempt.purpose == 'process_sign', LoginAttempt.created_at > now - timedelta(minutes=10)).count()
    if count >= 20:
        raise HTTPException(429, 'Zu viele Signaturversuche. Bitte später erneut versuchen.')
    state, browser, verifier, nonce = (random_secret() for _ in range(4))
    try:
        url = authorize_url(config.active_provider, state, verifier, nonce, reauthenticate=True)
    except (ValueError, RuntimeError):
        raise HTTPException(503, 'Der Anmeldedienst ist derzeit nicht erreichbar.')
    attempt = LoginAttempt(state_hash=secret_hash(state), browser_hash=secret_hash(browser),
        provider_revision=config.active_provider['revision'], purpose='process_sign',
        actor_session_hash=claims['_session_hash'], actor_id=claims['_user_id'],
        verifier_encrypted=encrypt(verifier), nonce=nonce, created_at=now,
        expires_at=now + timedelta(minutes=5),
        client_hash=secret_hash(request.client.host if request.client else 'unknown'),
        proof={'version_id': version.id, 'revision': version.revision,
               'content_hash': digest(content_identity(db, version)), 'identity_id': claims['_identity_id']})
    db.add(attempt); db.commit()
    response.set_cookie(login_cookie_name(), state + '.' + browser, max_age=300, **cookie_options())
    return {'url': url}


def actor(db, config, attempt, request):
    session = db.get(BrowserSession, attempt.actor_session_hash, populate_existing=True)
    identity = db.get(UserIdentity, (attempt.proof or {}).get('identity_id'), populate_existing=True)
    user = db.get(User, attempt.actor_id, populate_existing=True)
    raw = request.cookies.get(cookie_name(), '')
    if (not raw or not hmac.compare_digest(secret_hash(raw), attempt.actor_session_hash)
            or not session or session.expires_at <= utcnow()
            or session.last_seen_at + timedelta(minutes=settings.SESSION_IDLE_MINUTES) <= utcnow()
            or not identity or not user or not identity.active or not user.is_active
            or session.identity_id != identity.id or identity.user_id != user.id
            or not config.active_provider or identity.provider_key != config.active_provider['key']
            or session.provider_revision != config.active_provider['revision']
            or attempt.provider_revision != config.active_provider['revision']):
        raise ValueError('Die ursprüngliche Sitzung ist nicht mehr gültig.')
    return session, identity, user


def fresh_auth_time(data, attempt):
    timestamp = data.get('auth_time')
    start = int(attempt.created_at.replace(tzinfo=timezone.utc).timestamp())
    now = int(utcnow().replace(tzinfo=timezone.utc).timestamp())
    if type(timestamp) is not int or not start <= timestamp <= now + 30 or now - timestamp > 300:
        raise ValueError('Eine erneute aktive Anmeldung ist erforderlich.')
    return timestamp


def complete_callback(request, db, attempt):
    failure = RedirectResponse('/administration/prozesse?error=reauth', status_code=303)
    pending = dict(attempt.proof or {})
    attempt.consumed_at = utcnow()
    attempt.proof = {**pending, 'failed': True}
    config = get_configuration(db)
    provider = config.active_provider
    # Consume callback before network I/O; neither failure nor replay can sign.
    db.commit()
    code = request.query_params.get('code', '')
    if (not provider or provider['revision'] != attempt.provider_revision
            or not 1 <= len(code) <= 8192 or request.query_params.get('error')):
        return failure
    stage = 'login_verifier'
    try:
        verifier = decrypt(attempt.verifier_encrypted)
        stage = 'token_exchange'
        tokens = exchange_reauthentication(provider, code=code, verifier=verifier)
        stage = 'token_validation'
        proof = token_identity(tokens, provider, attempt.nonce)
        data = validate_jwt(tokens.get('id_token'), provider, nonce=attempt.nonce, identity_token=True)
        stage = 'authentication_time'
        if provider['kind'] == 'microsoft' and data.get('auth_time') is None:
            raise MissingMicrosoftAuthTime()
        timestamp = fresh_auth_time(data, attempt)
        config = get_configuration(db, locked=True)
        stage = 'original_session'
        session, identity, user = actor(db, config, attempt, request)
        stage = 'same_account'
        if proof['subject'] != identity.subject:
            raise ValueError('Die erneute Anmeldung muss zum bearbeitenden Konto gehören.')
        session.provider_roles = proof['roles']
        stage = 'administrator_permission'
        claims = claims_for(db, user, identity, session)
        if not roles_for(claims) & {'admin', 'treasurer'}:
            raise ValueError('Berechtigung zur Prozessfreigabe fehlt.')
        stage = 'unchanged_draft'
        version = draft(db, pending['version_id'], pending['revision'], actor_id=user.id)
        from processes.access import require_edit_scope
        require_edit_scope(db, claims, version.document)
        if digest(content_identity(db, version)) != pending['content_hash']:
            raise ValueError('Der Entwurf wurde verändert.')
        attempt.proof = {**pending, 'auth_time': timestamp, 'verified_at': utcnow().isoformat()}
        # Integrity of the authentication evidence is anchored outside the DB,
        # too. Editing a proof row must never manufacture a fresh OIDC login.
        attempt.tokens_encrypted = encrypt({'purpose': 'process_sign', 'proof': attempt.proof,
            'state_hash': attempt.state_hash, 'session_hash': attempt.actor_session_hash,
            'actor_id': attempt.actor_id, 'provider_revision': attempt.provider_revision})
        # Tokens used only to prove this operation. Never stored in a draft or
        # returned to JavaScript; the existing browser session is preserved.
        db.commit()
        return RedirectResponse('/administration/prozesse?verified=1', status_code=303)
    except Exception as error:
        db.rollback()
        reason = 'microsoft_auth_time' if isinstance(error, MissingMicrosoftAuthTime) else 'reauth'
        details = {'reason': reason, 'stage': stage}
        if isinstance(error, OidcExchangeError):
            details.update(error.diagnostics)
        elif stage in {'login_verifier', 'token_exchange'}:
            # No exception text: third-party exceptions can contain credentials.
            details['failure'] = 'SECRET_DECRYPTION_FAILED' if stage == 'login_verifier' else 'UNEXPECTED_ERROR'
        # Diagnostic categories only; OAuth error prose and all tokens stay private.
        security_event(db, 'process.reauthentication_failed', actor_id=attempt.actor_id,
                       target_id=pending.get('version_id'), details=details)
        db.commit()
        if stage in {'login_verifier', 'token_exchange'}:
            return RedirectResponse('/administration/prozesse?error=reauth_exchange', status_code=303)
        if reason != 'reauth':
            return RedirectResponse('/administration/prozesse?error=' + reason, status_code=303)
        return failure


def verified_attempt(db, config, version, claims, request):
    from api.identity import read_proof
    attempt = read_proof(request, db, locked=True)
    if (not attempt or attempt.purpose != 'process_sign' or not attempt.consumed_at
            or not attempt.proof or 'auth_time' not in attempt.proof or attempt.proof.get('used')
            or attempt.proof.get('failed') or attempt.actor_id != claims['_user_id']
            or attempt.actor_session_hash != claims['_session_hash']
            or attempt.proof.get('version_id') != version.id
            or attempt.proof.get('revision') != version.revision
            or attempt.proof.get('content_hash') != digest(content_identity(db, version))):
        raise HTTPException(409, 'Bitte diese Prozessversion erneut mit Passwort oder Passkey bestätigen.')
    try:
        sealed = decrypt(attempt.tokens_encrypted)
        expected = {'purpose': 'process_sign', 'proof': attempt.proof,
            'state_hash': attempt.state_hash, 'session_hash': attempt.actor_session_hash,
            'actor_id': attempt.actor_id, 'provider_revision': attempt.provider_revision}
        if sealed != expected:
            raise ValueError('Die Anmeldebestätigung wurde verändert.')
        fresh_auth_time(attempt.proof, attempt)
        _, identity, _ = actor(db, config, attempt, request)
    except (ValueError, RuntimeError, AttributeError, TypeError) as exc:
        raise HTTPException(409, 'Die erneute Anmeldung ist abgelaufen oder ungültig.') from exc
    return attempt, identity
