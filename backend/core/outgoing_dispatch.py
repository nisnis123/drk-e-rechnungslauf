"""Finalize dates at dispatch without changing approved amounts or budget shares."""
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from core.browser_sessions import utcnow
from core.outgoing import OutgoingInvoiceDocument


def dispatch_day():
    return utcnow().replace(tzinfo=timezone.utc).astimezone(ZoneInfo('Europe/Berlin')).date()


def scheduling_data(value, actor):
    days = value.payment_days
    if days is None:
        days = (value.document.faelligkeitsdatum - value.document.rechnungsdatum).days
    if not 14 <= days <= 365:
        raise HTTPException(422, 'Bitte eine Zahlungsfrist von 14 bis 365 Tagen wählen.')
    if value.manual_invoice_date and value.document.rechnungsdatum > dispatch_day():
        raise HTTPException(422, 'Ein manuelles Rechnungsdatum darf nicht in der Zukunft liegen.')
    settings = {'payment_days': days, 'date_mode': 'manual' if value.manual_invoice_date else 'dispatch',
            'manual_date': value.document.rechnungsdatum.isoformat() if value.manual_invoice_date else None,
            'manual_date_confirmed_by': actor if value.manual_invoice_date else None,
            'manual_date_confirmed_at': utcnow().isoformat() if value.manual_invoice_date else None}
    if value.include_additional_file:
        settings['include_additional_file'] = True
    if value.custom_payment_terms is not None:
        settings['custom_payment_terms'] = value.custom_payment_terms
    return settings


def schedule(invoice):
    if invoice.dispatch_data:
        return deepcopy(invoice.dispatch_data)
    source = invoice.document_data or {}
    issued, due = source.get('rechnungsdatum'), source.get('faelligkeitsdatum')
    days = (date.fromisoformat(due) - date.fromisoformat(issued)).days if issued and due else 30
    return {'payment_days': max(14, min(365, days)), 'date_mode': 'dispatch', 'manual_date': None}


def dispatch_document(invoice, day=None):
    day = day or dispatch_day()
    settings = schedule(invoice)
    source = {k: v for k, v in invoice.document_data.items() if k != '_artifacts'}
    issued = date.fromisoformat(settings['manual_date']) if settings['date_mode'] == 'manual' else day
    source.update(rechnungsdatum=issued, faelligkeitsdatum=day + timedelta(days=settings['payment_days']))
    return OutgoingInvoiceDocument.model_validate(source)


def apply_final_document(invoice, document, generated, actor, day=None):
    from core.generated_invoices import document_fields
    result, xml, pdf, report = generated
    if document.gross != invoice.amount or document.payable != invoice.payment_amount:
        raise HTTPException(409, 'Die endgültigen Dokumente weichen vom freigegebenen Rechnungsbetrag ab.')
    fields = document_fields(document, invoice.document_format, report)
    fields['document_data']['_artifacts'] = {key: result[key] for key in ('pdf_sha256', 'xml_sha256')}
    if result.get('letterhead'):
        fields['document_data']['_artifacts']['letterhead'] = result['letterhead']
    for key, value in fields.items():
        setattr(invoice, key, value)
    invoice.file_blob, invoice.xml_blob = pdf, xml
    invoice.invoice_date = datetime.combine(document.rechnungsdatum, time())
    invoice.due_date = datetime.combine(document.faelligkeitsdatum, time())
    settings = schedule(invoice)
    settings.update(finalized_on=(day or dispatch_day()).isoformat(), finalized_at=utcnow().isoformat(), finalized_by=actor)
    invoice.dispatch_data = settings


def require_prepared(invoice):
    if not invoice.dispatch_data or invoice.dispatch_data.get('finalized_on') != dispatch_day().isoformat():
        raise HTTPException(409, 'Bitte die endgültigen Rechnungsdokumente für den heutigen Versand erzeugen und erneut prüfen.')


def delivery_evidence(invoice, step_id, actor, method, note=None, content=None):
    settings = schedule(invoice)
    deliveries = dict(settings.get('deliveries', {}))
    if step_id in deliveries:
        raise HTTPException(409, 'Dieser Versand wurde bereits dokumentiert.')
    deliveries[step_id] = {'method': method, 'at': utcnow().isoformat(), 'actor_id': actor,
        'note': note, 'content': content, **invoice.document_data.get('_artifacts', {})}
    settings['deliveries'] = deliveries
    invoice.dispatch_data = settings


