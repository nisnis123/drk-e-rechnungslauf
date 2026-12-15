"""Administrator controls for provisioning, explicit account linking and local suspension."""
from datetime import timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.access import ROLE_PERMISSIONS, roles_for
from core.browser_sessions import (
    claims_for, find_identity, get_configuration, new_identity, session_claims, utcnow,
)
from core.provisioning import group_members, group_roles, security_event
from core.scim_discovery import base
from core.scim_protocol import ScimError, object_id
from core.secrets import random_secret, secret_hash
from database import get_db
from models.identity import BrowserSession, UserIdentity
from models.provisioning import ScimCredential, ScimGroup, ScimUser, SecurityEvent
from models.user import User

router = APIRouter(prefix="/admin/provisioning", tags=["Benutzerbereitstellung"])


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class CredentialInput(Mutation):
    label: str = Field(min_length=1, max_length=80)
    expires_days: Literal[30, 90, 365] = 90


class RolesInput(Mutation):
    roles: list[str] = Field(max_length=10)
    confirm_admin: bool = False


class GroupRolesInput(RolesInput):
    version: int = Field(ge=1)


class SuspensionInput(Mutation):
    suspended: bool


class BindingInput(Mutation):
    subject: str = Field(min_length=1, max_length=255)


def admin(request: Request, db: Session = Depends(get_db)):
    return configuration_editor(request, db, {'admin'})


def configuration_editor(request, db, allowed_roles):
    claims = session_claims(request, db)
    config = get_configuration(db, locked=True)
    provider = config.active_provider
    session = db.query(BrowserSession).filter_by(token_hash=claims["_session_hash"]).populate_existing().first()
    identity = db.get(UserIdentity, claims["_identity_id"], populate_existing=True)
    user = db.get(User, claims["_user_id"], populate_existing=True)
    if (not provider or claims["_provider_revision"] != provider["revision"] or not session
            or not identity.active or not user.is_active):
        raise HTTPException(401, "Die Anmeldung wurde geändert. Bitte erneut anmelden.")
    claims = claims_for(db, user, identity, session)
    if not roles_for(claims) & allowed_roles:
        raise HTTPException(403, "Keine Berechtigung für diese Funktion.")
    return db, config, claims


def microsoft(config):
    if not config.active_provider or config.active_provider["kind"] != "microsoft":
        raise HTTPException(409, "SCIM steht beim aktiven Microsoft-Anmeldedienst zur Verfügung.")
    return config.active_provider


def check_revision(config, value):
    if config.revision != value.revision:
        raise HTTPException(409, "Die Einstellungen wurden geändert. Bitte neu laden.")


def record(db, config, claims, action, target=None, details=None):
    security_event(db, action, actor_id=claims["_user_id"], target_id=target,
                   provider_key=config.active_provider["key"], details=details)
    config.revision += 1
    db.commit()
    return {"revision": config.revision}


def credential_info(item):
    return {"id": item.id, "label": item.label, "created_at": item.created_at,
            "expires_at": item.expires_at, "last_used_at": item.last_used_at, "revoked_at": item.revoked_at,
            "expired": item.expires_at <= utcnow()}


@router.get("")
def configuration(context=Depends(admin)):
    db, config, claims = context
    provider = config.active_provider
    credentials = db.query(ScimCredential).filter_by(provider_key=provider["key"],
        provider_revision=provider["revision"]).order_by(ScimCredential.created_at.desc()).limit(50).all()
    result = {"revision": config.revision, "provider_kind": provider["kind"], "provider_label": provider["label"],
              "provider_revision": provider["revision"], "scim_url": base(),
              "roles": sorted(ROLE_PERMISSIONS), "current_user_id": claims["_user_id"],
              "credentials": [credential_info(item) for item in credentials]}
    db.commit()
    return result


