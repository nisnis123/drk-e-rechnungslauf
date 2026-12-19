"""Run with `python -m app.mail_worker [--once]` alongside the API."""
import argparse
import time
from uuid import uuid4
from sqlalchemy.orm import defer

from core.config import settings
from core.audit import record_invoice_change
from core.browser_sessions import utcnow, get_configuration
from core.mailbox_connections import smtp_connection
from core.mailbox_graph import GraphMailbox
from core.mailbox_mime import outgoing_graph_message
from core.mailbox_state import transport
from core.mail_diagnostics import purge_expired, record
from core.operations import emit, operation
from database import SessionLocal
from models import registry  # noqa: F401
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from workflows.mail import deliver_smtp, send_smtp_message

def save_progress(mail_id, attempt_id, reference):
    with SessionLocal() as db:
        mail = db.query(MailOutbox).filter_by(id=mail_id).with_for_update().first()
        if not mail or mail.state != "sending" or mail.attempt_id != attempt_id:
            raise RuntimeError("Der Versandversuch ist nicht mehr aktiv.")
        mail.provider_reference = reference
        db.commit()


def accepted(db, mail):
    """Caller locks the invoice before the outbox, matching workflow lock order."""
    from core.failed_delivery import RESEND, accept_resend
    if mail.invoice_id and mail.purpose == RESEND:
        accept_resend(db, mail)
        return
    from core.self_billing import MAIL_PURPOSE, accept_delivery
    if mail.invoice_id and mail.purpose == MAIL_PURPOSE:
        invoice = db.get(Invoice, mail.invoice_id)
        if invoice:
            accept_delivery(db, invoice, mail)
    if mail.invoice_id and mail.purpose in {'CREDIT', 'CANCELLATION'}:
        from core.outgoing_credit import confirmed_correction_delivery
        invoice = db.get(Invoice, mail.invoice_id)
        if invoice:
            confirmed_correction_delivery(db, invoice, mail)
    if mail.invoice_id and mail.purpose == 'RETURN_REMINDER':
        invoice = db.get(Invoice, mail.invoice_id)
        if invoice and (invoice.return_review or {}).get('delivery') == 'queued':
            invoice.return_review = dict(invoice.return_review, delivery='sent')
            record_invoice_change(db, invoice, None, 'invoice.delivery_confirmed', sent_mail=mail)
        return
    if mail.invoice_id and mail.purpose == "SENT2CUSTOMER":
        invoice = db.get(Invoice, mail.invoice_id)
        if invoice and invoice.status == InvoiceStatus.OUT_APPROVED_READY_TO_SEND:
            invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
    if mail.invoice_id and mail.purpose in {'SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT'}:
        invoice = db.get(Invoice, mail.invoice_id)
        if invoice and invoice.is_outgoing:
            from core.outgoing_dispatch import delivery_evidence
            if mail.purpose not in (invoice.dispatch_data or {}).get('deliveries', {}):
                from models.workflows import Workflows
                step = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id=mail.purpose).first()
                delivery_evidence(invoice, mail.purpose, step.completed_by if step else None, 'email', mail.id)
            if mail.purpose != 'SENT2CUSTOMER':
                invoice.status = (InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT if mail.purpose == 'REMINDER_1_SENT'
                                  else InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT)
            record_invoice_change(db, invoice, None, 'mail.accepted_by_server' if mail.purpose == 'SENT2CUSTOMER' else 'invoice.delivery_confirmed', sent_mail=mail)


