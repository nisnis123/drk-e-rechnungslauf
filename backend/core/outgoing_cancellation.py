"""Server-owned reversal documents; stopping a workflow never records a payment."""
import hashlib
from datetime import date

from fastapi import HTTPException

from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.correspondence import formal_letter
from core.generated_invoices import require_validated_outgoing
from core.invoice_document import InvoiceDocument, cancellation_document
from models.invoice import InvoiceStatus
from models.mail_outbox import MailOutbox
from models.outgoing_cancellation import OutgoingCancellation
from models.workflows import Workflows
from workflows.action_validaton_utils import ActionValidationUtils


def may_cancel(db, invoice, actor):
    from core.invoice_balance import PAID
    from core.failed_delivery import pending
    if pending(invoice) or (invoice.return_review or {}).get('pending'):
        return False
    if not invoice.is_outgoing or invoice.is_archived or invoice.status in PAID | {InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED}:
        return False
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if cancellation and cancellation.completed_at:
        return False
    validator = ActionValidationUtils(db, actor, invoice, None, False)
    return validator.is_invoice_creator() or validator.is_responsible_in_budget_org_unit()


def require_cancellable(db, invoice, actor):
    if not may_cancel(db, invoice, actor):
        raise HTTPException(403, 'Nur Rechnungsersteller, Budgetverantwortliche und übergeordnete Verantwortliche können einen noch nicht abgebrochenen Ausgangsprozess abbrechen.')


def confirmed_original(db, invoice):
    from core.outgoing_dispatch import original_delivered
    if original_delivered(invoice):
        return True
    return db.query(MailOutbox.id).filter_by(invoice_id=invoice.id, purpose='SENT2CUSTOMER', state='sent').first() is not None


def options(db, invoice, actor):
    from core.invoice_balance import balance, has_partial_credit
    cancellation = db.get(OutgoingCancellation, invoice.id)
    done = bool(cancellation and cancellation.completed_at)
    mail = db.get(MailOutbox, cancellation.mail_id) if done and cancellation.mail_id else None
    available = confirmed_original(db, invoice)
    reason = None
    try:
        require_validated_outgoing(invoice)
    except ValueError as exc:
        available, reason = False, str(exc)
    if not available and not reason:
        reason = 'Eine Stornorechnung kann erst nach bestätigtem Versand der ursprünglichen Rechnung erstellt werden.'
    partial = invoice.is_outgoing and has_partial_credit(db, invoice)
    pending = partial and balance(db, invoice).correction_pending
    if pending:
        available, reason = False, 'Bitte zuerst den ausstehenden Versand der Teilgutschrift im Postausgang klären.'
    elif partial:
        available, reason = False, 'Für diese Rechnung sind Teilgutschriften ausgestellt. Der Workflow kann intern beendet werden.'
    return dict(cancel=not pending and may_cancel(db, invoice, actor), cancellation_available=available,
        cancellation_reason=reason, cancelled=done, cancellation_mode=cancellation.mode if done else None,
        cancellation_number=cancellation.invoice_number if done and cancellation.mode == 'storno' else None,
        cancellation_delivery_state=mail.state if mail else None,
        invoice_version=invoice.version, is_outgoing=bool(invoice.is_outgoing))


def reversal_document(invoice, number: str, issued: date):
    """Preserve parties, tax treatment and prices; invert quantities and totals."""
    require_validated_outgoing(invoice)
    original = InvoiceDocument.model_validate({k: v for k, v in invoice.document_data.items() if k != '_artifacts'})
    try:
        return cancellation_document(original, number, issued)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def default_mail(invoice, cancellation):
    number = invoice.invoice_number
    return {'subject': f'Stornorechnung zur Rechnung {number}', 'body': formal_letter(
        f'im Anhang übersenden wir Ihnen die Stornorechnung {cancellation.invoice_number} zur Rechnung {number}.',
        'Die ursprüngliche Rechnung wird dadurch vollständig aufgehoben. Bitte leisten Sie auf diese Rechnung keine Zahlung mehr.',
        sender=invoice.supplier_name)}


def require_intact(cancellation, *, label='Stornorechnung'):
    report, data = cancellation.validation_report or {}, cancellation.document_data or {}
    if report.get('status') != 'gueltig' or report.get('partial_profile') or not cancellation.file_blob or not cancellation.xml_blob:
        raise HTTPException(409, f'Die {label} muss zuerst erfolgreich vorbereitet und geprüft werden.')
    for key, blob in [('pdf_sha256', cancellation.file_blob), ('xml_sha256', cancellation.xml_blob)]:
        if hashlib.sha256(blob).hexdigest() != data.get('_artifacts', {}).get(key):
            raise HTTPException(409, f'Die gespeicherte {label} stimmt nicht mit dem geprüften Beleg überein.')
    primary = cancellation.file_blob if cancellation.document_format == 'zugferd' else cancellation.xml_blob
    if hashlib.sha256(primary).hexdigest() != report.get('input_sha256'):
        raise HTTPException(409, f'Der Prüfbericht gehört nicht zur gespeicherten {label}.')