def original_delivered(invoice):
    return bool((invoice.dispatch_data or {}).get('deliveries', {}).get('SENT2CUSTOMER'))


def can_return_to_draft(db, invoice, actor, treasurer):
    """Submitting the delivery is final, even before the worker picks it up."""
    from models.invoice import InvoiceStatus
    from models.mail_outbox import MailOutbox
    from workflows.action_validaton_utils import ActionValidationUtils
    if (not invoice.is_outgoing or invoice.is_archived or invoice.cash_paid_amount is not None
            or invoice.document_format not in {'zugferd', 'xrechnung'}
            or invoice.status not in {InvoiceStatus.PENDING, InvoiceStatus.OUT_AWAITING_APPROVAL}
            or (invoice.dispatch_data or {}).get('deliveries')):
        return False
    if not (treasurer or actor == invoice.creator_id or
            ActionValidationUtils(db, actor, invoice, None, False).is_responsible_in_budget_org_unit()):
        return False
    send_step = next((s for s in invoice.workflows if s.step_id == 'SENT2CUSTOMER'), None)
    if not send_step or any(s.completed and s.step_position >= send_step.step_position for s in invoice.workflows):
        return False
    return db.query(MailOutbox.id).filter(
        MailOutbox.invoice_id == invoice.id, MailOutbox.state != 'cancelled').first() is None


def return_to_draft(db, invoice, actor, treasurer, command):
    """Caller holds the configuration and invoice locks, as does the mail worker."""
    from core.audit import record_invoice_change, serializable
    from core.invoice_integrity import check_revision, require_open
    from models.invoice import InvoiceStatus
    from models.notifications import TaskNotificationReceipt
    from processes.store import invoice_version
    from workflows.notification_events import discard_progress

    check_revision(invoice, str(command.expected_invoice_version))
    require_open(invoice)
    if not can_return_to_draft(db, invoice, actor, treasurer):
        raise HTTPException(409, 'Diese Rechnung kann nicht mehr als Entwurf bearbeitet werden.')
    invoice_version(db, invoice)
    discard_progress(db, invoice, returning_to_draft=True)
    db.query(TaskNotificationReceipt).filter_by(invoice_id=invoice.id).delete(synchronize_session=False)
    # Keep the signed plan and previous audit snapshots. No previous approval
    # counts towards the next submission, even when only the text changes.
    previous = [{'step_id': s.step_id, 'position': s.step_position, 'description': s.description,
                 'completed': s.completed, 'completed_by': s.completed_by, 'completed_at': serializable(s.completed_at)}
                for s in sorted(invoice.workflows, key=lambda step: step.step_position)]
    for step in invoice.workflows:
        step.completed, step.completed_by, step.completed_at = False, None, None
    for share in invoice.budget_allocations:
        share.approved_by = share.approved_at = None
        share.lead_approved_by = share.lead_approved_at = None
    invoice.invoice_date = invoice.due_date = None
    invoice.dispatch_data = {k: v for k, v in schedule(invoice).items()
                             if k not in {'finalized_at', 'finalized_by', 'finalized_on'}}
    invoice.status = InvoiceStatus.OUT_DRAFT_CREATED
    record_invoice_change(db, invoice, actor, 'invoice.returned_to_draft', comment=command.comment,
                          routing={'previous_workflow': previous})


def prepare_context(db, request, invoice_id, command):
    from core.financial_access import locked_financial_context
    from core.access import roles_for, FINANCE_ROLES
    from api.invoices import validate_invoice_access
    from api.workflows import require_delivery_settled, MAIL_STEPS
    from core.invoice_integrity import require_open, check_revision
    from models.workflows import Workflows
    from workflows.action_validaton_utils import ActionValidationUtils
    config, claims, actor = locked_financial_context(db, request, 'invoice.read')
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES), for_update=True)
    require_open(invoice)
    require_delivery_settled(db, invoice)
    check_revision(invoice, str(command.expected_invoice_version))
    step = db.query(Workflows).filter_by(invoice_id=invoice.id, completed=False).order_by(Workflows.step_position).first()
    if not step or step.step_id not in MAIL_STEPS or (step.step_id, step.step_position) != (command.expected_step_id, command.expected_step_position):
        raise HTTPException(409, 'Der Versandschritt wurde geändert. Bitte die Rechnung neu laden.')
    roles = roles_for(claims)
    allowed, reason = ActionValidationUtils(db, actor, invoice, step, 'treasurer' in roles, roles).validate_step_permissions()
    if not allowed:
        raise HTTPException(403, reason)
    return invoice, step, actor, claims


