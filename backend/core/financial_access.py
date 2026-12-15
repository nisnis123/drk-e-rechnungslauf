"""Refresh identity/roles after slow document work and serialize configuration changes."""

from fastapi import HTTPException
from core.access import access_summary
from core.browser_sessions import claims_for, get_configuration, utcnow
from core.security import valid_access_token
from models.identity import BrowserSession, UserIdentity
from models.user import User


def locked_financial_context(db, request, permission):
    db.rollback()  # discard a pre-generation REPEATABLE READ snapshot
    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:] if authorization.lower().startswith("bearer ") else None
    claims = valid_access_token(access_token=bearer, db=db, request=request)
    db.rollback()  # also discard the demo bearer authentication snapshot
    config = get_configuration(db, locked=True)
    if claims.get("_session_hash"):
        session = (
            db.query(BrowserSession)
            .filter_by(token_hash=claims["_session_hash"])
            .populate_existing()
            .with_for_update()
            .first()
        )
        identity = db.get(UserIdentity, claims["_identity_id"], populate_existing=True)
        user = db.get(User, claims["_user_id"], populate_existing=True)
        if (
            not config.active_provider
            or not session
            or not identity
            or not user
            or not identity.active
            or not user.is_active
            or session.expires_at <= utcnow()
            or session.identity_id != identity.id
            or identity.user_id != user.id
            or identity.provider_key != config.active_provider["key"]
            or config.active_provider["revision"] != claims["_provider_revision"]
        ):
            raise HTTPException(
                401, "Die Anmeldung wurde geändert. Bitte erneut anmelden."
            )
        claims = claims_for(db, user, identity, session)
    else:
        user = (
            db.query(User)
            .filter_by(keycloak_id=claims["sub"])
            .populate_existing()
            .first()
        )
        if not user or not user.is_active:
            raise HTTPException(403, "Benutzerkonto nicht aktiv.")
    if permission not in access_summary(db, claims)["permissions"]:
        raise HTTPException(403, "Keine Berechtigung für diese Funktion.")
    return config, claims, user.id