@router.post("/credentials", status_code=201)
def create_credential(value: CredentialInput, context=Depends(admin)):
    db, config, claims = context
    provider = microsoft(config)
    check_revision(config, value)
    if not value.label.strip() or any(ord(char) < 32 for char in value.label):
        raise HTTPException(422, "Bitte eine Bezeichnung ohne Steuerzeichen angeben.")
    count = db.query(ScimCredential).filter(
        ScimCredential.provider_revision == provider["revision"], ScimCredential.revoked_at.is_(None),
        ScimCredential.expires_at > utcnow()).count()
    if count >= 5:
        raise HTTPException(409, "Es dürfen höchstens fünf Zugangsschlüssel gleichzeitig aktiv sein.")
    raw = "drkscim_" + random_secret()
    credential = ScimCredential(id=str(uuid4()), token_hash=secret_hash(raw), provider_key=provider["key"],
        provider_revision=provider["revision"], label=value.label.strip(), created_at=utcnow(),
        expires_at=utcnow() + timedelta(days=value.expires_days))
    db.add(credential)
    result = record(db, config, claims, "scim.credential_created", credential.id,
                    {"expires_days": value.expires_days})
    # Returned exactly once; subsequent reads never include the token or its hash.
    return {**result, "credential": credential_info(credential), "token": raw}