async def prepare_delivery(db, request, invoice_id, command):
    from starlette.concurrency import run_in_threadpool
    from api.e_invoices_outgoing import checked_document
    from api.letterhead import active_letterhead
    from core.audit import record_invoice_change

    def snapshot():
        invoice, step, actor, claims = prepare_context(db, request, invoice_id, command)
        day = dispatch_day()
        if step.step_id != 'SENT2CUSTOMER' or (invoice.dispatch_data or {}).get('finalized_on') == day.isoformat():
            return None
        document, format_, letterhead = dispatch_document(invoice, day), invoice.document_format, active_letterhead(db)
        db.rollback()
        return document, format_, letterhead, day

    pending = await run_in_threadpool(snapshot)
    if pending:
        document, format_, letterhead, day = pending
        result = await checked_document(document, format_, letterhead)

        def persist():
            invoice, step, actor, claims = prepare_context(db, request, invoice_id, command)
            if dispatch_day() != day:
                raise HTTPException(409, 'Der Versandtag hat gewechselt. Bitte die Dokumente erneut vorbereiten.')
            apply_final_document(invoice, document, result, actor, day)
            record_invoice_change(db, invoice, actor, 'invoice.dispatch_prepared')
            db.commit()
        await run_in_threadpool(persist)


def refresh_queued_document(db, mail):
    """An unattempted queue entry crossing midnight receives today's dates.

    After any delivery attempt the original MIME and documents stay immutable:
    an uncertain acknowledgement may already have delivered that exact invoice.
    """
    if mail.purpose != 'SENT2CUSTOMER' or mail.attempt_count:
        return
    from models.invoice import Invoice
    invoice = db.query(Invoice).filter_by(id=mail.invoice_id).with_for_update().first()
    if not invoice or not invoice.dispatch_data or original_delivered(invoice):
        return
    day = dispatch_day()
    if invoice.dispatch_data.get('finalized_on') == day.isoformat():
        return
    import asyncio
    from email.parser import BytesParser
    from email.policy import SMTP
    from email.utils import formatdate
    from api.e_invoices_outgoing import checked_document
    from api.letterhead import active_letterhead
    from core.audit import record_invoice_change
    from core.generated_invoices import require_validated_outgoing
    require_validated_outgoing(invoice, email=True)
    document = dispatch_document(invoice, day)
    generated = asyncio.run(checked_document(document, invoice.document_format, active_letterhead(db)))
    if dispatch_day() != day:
        raise ValueError('Der Versandtag hat während der Dokumentprüfung gewechselt.')
    message = BytesParser(policy=SMTP).parsebytes(mail.message)
    if 'Date' in message:
        message.replace_header('Date', formatdate(localtime=False))
    old_deadline = invoice.due_date.strftime('%d.%m.%Y') if invoice.due_date else None
    apply_final_document(invoice, document, generated, None, day)
    # Messages queued before single-file delivery always contained both parts.
    expected = invoice.dispatch_data.get('queued_attachment_kinds', ['pdf', 'xml'])
    replaced = []
    for part in message.walk():
        name = part.get_filename()
        if name in {invoice.file_name, invoice.xml_name}:
            kind = 'pdf' if name == invoice.file_name else 'xml'
            part.set_content(invoice.file_blob if kind == 'pdf' else invoice.xml_blob,
                             maintype='application', subtype=kind)
            part.add_header('Content-Disposition', 'attachment', filename=name)
            replaced.append(kind)
        elif name or part.get_content_disposition() == 'attachment':
            raise ValueError('Unerwarteter Anhang in der Versandwarteschlange.')
        elif part.get_content_type() == 'text/plain' and not name and old_deadline:
            part.set_content(part.get_content().replace(old_deadline, invoice.due_date.strftime('%d.%m.%Y')))
    if sorted(replaced) != sorted(expected):
        raise ValueError('Die Versandanhänge stimmen nicht mit der Rechnung überein.')
    mail.message = message.as_bytes(policy=SMTP)
    record_invoice_change(db, invoice, None, 'invoice.dispatch_dates_refreshed')
