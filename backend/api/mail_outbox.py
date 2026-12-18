"""Inspect and explicitly reconcile ambiguous deliveries; never auto-resend."""
from datetime import timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, defer

from app.mail_worker import accepted
from core.browser_sessions import utcnow
from core.config import settings
from core.mailbox_state import transport
from core.mail_diagnostics import WINDOW, record
from core.provisioning import security_event
from core.security import valid_access_token, require_permission
from database import get_db
from models.invoice import Invoice
from models.mail_outbox import MailDiagnostic, MailOutbox
from models.notifications import NotificationEvent
from models.user import User

router = APIRouter(prefix="/mail-outbox", tags=["Versandkontrolle"],
                   dependencies=[Depends(require_permission("mail.manage"))])


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt_id: str | None = Field(default=None, max_length=36)
    action: Literal["confirm_sent", "retry"]
    reason: str = Field(min_length=10, max_length=500)
    confirmed_external_check: bool = False
    confirmed_worker_stopped: bool = False


@router.get("")
def list_mail(state: Literal["open", "all"] = "open", skip: int = Query(0, ge=0),
              mail_id: UUID | None = None, request_id: UUID | None = None,
              db: Session = Depends(get_db)):
    query = db.query(MailOutbox)
    if mail_id is not None:
        query = query.filter(MailOutbox.id == str(mail_id))
    if request_id is not None:
        linked = select(NotificationEvent.mail_id).where(NotificationEvent.request_id == str(request_id))
        query = query.filter(or_(MailOutbox.request_id == str(request_id), MailOutbox.id.in_(linked)))
    if state == "open":
        query = query.filter(MailOutbox.state.notin_(["sent", "cancelled"]))
    rows = query.options(defer(MailOutbox.message)).order_by(MailOutbox.created_at.desc(), MailOutbox.id).offset(skip).limit(25).all()
    active = dict(db.query(MailDiagnostic.mail_id, MailDiagnostic.expires_at).filter(
        MailDiagnostic.mail_id.in_([row.id for row in rows]), MailDiagnostic.expires_at > utcnow()).all())
    return {"total": query.count(), "items": [
        {"id": row.id, "invoice_id": row.invoice_id, "purpose": row.purpose, "sender": row.sender,
         "diagnostic_until": active[row.id].replace(tzinfo=timezone.utc) if row.id in active else None,
         "invoice_outgoing": bool(db.get(Invoice, row.invoice_id).is_outgoing) if row.invoice_id else None,
         "recipients": row.recipients, "state": row.state, "created_at": row.created_at,
         "attempted_at": row.attempted_at, "sent_at": row.sent_at, "error_code": row.error_code,
         "attempt_id": row.attempt_id, "attempt_count": row.attempt_count, "provider_reference": row.provider_reference}
        for row in rows]}


class DiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=10, max_length=300)


@router.post("/{mail_id}/diagnostics/{action}")
def diagnostics(mail_id: UUID, action: Literal["enable", "view"], value: DiagnosticRequest,
                db: Session = Depends(get_db), token=Depends(valid_access_token)):
    mail = db.query(MailOutbox).options(defer(MailOutbox.message)).filter_by(id=str(mail_id)).with_for_update().first()
    if mail is None:
        raise HTTPException(404, "Versandvorgang nicht gefunden.")
    window = db.get(MailDiagnostic, mail.id, with_for_update=True)
    now = utcnow()
    active = window is not None and window.expires_at > now
    if action == "enable":
        if active or mail.state not in {"queued", "uncertain", "sending"}:
            raise HTTPException(409, "Diagnose bereits aktiv oder Versand abgeschlossen.")
        if window is None:
            window = MailDiagnostic(mail_id=mail.id)
            db.add(window)
        window.expires_at, window.entries = now + WINDOW, []
        audit_action = "mail.diagnostics_enabled"
    else:
        if not active:
            raise HTTPException(410, "Für diesen Versand ist keine Diagnose aktiv.")
        audit_action = "mail.diagnostics_viewed"
    result = {"expires_at": window.expires_at.replace(tzinfo=timezone.utc), "entries": window.entries}
    security_event(db, audit_action, actor_id=User.get_internal_id_by_keycloak_id(db, token["sub"]),
                   target_id=mail.id, details={"reason": value.reason})
    db.commit()
    return result


@router.post("/{mail_id}/resolve")
def resolve(mail_id: str, value: Resolution, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    if not value.confirmed_external_check or len(value.reason.strip()) < 10:
        raise HTTPException(422, "Bitte den Versand außerhalb der App prüfen und das Ergebnis nachvollziehbar begründen.")
    snapshot = db.get(MailOutbox, mail_id)
    if not snapshot:
        raise HTTPException(404, "Versandvorgang nicht gefunden.")
    invoice_id = snapshot.invoice_id
    db.rollback()  # Do not retain a stale MySQL REPEATABLE READ snapshot while waiting.
    if invoice_id:
        db.query(Invoice).filter_by(id=invoice_id).with_for_update().first()
    active = transport(db, locked=True)
    mail = db.query(MailOutbox).filter_by(id=mail_id).populate_existing().with_for_update().first()
    if not mail or mail.state not in {"uncertain", "sending"} or mail.attempt_id != value.attempt_id:
        raise HTTPException(409, "Der Versandvorgang wurde inzwischen geändert. Bitte neu laden.")
    if mail.state == "sending" and (not value.confirmed_worker_stopped or not mail.attempted_at
                                    or mail.attempted_at > utcnow() - timedelta(hours=1)):
        raise HTTPException(409, "Ein laufender Versand darf erst nach einer Stunde und nach dem Anhalten des Versanddienstes geklärt werden.")
    previous = {"attempt_id": mail.attempt_id, "attempt_count": mail.attempt_count, "state": mail.state,
                "provider_reference": mail.provider_reference, "reason": value.reason.strip(), "resolution": value.action}
    if value.action == "confirm_sent":
        mail.state, mail.sent_at, mail.error_code = "sent", utcnow(), None
        accepted(db, mail)
    else:
        if invoice_id and mail.purpose in {'SENT2CUSTOMER', 'CUSTOMER_RESEND', 'RETURN_REMINDER', 'REMINDER_1_SENT', 'REMINDER_2_SENT'}:
            from models.outgoing_cancellation import OutgoingCancellation
            cancellation = db.get(OutgoingCancellation, invoice_id)
            if cancellation and cancellation.completed_at:
                raise HTTPException(409, 'Der Rechnungsworkflow wurde abgebrochen. Dieser Rechnungs- oder Mahnungsversand darf nicht erneut gestartet werden.')
        if active:
            if not active["outgoing_enabled"] or mail.sender.casefold() != active["address"].casefold():
                raise HTTPException(409, "Zuerst einen aktiven Versandweg mit derselben Absenderadresse einrichten.")
            mail.transport_key = active["transport_key"]
        elif not (settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED):
            raise HTTPException(409, "Kein Versandweg eingerichtet.")
        mail.state, mail.error_code = "queued", None
    security_event(db, "mail.delivery_resolved", actor_id=User.get_internal_id_by_keycloak_id(db, token["sub"]),
                   target_id=mail.id, details=previous)
    record(db, mail, value.action)
    db.commit()
    return {"state": mail.state}