@operation("mail-worker")
def deliver_one(deliver=None) -> bool:
    with SessionLocal() as db:
        get_configuration(db, locked=True)
        active = transport(db)
        if active:
            if not active["outgoing_enabled"]:
                return False
        elif not (settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED):
            return False
        from core.notification_policy import KINDS, TREASURY_KINDS, effective_interval, in_delivery_slot
        from workflows.notification_batch import DigestValidator, notification_kinds
        from models.user import User
        from sqlalchemy import func
        mail = None
        validated_kinds = TREASURY_KINDS | {'digest', 'approval', 'task', 'inbox_reminder', 'process_info'}
        directory_unavailable = False
        digest_validator = None
        for candidate in (db.query(MailOutbox).options(defer(MailOutbox.message)).filter_by(state="queued")
                          .order_by(MailOutbox.created_at, MailOutbox.id)):
            kind = (candidate.purpose or '').removeprefix('notification.')
            # Standalone process notices and older single-kind entries lack
            # batch metadata. Their notification purpose still identifies them.
            kinds = notification_kinds(candidate)
            if candidate.notification_kinds or kinds & validated_kinds:
                from core.notification_recipients import recipients as current_recipients
                from workflows.notification_events import withdraw_snapshot
                if directory_unavailable:
                    continue
                if digest_validator is None:
                    try:
                        people = current_recipients(db)
                    except Exception as exc:
                        emit("mail.directory", state="waiting", code="RECIPIENT_LOOKUP_FAILED",
                             mail_id=candidate.id, exc=exc)
                        directory_unavailable = True
                        continue
                    digest_validator = DigestValidator(db, people, utcnow())
                if (candidate.attempt_count == 0 or 'process_info' in kinds) and not digest_validator.current(candidate):
                    if candidate.attempt_count:
                        # A manual retry must still be authorized. Preserve the
                        # first attempt and never replay its events automatically.
                        candidate.state = 'cancelled'
                        record(db, candidate, "snapshot")
                    else:
                        withdraw_snapshot(db, candidate)
                    db.commit()
                    return True
                if not digest_validator.in_slot(candidate):
                    continue
            elif kind in KINDS and (candidate.purpose or '').startswith('notification.'):
                user = db.query(User).filter(func.lower(User.email) == candidate.recipients[0].casefold()).first()
                interval = effective_interval(db, kind, user.id if user else None)
                if interval == 'never':
                    candidate.state = 'cancelled'
                    record(db, candidate, "schedule")
                    db.commit()
                    return True
                if not in_delivery_slot(interval, utcnow()):
                    continue
            mail = candidate
            break
        if mail is None:
            return False
        # Match the operator's lock order: invoice, transport, then outbox.
        # The configuration mutex already serializes competing workers.
        if mail.invoice_id:
            db.query(Invoice).filter_by(id=mail.invoice_id).with_for_update().first()
        active = transport(db, locked=True)
        if active and not active['outgoing_enabled']:
            return False
        if not active and not (settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED):
            return False
        mail = db.query(MailOutbox).filter_by(id=mail.id).populate_existing().with_for_update().first()
        if not mail or mail.state != 'queued':
            return True
        prepared = time.monotonic()
        try:
            with db.begin_nested():
                from core.outgoing_dispatch import refresh_queued_document
                refresh_queued_document(db, mail)
        except Exception as exc:
            mail.state, mail.error_code = 'uncertain', 'DOCUMENT_PREPARATION_FAILED'
            record(db, mail, "preparation", start=prepared, exc=exc)
            db.commit()
            return True
        expected = active["transport_key"] if active else None
        if mail.transport_key != expected or (active and mail.sender.casefold() != active["address"].casefold()):
            mail.state, mail.error_code = "uncertain", "TRANSPORT_CONFIGURATION_CHANGED"
            record(db, mail, "configuration", start=prepared)
            db.commit()
            return True
        mail.state, mail.attempted_at = "sending", utcnow()
        mail.attempt_id, mail.attempt_count = str(uuid4()), mail.attempt_count + 1
        mail.error_code, mail.provider_reference = None, None
        mail_id, attempt_id, invoice_id = mail.id, mail.attempt_id, mail.invoice_id
        sender, recipients, raw = mail.sender, mail.recipients, mail.message
        record(db, mail, "preparation", start=prepared)
        db.commit()
    sending = time.monotonic()
    reference, failure = None, None
    try:
        if deliver is not None:
            deliver(sender, recipients, raw)  # Injected isolated test transport.
        elif active and active["kind"] == "microsoft":
            message, attachments = outgoing_graph_message(sender, recipients, raw, mail_id)
            reference = GraphMailbox(active).send(message, attachments,
                lambda value: save_progress(mail_id, attempt_id, value))
        elif active:
            with smtp_connection(active) as connection:
                send_smtp_message(connection, sender, recipients, raw)
        else:
            deliver_smtp(sender, recipients, raw)
    except Exception as exc:
        # Never store remote response text, nor retry a possibly accepted message.
        failure = exc
    with SessionLocal() as db:
        if invoice_id:
            db.query(Invoice).filter_by(id=invoice_id).with_for_update().first()
        mail = db.query(MailOutbox).filter_by(id=mail_id).with_for_update().first()
        # A stale worker must not overwrite an operator's resolved attempt.
        if not mail or mail.state != "sending" or mail.attempt_id != attempt_id:
            return True
        if failure is not None:
            mail.state, mail.error_code = "uncertain", "DELIVERY_NOT_CONFIRMED"
        else:
            mail.state, mail.sent_at = "sent", utcnow()
            if reference:
                mail.provider_reference = reference
            accepted(db, mail)
        record(db, mail, "transport", start=sending, exc=failure)
        db.commit()
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    cleanup_at = 0
    while True:
        try:
            if time.monotonic() >= cleanup_at:
                with SessionLocal() as db:
                    purge_expired(db)
                    db.commit()
                cleanup_at = time.monotonic() + 60
            processed = deliver_one()
        except Exception as exc:
            with operation("mail-worker"):
                emit("mail.worker", code="MAIL_WORKER_FAILED", exc=exc)
            raise SystemExit(1) from None
        if args.once:
            break
        if not processed:
            time.sleep(5)


if __name__ == "__main__":
    main()
