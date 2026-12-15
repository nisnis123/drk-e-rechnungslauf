"""Test-before-activation mailbox administration. Secrets are write-only."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func

from api.provisioning_admin import admin
from core.browser_sessions import utcnow
from core.mailbox_config import MailboxInput, from_input, public_config
from core.mailbox_connections import MailboxError, test_connections
from core.mailbox_graph import GraphMailbox
from core.mailbox_state import configuration
from core.provisioning import security_event
from models.mailbox import MailboxCursor, InboxMailboxAction
from models.mail_outbox import MailOutbox

router = APIRouter(prefix="/admin/mailbox", tags=["Postfachverwaltung"])


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class Proposal(Mutation):
    mailbox: MailboxInput


class Activation(Mutation):
    confirm_queued_migration: bool = False


def locked(db, revision=None):
    row = configuration(db, locked=True)
    if row is None:
        raise HTTPException(503, "Die Postfachkonfiguration fehlt. Datenbankmigration prüfen.")
    if revision is not None and row.revision != revision:
        raise HTTPException(409, "Die Postfacheinstellungen wurden geändert. Bitte neu laden.")
    return row


def record(db, claims, row, action, details=None):
    security_event(db, action, actor_id=claims["_user_id"], details=details)
    row.revision += 1
    db.commit()
    return {"revision": row.revision}


@router.get("")
def status(context=Depends(admin)):
    db, _, _ = context
    row = locked(db)
    cursor = db.get(MailboxCursor, row.active["source_key"]) if row.active else None
    result = {"revision": row.revision, "active": public_config(row.active), "candidate": public_config(row.candidate),
              "tested_revision": row.tested_revision, "tested_at": row.tested_at,
              "queued": db.query(MailOutbox).filter_by(state="queued").count(),
              "unresolved": db.query(MailOutbox).filter(MailOutbox.state.in_(["sending", "uncertain"])).count(),
              "sync": {"last_success_at": cursor.last_success_at, "last_error_code": cursor.last_error_code,
                       "next_poll_at": cursor.next_poll_at} if cursor else None}
    db.commit()
    return result


@router.put("/candidate")
def propose(value: Proposal, context=Depends(admin)):
    db, _, claims = context
    row = locked(db, value.revision)
    try:
        row.candidate = from_input(value.mailbox, row.candidate or row.active)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    row.tested_revision, row.tested_at = None, None
    return record(db, claims, row, "mailbox.candidate_created", {"kind": value.mailbox.kind})


@router.post("/candidate/test")
def test_candidate(value: Mutation, request: Request, context=Depends(admin)):
    db, _, _ = context
    row = locked(db, value.revision)
    candidate = row.candidate
    if not candidate:
        raise HTTPException(409, "Bitte zuerst eine Postfachkonfiguration speichern.")
    # A failed newer test must not leave an earlier success activatable.
    row.tested_revision, row.tested_at = None, None
    # Network I/O must not hold either the identity or mailbox configuration lock.
    db.commit()
    try:
        result = GraphMailbox(candidate).test() if candidate["kind"] == "microsoft" else test_connections(candidate)
    except MailboxError as error:
        raise HTTPException(422, {"code": error.code, "message": str(error)}) from None
    _, _, claims = admin(request, db)
    row = locked(db, value.revision)
    if not row.candidate or row.candidate["revision"] != candidate["revision"]:
        raise HTTPException(409, "Die zu prüfende Konfiguration wurde zwischenzeitlich geändert.")
    row.tested_revision, row.tested_at = candidate["revision"], utcnow()
    return {**record(db, claims, row, "mailbox.connection_tested", {"kind": candidate["kind"]}), "test": result}


@router.delete("/candidate")
def discard(value: Mutation, context=Depends(admin)):
    db, _, claims = context
    row = locked(db, value.revision)
    row.candidate, row.tested_revision, row.tested_at = None, None, None
    return record(db, claims, row, "mailbox.candidate_discarded")


@router.post("/activate")
def activate(value: Activation, context=Depends(admin)):
    db, _, claims = context
    row = locked(db, value.revision)
    if db.query(InboxMailboxAction.message_id).filter(InboxMailboxAction.state == "running",
            InboxMailboxAction.lease_until > utcnow()).first():
        raise HTTPException(409, "Eine Postfachaktion läuft. Bitte nach ihrem Abschluss erneut aktivieren.")
    candidate, previous = row.candidate, row.active
    if (not candidate or candidate["revision"] != row.tested_revision or not row.tested_at
            or row.tested_at < utcnow() - timedelta(minutes=30)):
        raise HTTPException(409, "Bitte die unveränderte Konfiguration zuerst erfolgreich testen (höchstens 30 Minuten alt).")
    changed_transport = not previous or candidate["transport_key"] != previous["transport_key"]
    if changed_transport:
        if db.query(MailOutbox.id).filter(MailOutbox.state.in_(["sending", "uncertain"])).first():
            raise HTTPException(409, "Vor einem Wechsel des Versandwegs müssen unklare Versandvorgänge geklärt werden.")
        queued = db.query(MailOutbox).filter_by(state="queued")
        if queued.with_entities(MailOutbox.id).first() and (not value.confirm_queued_migration or queued.filter(
                func.lower(MailOutbox.sender) != candidate["address"].lower()).with_entities(MailOutbox.id).first()):
            raise HTTPException(409, "Offene Nachrichten dürfen nur nach Bestätigung und mit derselben Absenderadresse übernommen werden.")
        queued.update({"transport_key": candidate["transport_key"]}, synchronize_session=False)
    cursor = db.query(MailboxCursor).filter_by(source_key=candidate["source_key"]).with_for_update().first()
    if cursor is None:
        cursor = MailboxCursor(source_key=candidate["source_key"])
        db.add(cursor)
    if not previous or previous["source_key"] != candidate["source_key"] or previous["import_since"] != candidate["import_since"]:
        cursor.cursor_encrypted = None
    # Invalidate a running poll; it must recheck its lease before persisting.
    cursor.lease_id, cursor.lease_until, cursor.next_poll_at = None, None, utcnow()
    row.active, row.candidate, row.tested_revision, row.tested_at = candidate, None, None, None
    return record(db, claims, row, "mailbox.activated", {"kind": candidate["kind"], "transport_changed": changed_transport})