def finish(db, invoice, actor, command, *, return_action=False):
    from core.invoice_balance import balance, has_partial_credit
    if return_action:
        # The return decision already holds the invoice lock and checked its narrower actor scope.
        if command.send_cancellation or invoice.is_archived or (invoice.return_review or {}).get('decision') not in ('stop', 'replace'):
            raise HTTPException(409, 'Die Rückbuchung ist nicht mehr offen.')
    else:
        require_cancellable(db, invoice, actor)
    if has_partial_credit(db, invoice):
        if balance(db, invoice).correction_pending:
            raise HTTPException(409, 'Bitte zuerst den ausstehenden Versand der Teilgutschrift im Postausgang klären.')
        if command.send_cancellation:
            raise HTTPException(409, 'Nach einer Teilgutschrift ist der interne Workflow-Abbruch verfügbar.')
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if command.send_cancellation:
        if not confirmed_original(db, invoice):
            raise HTTPException(409, 'Der Versand der ursprünglichen Rechnung ist noch nicht bestätigt.')
        if (not cancellation or cancellation.original_version != invoice.version
                or cancellation.invoice_number != command.cancellation_number):
            raise HTTPException(409, 'Bitte die Stornorechnung für die aktuelle Belegversion erneut vorbereiten.')
        require_intact(cancellation)
        # No document, address, format or number is accepted from the browser.
        from workflows.mail import Mail
        doc = InvoiceDocument.model_validate({k: v for k, v in cancellation.document_data.items() if k != '_artifacts'})
        expected = reversal_document(invoice, cancellation.invoice_number, doc.rechnungsdatum)
        if doc != expected:
            raise HTTPException(409, 'Die Stornorechnung wurde gegenüber der Originalrechnung verändert.')
        mail = Mail(db=db, invoice_id=invoice.id, purpose='CANCELLATION',
            subject=command.mail.subject, text_body=command.mail.body)
        # A delivery address corrected at dispatch takes precedence over the
        # original document's contact field, just as it does for reminders.
        recipient = invoice.customer_email or doc.kunde_email
        if not recipient:
            raise HTTPException(422, 'Für den Versand der Stornorechnung fehlt die E-Mail-Adresse des Empfängers.')
        mail.add_address('to', recipient)
        from core.invoice_attachments import attach_documents, additional_file
        attach_documents(mail, [cancellation], additional_file(invoice, command.mail.include_additional_file))
        mail.send()
        cancellation.mail_id = mail.outbox_id
        from core.notification_policy import effective_interval
        if effective_interval(db, 'sent_copy') != 'never':
            from core.role_recipients import treasury_bcc
            from workflows.notifications import internal_mail
            copy = internal_mail(db=db, subject=command.mail.subject,
                text_body=f'Stornoversand: {command.mail.subject}\nEmpfänger: {recipient}',
                invoice=invoice, kind='sent_copy', actor_id=actor)
            copy.source_mail_id = mail.outbox_id
            copy.add_address('to', treasury_bcc(db))
            copy.send()
    elif cancellation is None:
        cancellation = OutgoingCancellation(invoice_id=invoice.id, original_version=invoice.version, created_at=utcnow())
        db.add(cancellation)

    # The financial/configuration lock also serializes mail-worker claims.
    # A mail already sending or uncertain is retained as delivery evidence.
    for pending in db.query(MailOutbox).filter(MailOutbox.invoice_id == invoice.id,
            MailOutbox.purpose.in_(['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT', 'RETURN_REMINDER']),
            MailOutbox.state == 'queued').with_for_update():
        pending.state = 'cancelled'
    cancellation.mode = 'storno' if command.send_cancellation else 'internal'
    cancellation.completed_at, cancellation.completed_by = utcnow(), actor
    position = max((s.step_position for s in invoice.workflows), default=0) + 1
    cancelled_step = Workflows(invoice_id=invoice.id, step_id='CANCELLED', step_position=position,
        description='Workflow abgebrochen; Stornorechnung zum Versand vorgemerkt' if command.send_cancellation else 'Workflow intern abgebrochen',
        responsible='Rechnungsersteller / Budgetverantwortliche', action='', completed=True,
        completed_at=cancellation.completed_at, completed_by=actor)
    db.add(cancelled_step)
    paid = invoice.status in {InvoiceStatus.PAID, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED, InvoiceStatus.OUT_PROCESS_CLOSED}
    if not paid:
        invoice.status = InvoiceStatus.REJECTED
    invoice.is_archived = True
    from core.budget_distribution import release
    release(db, invoice)
    # Audit the reference and document hashes alongside the unchanged original.
    record_invoice_change(db, invoice, actor, 'workflow.cancelled_with_storno' if command.send_cancellation else 'workflow.cancelled',
        comment=command.comment, workflow_step=cancelled_step,
        cancellation=dict(mode=cancellation.mode,
        invoice_number=cancellation.invoice_number if command.send_cancellation else None,
        original_invoice_number=invoice.invoice_number, mail_id=cancellation.mail_id,
        artifacts=(cancellation.document_data or {}).get('_artifacts') if command.send_cancellation else None))
    if not return_action:
        db.commit()
    return {'message': 'Workflow abgebrochen. Die Stornorechnung ist zum Versand vorgemerkt.' if command.send_cancellation
            else 'Workflow intern abgebrochen. Es wurde keine Stornorechnung versendet.'}