@router.delete("/credentials/{credential_id}")
def revoke_credential(credential_id: str, value: Mutation, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    credential = db.query(ScimCredential).filter_by(id=credential_id,
        provider_key=config.active_provider["key"]).first()
    if credential is None:
        raise HTTPException(404, "Zugangsschlüssel nicht gefunden.")
    credential.revoked_at = utcnow()
    return record(db, config, claims, "scim.credential_revoked", credential.id)


@router.get("/groups")
def groups(skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
           search: str = Query("", max_length=100), context=Depends(admin)):
    db, config, _ = context
    query = db.query(ScimGroup).filter_by(provider_key=config.active_provider["key"], deleted=False)
    if term := search.strip():
        query = query.filter(ScimGroup.display_name.icontains(term, autoescape=True))
    rows = query.order_by(ScimGroup.display_name, ScimGroup.id).offset(skip).limit(limit).all()
    members = group_members(db, [row.id for row in rows], config.active_provider["key"])
    result = {"total": query.count(), "items": [
        {"id": row.id, "display_name": row.display_name, "external_id": row.external_id,
         "roles": row.mapped_roles, "version": row.version,
         "member_count": len(members[row.id]), "members": members[row.id]} for row in rows]}
    db.commit()
    return result


def checked_roles(value, previous):
    roles = set(value.roles)
    if not roles <= ROLE_PERMISSIONS.keys():
        raise HTTPException(422, "Unbekannte Anwendungsrolle.")
    if "admin" in roles and "admin" not in previous and not value.confirm_admin:
        raise HTTPException(422, "Die Vergabe von Administratorrechten muss ausdrücklich bestätigt werden.")
    return sorted(roles)


@router.put("/groups/{group_id}/roles")
def map_group_roles(group_id: str, value: GroupRolesInput, context=Depends(admin)):
    db, config, claims = context
    microsoft(config)
    check_revision(config, value)
    group = db.query(ScimGroup).filter_by(id=group_id, provider_key=config.active_provider["key"], deleted=False).first()
    if group is None:
        raise HTTPException(404, "Gruppe nicht gefunden.")
    if group.version != value.version:
        raise HTTPException(409, "Die Gruppe wurde synchronisiert. Bitte neu laden.")
    roles = checked_roles(value, group.mapped_roles)
    details = {"before": group.mapped_roles, "after": roles}
    group.mapped_roles = roles
    group.version += 1
    group.modified_at = utcnow()
    return record(db, config, claims, "scim.group_roles_changed", group.id, details)


@router.get("/users")
def users(skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
          search: str = Query("", max_length=100), context=Depends(admin)):
    db, config, _ = context
    query = db.query(User)
    if term := search.strip():
        full_name = func.coalesce(User.first_name, '') + ' ' + func.coalesce(User.last_name, '')
        query = query.filter(User.username.icontains(term, autoescape=True)
                             | User.email.icontains(term, autoescape=True)
                             | full_name.icontains(term, autoescape=True))
    result = {"total": query.count(), "items": []}
    for user in query.order_by(User.username, User.id).offset(skip).limit(limit).all():
        identities = db.query(UserIdentity).filter_by(user_id=user.id, provider_key=config.active_provider["key"]).all()
        result["items"].append({"id": user.id, "username": user.username, "email": user.email,
            "name": " ".join(filter(None, [user.first_name, user.last_name])), "suspended": not user.is_active,
            "identities": [{"id": identity.id, "subject": identity.subject, "active": identity.active,
                "local_roles": identity.local_roles, "group_roles": sorted(group_roles(db, identity)),
                "provisioned": db.query(ScimUser).filter_by(identity_id=identity.id, deleted=False).first() is not None}
                for identity in identities]})
    db.commit()
    return result


@router.post("/users/{user_id}/binding", status_code=201)
def bind_identity(user_id: int, value: BindingInput, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    provider = config.active_provider
    subject = value.subject
    if provider["kind"] == "microsoft":
        try:
            subject = object_id(subject)
        except ScimError:
            raise HTTPException(422, "Die Microsoft-Objekt-ID muss eine UUID sein.")
    elif not subject.strip() or any(ord(char) < 32 for char in subject):
        raise HTTPException(422, "Ungültige Subject-ID.")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Benutzer nicht gefunden.")
    existing = find_identity(db, provider, subject)
    if existing:
        raise HTTPException(409, "Diese externe Identität ist bereits zugeordnet. Eine Übertragung ist nicht erlaubt.")
    if db.query(UserIdentity).filter_by(user_id=user.id, provider_key=provider["key"]).first():
        raise HTTPException(409, "Diesem Benutzer ist bereits eine Identität dieses Anmeldedienstes zugeordnet.")
    identity = new_identity(db, provider, subject, user)
    return record(db, config, claims, "identity.bound", identity.id, {"user_id": user.id})


@router.put("/identities/{identity_id}/roles")
def assign_roles(identity_id: str, value: RolesInput, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    identity = db.query(UserIdentity).filter_by(id=identity_id, provider_key=config.active_provider["key"]).first()
    if not identity:
        raise HTTPException(404, "Identität nicht gefunden.")
    roles = checked_roles(value, identity.local_roles)
    if identity.id == claims["_identity_id"] and "admin" in identity.local_roles and "admin" not in roles:
        raise HTTPException(409, "Eigene lokale Administratorrechte können hier nicht entfernt werden.")
    details = {"before": identity.local_roles, "after": roles}
    identity.local_roles = roles
    return record(db, config, claims, "identity.local_roles_changed", identity.id, details)


@router.put("/users/{user_id}/suspension")
def suspend_user(user_id: int, value: SuspensionInput, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    if user_id == claims["_user_id"] and value.suspended:
        raise HTTPException(409, "Das eigene Konto kann hier nicht gesperrt werden.")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Benutzer nicht gefunden.")
    user.is_active = not value.suspended
    if value.suspended:
        identities = db.query(UserIdentity.id).filter_by(user_id=user_id)
        db.query(BrowserSession).filter(BrowserSession.identity_id.in_(identities)).delete(synchronize_session=False)
    return record(db, config, claims, "user.suspended" if value.suspended else "user.suspension_lifted", user.id)


@router.get("/events")
def events(skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100), context=Depends(admin)):
    db, _, _ = context
    query = db.query(SecurityEvent)
    result = {"total": query.count(), "items": [
        {"id": row.id, "occurred_at": row.occurred_at, "actor_type": row.actor_type, "actor_id": row.actor_id,
         "action": row.action, "target_id": row.target_id, "details": row.details}
        for row in query.order_by(SecurityEvent.id.desc()).offset(skip).limit(limit).all()]}
    db.commit()
    return result
