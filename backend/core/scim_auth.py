"""Dedicated, expiring provisioning credentials; never accepts browser sessions."""
import re
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from core.browser_sessions import get_configuration, utcnow
from core.scim_protocol import ScimError
from core.secrets import secret_hash
from database import get_db
from models.provisioning import ScimCredential


@dataclass
class Provisioner:
    db: Session
    provider: dict
    credential_id: str


def authenticate(request: Request, db: Session = Depends(get_db)):
    authorization = request.headers.get("authorization", "")
    if not re.fullmatch(r"Bearer drkscim_[A-Za-z0-9_-]{43}", authorization, re.IGNORECASE):
        raise ScimError(401, "A provisioning bearer credential is required.")
    digest = secret_hash(authorization.split(" ", 1)[1])
    credential = db.query(ScimCredential).filter_by(token_hash=digest).first()
    if not credential or credential.revoked_at or credential.expires_at <= utcnow():
        raise ScimError(401, "Invalid or expired provisioning credential.")
    credential_id = credential.id
    # MySQL REPEATABLE READ would otherwise retain the snapshot from the
    # pre-check while waiting for the lock, hiding the preceding SCIM change.
    db.rollback()
    # A single lock serializes provisioning and provider changes. Re-read after
    # the lock: an administrator may have revoked this credential meanwhile.
    provider = get_configuration(db, locked=True).active_provider
    credential = db.query(ScimCredential).filter_by(id=credential_id).populate_existing().with_for_update().one()
    if (not provider or provider["kind"] != "microsoft"
            or credential.provider_key != provider["key"]
            or credential.provider_revision != provider["revision"]
            or credential.revoked_at or credential.expires_at <= utcnow()):
        raise ScimError(401, "Invalid or expired provisioning credential.")
    credential.last_used_at = utcnow()
    return Provisioner(db, provider, credential.id)
