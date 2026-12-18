"""One outgoing return decision under the invoice and financial locks."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictBool

from core import receipt_waiver
from core.access import FINANCE_ROLES, roles_for
from core.audit import record_invoice_change
from core.correspondence import formal_letter
from core.generated_invoices import require_validated_outgoing
from core.invoice_attachments import attachment_options, workflow_documents
from core.invoice_balance import (balance, has_pending_delivery, refund_review_pending, today)
from core.invoice_duplicates import require_cleared
from core.invoice_ids import InvoiceId
from core.invoice_integrity import check_revision
from core.org_memberships import assignments_for
from core.outgoing_cancellation import confirmed_original, finish
from core.payment_returns import StrictModel, pending_fee, permitted_tasks
from models.invoice import InvoiceStatus
from processes.store import invoice_version
from schema.workflows import CancelWorkflowRequest, MailContent


class Choice(StrictModel):
    version: int = Field(ge=1)
    pass_fee: StrictBool | None = None


class Replacement(Choice):
    id: InvoiceId


class Decision(Choice):
    action: Literal['preview', 'remind', 'stop', 'settled']
    mail: MailContent | None = None
    note: str = Field('', max_length=500)
    confirmed: StrictBool = False
    manual: StrictBool = False


def context(db, invoice_id, actor, claims, command):
    from api.invoices import validate_invoice_access
    roles = roles_for(claims)
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles & FINANCE_ROLES), for_update=True)
    check_revision(invoice, str(command.version))
    review = invoice.return_review or {}
    if not invoice.is_outgoing or not review.get('pending'):
        raise HTTPException(409, 'Keine offene Rückbuchung für diese Ausgangsrechnung.')
    units = {a.org_unit_id for a in assignments_for(db, actor) if a.responsible}
    if not permitted_tasks(invoice, actor, 'treasurer' in roles, units, db=db):
        raise HTTPException(403, 'Nur die Kasse oder die zuständige Budgetverantwortung kann darüber entscheiden.')
    invoice_version(db, invoice)
    value = balance(db, invoice)
    if getattr(command, 'action', None) == 'settled':
        if value.outstanding:
            raise HTTPException(409, 'Für diese Rechnung ist noch ein Betrag offen.')
        return invoice, value, Decimal(0)
    if (invoice.is_archived or invoice.status in (InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED)
            or not value.outstanding or value.cancelled or value.correction_pending or refund_review_pending(db, invoice)
            or receipt_waiver.pending(invoice) or has_pending_delivery(db, invoice)):
        raise HTTPException(409, 'Bitte zuerst den Zahlungsstand, offene Korrekturen und den Postausgang prüfen.')
    require_cleared(db, claims, invoice)
    fee = pending_fee(db, invoice)
    if (fee and command.pass_fee is None) or (not fee and command.pass_fee):
        raise HTTPException(422, 'Bitte über die ausgewiesene Bankgebühr entscheiden.')
    return invoice, value, fee if command.pass_fee else Decimal(0)


def money(amount):
    return f'{amount:.2f} EUR'.replace('.', ',')


def reminder(db, invoice, value, fee):
    from api.workflows import email_unavailable_reason, local_mailpit_delivery
    if not confirmed_original(db, invoice):
        raise HTTPException(409, 'Der ursprüngliche Rechnungsversand ist noch nicht bestätigt.')
    try:
        require_validated_outgoing(invoice)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    number = invoice.invoice_number
    day = date.fromisoformat(invoice.return_review['day'])
    amount = f'Offener Betrag aus der Rechnung {number} · {money(value.outstanding)}'
    if value.return_fee:
        amount = f'Bisher offen einschließlich früherer Rückgabegebühren · {money(value.outstanding)}'
    if fee:
        amount += f'\nBankgebühr für die Rückbuchung · {money(fee)}'
    amount += f'\nBitte überweisen Sie insgesamt {money(value.outstanding + fee)}.'
    body = formal_letter(
        f'die Zahlung zu unserer Rechnung {number} wurde am {day:%d.%m.%Y} zurückgebucht. '
        'Die ursprüngliche Rechnung finden Sie nochmals im Anhang.', amount,
        f'Bitte geben Sie bei der Überweisung die Rechnungsnummer {number} an. '
        'Sollten Sie den Betrag inzwischen überwiesen haben, betrachten Sie diese Nachricht bitte als gegenstandslos.',
        'Bei Fragen zur Rückbuchung helfen wir Ihnen gerne weiter.', sender=invoice.supplier_name)
    reason = email_unavailable_reason(db)
    if not invoice.customer_email:
        reason = 'Für diese Rechnung fehlt die E-Mail-Adresse.'
    return dict(subject=f'Zahlungserinnerung zur Rechnung {number}', body=body, recipient=invoice.customer_email,
                unavailable=reason, local_mailpit=local_mailpit_delivery(),
                **attachment_options(workflow_documents(db, invoice, 'REMINDER_1_SENT'), True))


def resolve(db, invoice, actor, action, fee, *, note='', replacement=None, mail_id=None, evidence=None):
    review = dict(invoice.return_review, pending=False, tasks=[], decision=action, passed=str(fee),
                  fee=str(pending_fee(db, invoice)))
    if action == 'remind':
        review.update(delivery='queued' if mail_id else 'manual', charged=str(Decimal(review.get('charged', '0')) + fee),
                      pause_until=(today() + timedelta(days=7)).isoformat())
    if replacement:
        review.update(replacement_id=replacement.id, replacement_number=replacement.invoice_number)
    invoice.return_review = review
    record_invoice_change(db, invoice, actor, 'payment.return_' + action, comment=note,
        correction=dict(fee=review['fee'], passed=str(fee), mail_id=mail_id, evidence=evidence,
                        replacement_number=review.get('replacement_number')))
    if action in ('stop', 'replace'):
        finish(db, invoice, actor, CancelWorkflowRequest(expected_invoice_version=invoice.version,
               comment=note, confirmed=True), return_action=True)


def decide(db, invoice_id, actor, claims, command):
    invoice, value, fee = context(db, invoice_id, actor, claims, command)
    if command.action == 'preview':
        return reminder(db, invoice, value, fee)
    if not command.confirmed:
        raise HTTPException(422, 'Bitte die Entscheidung bestätigen.')
    mail_id = None
    note = command.note
    evidence = None
    if command.action == 'remind':
        from workflows.workflow_executor import queue_invoice_email
        draft = reminder(db, invoice, value, fee)
        if not command.mail:
            raise HTTPException(422, 'Bitte den Text der Zahlungserinnerung prüfen.')
        if command.manual:
            if len(note) < 10:
                raise HTTPException(422, 'Bitte den anderweitigen Versand nachvollziehbar dokumentieren.')
            evidence = command.mail.model_dump()
        else:
            if draft['unavailable']:
                raise HTTPException(409, draft['unavailable'])
            try:
                mail_id = queue_invoice_email(db, invoice, actor, 'REMINDER_1_SENT', command.mail.subject,
                    command.mail.body, command.mail, purpose='RETURN_REMINDER')
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(409, str(exc)) from None
    elif command.action == 'stop':
        fee = Decimal(0)
        note = note or 'Vorgang nach Rückbuchung eingestellt. Keine weitere Forderung.'
    resolve(db, invoice, actor, command.action, fee, note=note, mail_id=mail_id, evidence=evidence)
    db.commit()
    return {'confirmed': True}


def replace_return(db, replacement, actor, claims, command):
    original, value, fee = context(db, command.id, actor, claims, command)
    if value.paid or value.credit or value.settled or value.offset_in or value.reduction:
        raise HTTPException(409, 'Bitte verbliebene Zahlungen oder Korrekturen vor einer Neuausstellung klären.')
    if replacement.currency != original.currency or replacement.invoice_number == original.invoice_number:
        raise HTTPException(422, 'Die Ersatzrechnung benötigt eine neue Nummer und dieselbe Währung.')
    if fee:
        from core.invoice_document import InvoiceDocument, rounded
        doc = InvoiceDocument.model_validate({k:v for k,v in replacement.document_data.items() if not k.startswith('_')})
        amounts = [rounded(line.net * (1 + line.umsatzsteuersatz / 100)) for line in doc.posten
                   if line.beschreibung == 'Bankgebühr zur Rückbuchung']
        if amounts != [fee]:
            raise HTTPException(422, f'Bitte die Position „Bankgebühr zur Rückbuchung“ mit {money(fee)} brutto beibehalten.')
    note = f'Nach Rückbuchung durch Rechnung {replacement.invoice_number} ersetzt.'
    resolve(db, original, actor, 'replace', fee, note=note, replacement=replacement)
    record_invoice_change(db, replacement, actor, 'payment.return_replacement', increment=False,
                          comment=f'Ersatz für Rechnung {original.invoice_number} nach Rückbuchung.')
