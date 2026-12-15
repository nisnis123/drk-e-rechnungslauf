"""Operational follow-up to a sent invoice. Never reopen the signed approval steps."""
from copy import deepcopy
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import defer

from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.mailbox_actions import enqueue
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from models.mailbox import InboxDocument, InboxMessage
from models.workflows import Workflows

RESEND = 'CUSTOMER_RESEND'
LABEL = 'Rechnung erneut versenden'


def failures(invoice):
    return (invoice.dispatch_data or {}).get('failures', []) if invoice.is_outgoing else []


def pending(invoice):
    history = failures(invoice)
    return history[-1] if history and not history[-1].get('resolution') else None


def sending_step(db, invoice):
    return db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='SENT2CUSTOMER', completed=True).first()


def match_report(db, report, mailbox):
    """Lock the parent before the inbox. Ignore stale bounces, copies and forwarded mail."""
    if not report or report['sender'].casefold() != mailbox.casefold():
        return None
    mail = db.query(MailOutbox).options(defer(MailOutbox.message)).filter_by(id=report['outbox_id']).first()
    if (not mail or not mail.invoice_id or mail.purpose not in {'SENT2CUSTOMER', RESEND}
            or mail.state != 'sent' or mail.sender.casefold() != report['sender'].casefold()
            or [a.casefold() for a in mail.recipients] != [report['recipient'].casefold()]):
        return None
    invoice = db.query(Invoice).filter_by(id=mail.invoice_id, is_outgoing=True, is_archived=False).with_for_update().first()
    if not invoice or invoice.status not in {
        InvoiceStatus.OUT_SENT_AWAITING_PAYMENT, InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT,
        InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT, InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE,
    } or not invoice.process_version_id or not sending_step(db, invoice):
        return None
    history = failures(invoice)
    if history:
        latest = history[-1]
        if latest.get('resolution') != 'email' or latest.get('retry_id') != mail.id:
            return None
    else:
        evidence = (invoice.dispatch_data or {}).get('deliveries', {}).get('SENT2CUSTOMER')
        if mail.purpose != 'SENT2CUSTOMER':
            return None
        if evidence and (evidence.get('method') != 'email' or evidence.get('note') != mail.id):
            return None
        if not evidence:
            # Historical invoices without a delivery snapshot require exactly one send.
            if not mail.sent_at or db.query(MailOutbox.id).filter_by(
                    invoice_id=invoice.id, purpose='SENT2CUSTOMER', state='sent').count() != 1:
                return None
    return invoice


def attach_report(db, invoice, message, report):
    from core.invoice_balance import cancel_stale_reminders
    cancel_stale_reminders(db, invoice, queued_only=True)
    now = utcnow()
    document_id = str(uuid4())
    # Use the normal invoice attachment and retention link. No attachment from
    # inside the returned message can enter invoice intake or source selection.
    db.add(InboxDocument(id=document_id, message_id=message.id, invoice_id=invoice.id,
        budget_id=invoice.budget_id, filename='Zustellbericht.eml', media_type='message/rfc822',
        content=message.raw_message, sha256=message.raw_sha256, status='converted',
        extracted={'case_role': 'supporting'}, created_at=now, modified_at=now))
    message.status = 'delivery_failure'
    entry = {**report, 'message_id': message.id, 'document_id': document_id, 'at': now.isoformat()}
    snapshot = deepcopy(invoice.dispatch_data or {})
    if 'SENT2CUSTOMER' not in snapshot.setdefault('deliveries', {}):
        # A pre-existing invoice stays issued even if it predates delivery snapshots.
        sent_at = db.query(MailOutbox.sent_at).filter_by(id=report['outbox_id']).scalar()
        snapshot['deliveries']['SENT2CUSTOMER'] = {
            'method': 'email', 'at': sent_at.isoformat(), 'actor_id': sending_step(db, invoice).completed_by,
            'note': report['outbox_id'], 'content': None}
    snapshot.setdefault('failures', []).append(entry)
    invoice.dispatch_data = snapshot
    record_invoice_change(db, invoice, None, 'mail.delivery_failed')


def update_case(db, invoice, *, resolution=None, **data):
    snapshot = deepcopy(invoice.dispatch_data)
    issue = snapshot['failures'][-1]
    issue.update(data)
    if resolution:
        message = db.query(InboxMessage).filter_by(id=issue['message_id']).with_for_update().one()
        message.status, message.version = 'processed', message.version + 1
        enqueue(db, message, 'Unzustellbar')
        issue.update(resolution=resolution, resolved_at=utcnow().isoformat())
    invoice.dispatch_data = snapshot


def accept_resend(db, mail):
    invoice = db.get(Invoice, mail.invoice_id)
    if invoice and (pending(invoice) or {}).get('retry_id') == mail.id:
        update_case(db, invoice, resolution='email')
        record_invoice_change(db, invoice, None, 'mail.redelivered', sent_mail=mail)


def resolve(db, invoice, step, actor, command, executor):
    issue = pending(invoice)
    if not issue or issue.get('retry_id') or issue['message_id'] != command.failure_id:
        raise HTTPException(409, 'Die Zustellmeldung wurde inzwischen bearbeitet. Bitte neu laden.')
    details = dict(actor_id=actor, comment=command.comment)
    if command.received:
        update_case(db, invoice, resolution='received', **details)
        event = 'mail.receipt_confirmed'
    elif command.manual_delivery:
        update_case(db, invoice, resolution='manual', manual=command.manual_delivery.model_dump(), **details)
        event = 'mail.resent_manually'
    else:
        retry_id = executor.send_customer_email(purpose=RESEND)
        update_case(db, invoice, retry_id=retry_id, retry_recipient=invoice.customer_email, **details)
        event = 'mail.resend_queued'
    record_invoice_change(db, invoice, actor, event, comment=command.comment, workflow_step=step)
