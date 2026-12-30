"""Create and settle invoice corrections through the existing access and delivery paths."""
import base64
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, defer, load_only
from starlette.concurrency import run_in_threadpool

from api.e_invoices_outgoing import checked_document
from api.invoices import validate_invoice_access
from api.letterhead import active_letterhead
from core.access import FINANCE_ROLES, roles_for
from core import customer_refunds, receipt_waiver
from core.return_decisions import Decision, decide
from core.payment_returns import FollowUp, TASKS, permitted_tasks, pending_fee, payments as returnable_payments
from core.org_memberships import assignments_for
from core.audit import record_invoice_change
from core.bank_validation import optional_iban
from core.budget_distribution import amounts
from core.browser_sessions import utcnow
from core.config import settings
from core.financial_access import locked_financial_context
from core.generated_invoices import document_fields, outgoing_position_view, require_validated_outgoing, safe_number
from core.invoice_balance import (PAID, apply_incoming_settlement, balance, cancel_stale_reminders, confirm_adjusted_closure,
    for_receiving_payment, incoming_cases, manual_refundable, outgoing_credits, record_settlement, refund_cases, refund_review_pending, today)
from core.invoice_document import InvoiceDocument, Precise, Quantity
from core.invoice_ids import InvoiceId
from core.invoice_integrity import check_revision
from core.invoice_preview_cache import invoice_previews, preview_key
from core.mailbox_state import transport
from core.mailbox_cases import normalized
from core.outgoing import reserve_number
from core.outgoing_cancellation import require_intact, reversal_document
from core.outgoing_credit import available, available_position, build_credit, default_credit_mail, default_intro, issue, issued_rows, original_document
from core.payment_discount import check_receipt_reduction, receipt_options, reduced_income_shares, remainder_action
from core.security import get_accessible_invoice, require_permission, valid_access_token
from database import get_db
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice, InvoiceStatus
from models.invoice_correction import InvoiceSettlement, OutgoingCredit
from models.outgoing_cancellation import OutgoingCancellation
from models.user import User
from schema.money import Money
from schema.e_invoice import DokumentPruefbericht
from schema.workflows import MailContent
from core.invoice_attachments import additional_file, attachment_options, attach_documents

router = APIRouter(prefix='/invoice-corrections', tags=['Korrekturen und Rückzahlungen'],
                   dependencies=[Depends(require_permission('invoice.read'))])


class Revision(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    expected_invoice_version: int = Field(ge=1)

    @field_validator('reason', 'evidence', check_fields=False)
    @classmethod
    def plain_text(cls, value):
        # These fields also enter the audit log and JSON snapshots.
        if value and any(ord(c) < 32 and c not in '\n\r\t' for c in value):
            raise ValueError('Bitte keine unzulässigen Steuerzeichen verwenden.')
        return value


class CreditSelection(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    position: str = Field(min_length=1, max_length=20)
    quantity: Annotated[Quantity, Field(gt=0)]
    unit_discount: Annotated[Precise, Field(gt=0)] | None = None


class CreditDraft(Revision):
    reservation: UUID
    kind: Literal['partial', 'storno'] = 'partial'
    positions: list[CreditSelection] | None = Field(None, min_length=1, max_length=200)
    position: str | None = Field(None, min_length=1, max_length=20)
    quantity: Annotated[Quantity, Field(gt=0)] | None = None
    unit_discount: Annotated[Precise, Field(gt=0)] | None = None
    reason: str = Field(min_length=3, max_length=300)
    intro: str | None = Field(None, min_length=1, max_length=5000)

    @model_validator(mode='after')
    def unique_positions(self):
        if self.kind == 'storno':
            if any(value is not None for value in (self.positions, self.position, self.quantity, self.unit_discount, self.intro)):
                raise ValueError('Ein Vollstorno übernimmt sämtliche Angaben der Originalrechnung.')
            return self
        if self.positions is not None:
            if any(value is not None for value in (self.position, self.quantity, self.unit_discount)):
                raise ValueError('Bitte die zu mindernden Positionen gemeinsam angeben.')
            if len({item.position for item in self.positions}) != len(self.positions):
                raise ValueError('Jede Originalposition darf nur einmal ausgewählt werden.')
        elif self.position is None or self.quantity is None:
            raise ValueError('Bitte mindestens eine Position mit Menge auswählen.')
        return self

    def selections(self):
        return self.positions or [CreditSelection(position=self.position, quantity=self.quantity, unit_discount=self.unit_discount)]


class CreditDispatch(Revision):
    method: Literal['email', 'manual', 'approval']
    evidence: str = Field(default='', max_length=1000)
    mail: MailContent | None = None
    refund_iban: str | None = None
    _iban = field_validator('refund_iban', mode='before')(optional_iban)


class RefundRevision(CreditDraft):
    expected_refund_version: int = Field(ge=1)
    kind: Literal['partial'] = 'partial'


class SaveRefundRevision(RefundRevision):
    pdf_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    xml_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    mail: MailContent
    refund_iban: str | None = None
    _iban = field_validator('refund_iban', mode='before')(optional_iban)


class Settlement(Revision):
    kind: Literal['payment', 'refund', 'offset', 'remainder']
    close_with: Literal['discount', 'goodwill', 'request_waiver'] | None = None
    amount: Money = Field(gt=0)
    booking_date: date
    evidence: str = Field(default='', max_length=1000)
    confirm_overpayment: StrictBool = False
    expense_reduction: StrictBool | None = None
    offset_invoice_id: InvoiceId | None = None
    offset_invoice_version: int | None = Field(None, ge=1)


def editable_credit_context(db, request, invoice_id, version, *, revising=False):
    config, claims, actor = locked_financial_context(db, request, 'invoice.read')
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES), for_update=True)
    if (invoice.return_review or {}).get('pending') and invoice.is_outgoing:
        raise HTTPException(409, 'Bitte zuerst über die Rückbuchung entscheiden.')
    if (revising or invoice.status in PAID) and 'treasurer' not in roles_for(claims):
        raise HTTPException(403, 'Nach Zahlungseingang kann nur die Kasse die Rechnung korrigieren.')
    if revising and invoice.status not in PAID:
        raise HTTPException(409, 'Die Originalrechnung ist nicht mehr vollständig bezahlt.')
    check_revision(invoice, str(version))
    if not available(db, invoice, actor, treasurer='treasurer' in roles_for(claims)):
        raise HTTPException(409, 'Eine Teilgutschrift erfordert eine geprüfte und bereits versendete Originalrechnung und die Berechtigung zur Bearbeitung.')
    if (not revising and refund_review_pending(db, invoice)) or balance(db, invoice).cancelled:
        raise HTTPException(409, 'Für diese Rechnung läuft bereits ein Korrekturvorgang oder sie wurde vollständig storniert.')
    return config, invoice, actor


def credit_payload(credit):
    return dict(id=credit.id, number=credit.invoice_number, amount=str(credit.amount), state=credit.state,
                file_name=credit.file_name, xml_name=credit.xml_name, issued_at=credit.issued_at, kind=credit.kind,
                refund_invoice_id=credit.refund_invoice_id)


def draft_payload(db, invoice, credit):
    from core.customer_refunds import default_refund_mail, payout_amount
    active = transport(db)
    email_available = bool(invoice.customer_email and (
        active['outgoing_enabled'] if active else settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED))
    doc = InvoiceDocument.model_validate({key: value for key, value in credit.document_data.items() if not key.startswith('_')})
    current = balance(db, invoice) if invoice.status in PAID else None
    payout = payout_amount(current, credit) if current else None
    return credit_payload(credit) | attachment_options([credit], additional_file(invoice)) | dict(
        recipient=invoice.customer_email, email_available=email_available,
        format=credit.document_format, validation_report=credit.validation_report,
        expected_invoice_version=invoice.version, residual=str(-payout if payout is not None else doc.credit_balance),
        approval_amount=str(payout) if payout is not None else None,
        mail=default_refund_mail(invoice, credit, payout) if payout is not None else default_credit_mail(doc))


def add_timeline_actors(db, invoice, timeline, waiver_request, actor, treasury):
    """Resolve all participants together, using the same display names as workflow steps."""
    decisions, rejections = receipt_waiver.decision_history(db, invoice, actor, treasury)
    timeline.extend(rejections)
    if waiver_request:
        waiver_request['decisions'] = decisions
    elif (invoice.waiver_request or {}).get('state') == 'approved':
        for event in timeline:
            if event['kind'] == 'goodwill':
                event['decisions'] = decisions
    participants = list(timeline)
    for event in timeline:
        participants.extend(event.get('decisions', []))
    if waiver_request and waiver_request['state'] != 'rejected':
        participants.extend(decisions)
    if not participants:
        return
    ids = {row['actor_id'] for row in participants}
    users = db.query(User).options(load_only(User.first_name, User.last_name, User.username)).filter(User.id.in_(ids))
    names = {user.id: user.pretty_name for user in users}
    for row in participants:
        actor_id = row.pop('actor_id')
        row['actor_name'] = names.get(actor_id, f'Historisches Benutzerkonto #{actor_id}' if actor_id else 'System')


def credit_options(db, invoice):
    positions = []
    history = issued_rows(db, invoice)
    original = original_document(invoice)
    intro = default_intro(original)
    for line in original.posten:
        quantity, net = available_position(line, history)
        if quantity > 0 and net > 0:
            positions.append(dict(position=line.positionsnummer, description=line.beschreibung, quantity=str(quantity),
                                  net=str(net), unit_net=str(line.net / line.menge), tax=str(line.umsatzsteuersatz),
                                  tax_category=line.steuerkategorie, unit=line.einheit))
    return positions, intro


def refund_editor(db, refund):
    if not customer_refunds.editable(refund):
        return None
    info = customer_refunds.reference(refund)
    original = db.get(Invoice, info['original_id'])
    if not original or original.status not in PAID or not available(db, original, None, treasurer=True):
        return None
    credit = outgoing_credits(db, original).filter_by(id=info['credit_id'], refund_invoice_id=refund.id,
                                                     kind='partial', state='review').first()
    if not credit:
        return None
    draft = CreditDraft.model_validate(credit.inputs['request'])
    defaults = customer_refunds.default_refund_mail(original, credit, refund.amount)
    mail = info.get('mail') or defaults
    return dict(original_version=original.version, reservation=credit.number_key, balance=balance(db, original).payload(),
                positions=credit_options(db, original)[0], selected=draft.selections(), reason=draft.reason,
                intro=credit.document_data.get('einleitung'), refund_iban=refund.iban,
                include_additional_file=additional_file(refund),
                mail=mail if any(mail.get(k) != v for k, v in defaults.items()) else None)


@router.get('/invoice/{invoice_id}')
def invoice_corrections(invoice: Invoice = Depends(get_accessible_invoice), db: Session = Depends(get_db),
                        claims=Depends(valid_access_token)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    value = balance(db, invoice)
    paid = invoice.is_outgoing and invoice.status in PAID
    may_create = (invoice.is_outgoing and not value.correction_pending and not value.cancelled
        and not refund_review_pending(db, invoice) and available(db, invoice, actor, treasurer='treasurer' in roles_for(claims)))
    if invoice.is_outgoing and (invoice.return_review or {}).get('pending'):
        may_create = False
    positions, intro = credit_options(db, invoice) if may_create else ([], None)
    treasury = 'treasurer' in roles_for(claims)
    may_pay = (treasury and not value.correction_pending and value.outstanding > 0
               and for_receiving_payment(db, invoice, actor)[0])
    discount, waiver = receipt_options(db, invoice, value) if may_pay else (None, None)
    waiver_request = receipt_waiver.view(db, invoice, actor, treasury)
    if receipt_waiver.pending(invoice):
        discount = waiver = None
    events = []
    credit_rows = outgoing_credits(db, invoice).options(
        defer(OutgoingCredit.file_blob), defer(OutgoingCredit.xml_blob)).filter(OutgoingCredit.state != 'draft')
    credit_rows = credit_rows.order_by(OutgoingCredit.created_at, OutgoingCredit.id).all() if invoice.is_outgoing else []
    refund_query, refund = refund_cases(db, invoice)
    refund_states = dict(refund_query.with_entities(OutgoingCredit.id, refund.status).all()) if invoice.is_outgoing else {}
    adjusted = {}
    credits = []
    for item in credit_rows:
        credits.append(credit_payload(item) | dict(refund_status=refund_states.get(item.id), positions=outgoing_position_view(item.document_data),
            net=item.document_data.get('gesamtbetrag_netto'), tax=item.document_data.get('gesamt_umsatzsteuerbetrag')))
        if item.state == 'issued':
            for key, share in item.inputs['budget_shares'].items():
                budget_id = int(key)
                adjusted[budget_id] = adjusted.get(budget_id, Decimal(0)) + Decimal(share)
    allocated = amounts(invoice) if adjusted else {}
    budget_adjustments = [dict(budget_id=key, reduction=str(reduction), gross=str(allocated[key] - reduction))
                          for key, reduction in adjusted.items() if key in allocated]
    timeline = [dict(id=item.id, kind='credit', date=item.issued_at or item.created_at,
                     recorded_at=item.created_at, actor_id=item.created_by, amount=str(item.amount), number=item.invoice_number)
                for item in credit_rows if item.state == 'issued' or item.refund_invoice_id]
    if value.tracked:
        transactions = db.query(InvoiceSettlement).filter(or_(InvoiceSettlement.invoice_id == invoice.id,
            InvoiceSettlement.offset_invoice_id == invoice.id)).order_by(
            InvoiceSettlement.booking_date.desc(), InvoiceSettlement.created_at.desc(), InvoiceSettlement.id.desc())
        history = transactions.all()
        from core.bank_review import observed_methods
        methods = {} if invoice.is_outgoing or invoice.is_supplier_credit else observed_methods(db, invoice, history)
        for event in history:
            if invoice.is_outgoing or invoice.is_supplier_credit or invoice.return_review or event.id in methods:
                entry = dict(id=event.id, kind=event.kind, date=event.booking_date,
                    recorded_at=event.created_at, actor_id=event.created_by, amount=str(event.amount),
                    number=(event.offset_number if event.invoice_id == invoice.id else event.invoice_number) if treasury else None)
                # Only a waiver's own evidence is a reason. Payment notes may contain bank references.
                if treasury and event.kind == 'goodwill' and event.invoice_id == invoice.id:
                    entry['waiver_reason'] = event.evidence
                if event.id in methods:
                    entry['early_bank_method'] = methods[event.id]
                if event.kind == 'return':
                    entry['return_details'] = {k:v for k,v in (event.return_details or {}).items()
                                               if treasury or k in ('outstanding','bank','method','fee')}
                timeline.append(entry)
        if treasury:
            events = [dict(id=event.id, kind=event.kind, amount=str(event.amount), date=event.booking_date,
                evidence=event.evidence, other_number=(event.offset_number if event.invoice_id == invoice.id else event.invoice_number))
                for event in history[:25]]
    add_timeline_actors(db, invoice, timeline, waiver_request, actor, treasury)
    review = None
    if invoice.bank_review:
        from core.bank_review import admission, needs_verifier
        payments = invoice.bank_review['payments']
        review = dict(debit=all(p['method'] == 'direct_debit' for p in payments),
                      independent=needs_verifier(invoice),
                      can_verify=treasury and admission(db, invoice, actor) == (True, '', False))
    follow_up = None
    if invoice.return_review:
        units = {a.org_unit_id for a in assignments_for(db, actor) if a.responsible}
        follow_up = dict(invoice.return_review, allowed=permitted_tasks(invoice, actor, treasury, units, db=db))
        if invoice.is_outgoing and follow_up.get('pending'):
            follow_up.update(fee=str(pending_fee(db, invoice)),
                can_replace=bool(invoice.document_data and not (value.paid or value.credit or value.settled
                                 or value.offset_in or value.reduction)))
    return dict(refund_edit=refund_editor(db, invoice) if treasury and not invoice.is_outgoing else None,
                return_payments=returnable_payments(db, invoice, value) if treasury and value.paid else [],
                return_review=follow_up, bank_review=review, balance=value.payload(), can_create_credit=bool(positions), positions=positions, intro=intro,
                can_create_full_refund=paid and may_create and not any(item.state in {'queued', 'issued'} for item in credit_rows),
                needs_refund_approval=bool(paid), manual_refundable=str(manual_refundable(db, invoice, value)),
                receipt_discount=discount, receipt_waiver=waiver, waiver_request=waiver_request,
                remainder_action=remainder_action(discount, waiver, value),
                can_record_payment=may_pay, events=events, credits=credits, timeline=timeline, budget_adjustments=budget_adjustments)


@router.post('/invoice/{invoice_id}/return-decision')
def decide_return(invoice_id: InvoiceId, command: Decision, request: Request, db: Session = Depends(get_db)):
    _, claims, actor = locked_financial_context(db, request, 'invoice.read')
    return decide(db, invoice_id, actor, claims, command)


@router.post('/invoice/{invoice_id}/return-review')
def complete_return_task(command: FollowUp, invoice: Invoice = Depends(get_accessible_invoice),
                         db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    check_revision(invoice, str(command.version))
    units = {a.org_unit_id for a in assignments_for(db, actor) if a.responsible}
    if invoice.is_outgoing or command.task not in permitted_tasks(invoice, actor, 'treasurer' in roles_for(claims), units, db=db):
        raise HTTPException(403, 'Diese Aufgabe ist nicht zur Bearbeitung freigegeben.')
    tasks = [t for t in invoice.return_review['tasks'] if t != command.task]
    invoice.return_review = dict(invoice.return_review, tasks=tasks, pending=bool(tasks))
    record_invoice_change(db, invoice, actor, 'payment.return_reviewed', comment=command.note,
                          correction={'task': TASKS[command.task]})
    db.commit()
    return {'confirmed': True}


def prepare_credit(db, request, invoice_id, command):
    config, invoice, actor = editable_credit_context(db, request, invoice_id, command.expected_invoice_version)
    if balance(db, invoice).correction_pending:
        raise HTTPException(409, 'Zuerst den ausstehenden Korrekturversand bestätigen.')
    key = str(command.reservation)
    saved = outgoing_credits(db, invoice).filter_by(number_key=key, created_by=actor, original_version=invoice.version).first()
    if saved:
        if CreditDraft.model_validate(saved.inputs['request']) != command:
            raise HTTPException(409, 'Bitte für die geänderten Positionen eine neue Belegvorschau erzeugen.')
        return draft_payload(db, invoice, saved)
    issue_date = max(today(), original_document(invoice).rechnungsdatum)
    reservation = reserve_number(db, config, actor, invoice.budget_id, issue_date, key)
    doc, position = correction_document(db, invoice, reservation.number, issue_date, command)
    format_, header = invoice.document_format, active_letterhead(db)
    db.commit()
    return doc, position, format_, header


def correction_document(db, invoice, number, issue_date, command):
    if command.kind == 'partial':
        return build_credit(db, invoice, number, issue_date, command)
    if invoice.status not in PAID:
        raise HTTPException(409, 'Vor dem Zahlungseingang ist das Vollstorno im laufenden Workflow verfügbar.')
    if outgoing_credits(db, invoice).filter(OutgoingCredit.state.in_(['queued', 'issued'])).first():
        raise HTTPException(409, 'Nach einer Teilgutschrift können weitere Positionen per Teilgutschrift korrigiert werden.')
    shares = reduced_income_shares(invoice, balance(db, invoice).reduction)
    return reversal_document(invoice, number, issue_date), {
        'budget_shares': {str(key): str(amount) for key, amount in shares.items()}}


def revision_context(db, request, invoice_id, refund_id, command):
    _, original, actor = editable_credit_context(db, request, invoice_id, command.expected_invoice_version, revising=True)
    refund = validate_invoice_access(db, refund_id, actor, True, for_update=True)
    check_revision(refund, str(command.expected_refund_version))
    if not customer_refunds.editable(refund) or balance(db, original).correction_pending:
        raise HTTPException(409, 'Die Teilgutschrift kann nur vor der ersten Freigabe überarbeitet werden.')
    info = customer_refunds.reference(refund)
    credit = outgoing_credits(db, original).filter_by(id=info['credit_id'], refund_invoice_id=refund.id,
        kind='partial', state='review', number_key=str(command.reservation)).first()
    if not credit or info['original_id'] != original.id:
        raise HTTPException(409, 'Die Teilgutschrift gehört nicht zu dieser Rechnung.')
    require_intact(credit, label='Teilgutschrift')
    require_intact(refund, label='Teilgutschrift')
    document, position = build_credit(db, original, credit.invoice_number, refund.invoice_date.date(), command)
    return original, refund, credit, actor, document, position, active_letterhead(db)


def prepare_revision(db, request, invoice_id, refund_id, command):
    original, _, credit, _, document, _, header = revision_context(db, request, invoice_id, refund_id, command)
    # Preview the new amounts and mail without replacing either stored document.
    preview = OutgoingCredit(id=credit.id, invoice_number=credit.invoice_number, kind=credit.kind,
        amount=document.gross, document_data=document.model_dump(mode='json'), document_format=credit.document_format,
        file_name=credit.file_name, xml_name=credit.xml_name, state='draft')
    payload = draft_payload(db, original, preview)
    db.commit()
    return document, header, payload


@router.post('/invoice/{invoice_id}/refund/{refund_id}/preview')
async def revision_preview(invoice_id: InvoiceId, refund_id: InvoiceId, command: RefundRevision, request: Request,
                           db: Session = Depends(get_db)):
    doc, header, payload = await run_in_threadpool(prepare_revision, db, request, invoice_id, refund_id, command)
    result, _, _, report = await checked_document(doc, payload['format'], header, reuse_preview=True)
    invoice_previews.put(preview_key(doc, payload['format'], header), result)
    return payload | dict(validation_report=report, **{key: result[key] for key in
        ('pdf_base64', 'xml_base64', 'pdf_sha256', 'xml_sha256')})


@router.put('/invoice/{invoice_id}/refund/{refund_id}')
def revise_refund(invoice_id: InvoiceId, refund_id: InvoiceId, command: SaveRefundRevision, request: Request,
                  db: Session = Depends(get_db)):
    original, refund, credit, actor, doc, position, header = revision_context(db, request, invoice_id, refund_id, command)
    result = invoice_previews.get(preview_key(doc, credit.document_format, header))
    if not result or (command.pdf_sha256, command.xml_sha256) != (result['pdf_sha256'], result['xml_sha256']):
        raise HTTPException(409, 'Die Belegvorschau wurde geändert oder ist abgelaufen. Bitte erneut prüfen.')
    report = DokumentPruefbericht.model_validate(result['pruefbericht'])
    credit.original_version = original.version
    credit.inputs = position | {'request': command.model_dump(mode='json', include=set(CreditDraft.model_fields))}
    credit.amount = doc.gross
    credit.document_data, credit.validation_report = credit_fields(doc, credit.document_format, report, result)
    credit.file_blob, credit.xml_blob = base64.b64decode(result['pdf_base64']), base64.b64decode(result['xml_base64'])
    customer_refunds.submit(db, original, credit, doc, actor, command, refund=refund)
    db.commit()
    return credit_payload(credit)


def credit_fields(doc, format_, report, result):
    fields = document_fields(doc, format_, report)
    fields['document_data']['_artifacts'] = {key: result[key] for key in ('pdf_sha256', 'xml_sha256')}
    return fields['document_data'], fields['validation_report']


def save_credit(db, request, invoice_id, command, doc, position, format_, generated):
    _, invoice, actor = editable_credit_context(db, request, invoice_id, command.expected_invoice_version)
    if balance(db, invoice).correction_pending:
        raise HTTPException(409, 'Zuerst den ausstehenden Korrekturversand bestätigen.')
    key = str(command.reservation)
    existing = outgoing_credits(db, invoice).filter_by(number_key=key).first()
    if existing:
        if existing.created_by != actor or CreditDraft.model_validate(existing.inputs['request']) != command:
            raise HTTPException(409, 'Diese Belegnummer ist bereits an einen anderen Entwurf gebunden.')
        return draft_payload(db, invoice, existing)
    from models.outgoing import OutgoingNumber
    reservation = db.get(OutgoingNumber, key)
    if not reservation or reservation.invoice_id or reservation.actor_id != actor:
        raise HTTPException(409, 'Die Nummernreservierung ist nicht mehr verfügbar.')
    result, xml, pdf, report = generated
    data, validation = credit_fields(doc, format_, report, result)
    suffix = safe_number(doc.rechnungsnummer)
    from core.customer_refunds import label
    name = label(command.kind)
    credit = OutgoingCredit(invoice_id=invoice.id, original_version=invoice.version, number_key=key, created_by=actor,
        invoice_number=doc.rechnungsnummer, amount=abs(doc.gross), kind=command.kind,
        inputs=position | {'request': command.model_dump(mode='json')}, document_format=format_,
        document_data=data, validation_report=validation, file_blob=pdf, xml_blob=xml,
        file_name=f'{name}_{suffix}.pdf', xml_name=f'{name}_{suffix}.xml', created_at=utcnow())
    db.add(credit)
    db.flush()
    response = draft_payload(db, invoice, credit)
    db.commit()
    return response


@router.post('/invoice/{invoice_id}/draft')
async def draft(invoice_id: InvoiceId, command: CreditDraft, request: Request, db: Session = Depends(get_db)):
    pending = await run_in_threadpool(prepare_credit, db, request, invoice_id, command)
    if isinstance(pending, dict):
        return pending
    document, position, format_, header = pending
    generated = await checked_document(document, format_, header)
    return await run_in_threadpool(save_credit, db, request, invoice_id, command, document, position, format_, generated)


@router.post('/invoice/{invoice_id}/credit/{credit_id}/dispatch')
def dispatch(invoice_id: InvoiceId, credit_id: InvoiceId, command: CreditDispatch, request: Request,
             db: Session = Depends(get_db)):
    _, invoice, actor = editable_credit_context(db, request, invoice_id, command.expected_invoice_version)
    credit = outgoing_credits(db, invoice).filter_by(id=credit_id, created_by=actor, state='draft', original_version=invoice.version).first()
    if not credit or balance(db, invoice).correction_pending:
        raise HTTPException(409, 'Der Entwurf oder Rechnungsstand wurde geändert. Bitte eine neue Vorschau erstellen.')
    from core.customer_refunds import default_refund_mail, label, payout_amount, submit
    require_intact(credit, label=label(credit.kind))
    inputs = CreditDraft.model_validate(credit.inputs['request'])
    stored = InvoiceDocument.model_validate({key: value for key, value in credit.document_data.items() if not key.startswith('_')})
    if inputs.kind == 'partial' and inputs.intro is None:
        inputs = inputs.model_copy(update={'intro': stored.einleitung})
    document, position = correction_document(db, invoice, credit.invoice_number, stored.rechnungsdatum, inputs)
    if position != {key: value for key, value in credit.inputs.items() if key != 'request'} or document != stored or abs(document.gross) != credit.amount:
        raise HTTPException(409, 'Der verfügbare Minderungsbetrag wurde geändert. Bitte neu prüfen.')
    if (command.method == 'approval') != (invoice.status in PAID):
        raise HTTPException(409, 'Nach Zahlungseingang muss die Korrektur zur Freigabe und Auszahlung eingereicht werden.')
    if command.method == 'approval':
        if command.mail is None:
            command.mail = MailContent.model_validate(default_refund_mail(invoice, credit, payout_amount(balance(db, invoice), credit)))
        submit(db, invoice, credit, document, actor, command)
        db.commit()
        return credit_payload(credit)
    cancel_stale_reminders(db, invoice)
    if command.method == 'manual':
        if len(command.evidence) < 10:
            raise HTTPException(422, 'Bitte den bereits erfolgten Versand dokumentieren.')
        issue(db, invoice, credit, utcnow(), actor)
        record_invoice_change(db, invoice, actor, 'invoice.credit_delivery_documented', increment=False, comment=command.evidence)
    else:
        from workflows.mail import Mail
        try:
            require_validated_outgoing(invoice, email=True)
            content = command.mail or MailContent.model_validate(default_credit_mail(document))
            mail = Mail(db=db, invoice_id=invoice.id, purpose='CREDIT', subject=content.subject, text_body=content.body)
            mail.add_address('to', invoice.customer_email)
            attach_documents(mail, [credit], additional_file(invoice, content.include_additional_file))
            mail.send()
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        credit.state, credit.mail_id = 'queued', mail.outbox_id
        record_invoice_change(db, invoice, actor, 'invoice.credit_queued', correction={'number': credit.invoice_number, 'mail_id': mail.outbox_id})
    db.commit()
    return credit_payload(credit)


@router.get('/invoice/{invoice_id}/credit/{credit_id}/{kind}')
def credit_document(credit_id: InvoiceId, kind: Literal['pdf', 'xml'], invoice: Invoice = Depends(get_accessible_invoice),
                    claims=Depends(valid_access_token), db: Session = Depends(get_db)):
    credit = outgoing_credits(db, invoice).filter_by(id=credit_id).first()
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    if not credit or (credit.state == 'draft' and (credit.created_by != actor or credit.original_version != invoice.version)):
        raise HTTPException(404, 'Teilgutschrift nicht gefunden.')
    require_intact(credit, label='Teilgutschrift')
    name = credit.file_name if kind == 'pdf' else credit.xml_name
    return Response(credit.file_blob if kind == 'pdf' else credit.xml_blob,
                    media_type='application/pdf' if kind == 'pdf' else 'application/xml',
                    headers={'Content-Disposition': "inline; filename*=UTF-8''" + quote(name, safe=''),
                             'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


def counterparty(invoice):
    return invoice.customer_name if invoice.is_outgoing else invoice.supplier_name


def party_matches(left, right):
    if not normalized(counterparty(left)) or normalized(counterparty(left)) != normalized(counterparty(right)):
        return False
    if left.is_outgoing:
        tax_ids = [(invoice.document_data or {}).get('kunde_ust_idnr') for invoice in (left, right)]
    else:
        tax_ids = [left.vat_id, right.vat_id]
    if all(tax_ids):
        return normalized(tax_ids[0]).replace(' ', '') == normalized(tax_ids[1]).replace(' ', '')
    prefix = 'customer_' if left.is_outgoing else 'supplier_'
    return all(normalized(getattr(left, prefix + field)) and
               normalized(getattr(left, prefix + field)) == normalized(getattr(right, prefix + field))
               for field in ('address', 'zip_code', 'city', 'country'))


def offset_candidate(db, invoice, target, actor):
    return (invoice.id != target.id and not target.is_supplier_credit and invoice.is_outgoing == target.is_outgoing and
            invoice.currency == target.currency and party_matches(invoice, target) and
            balance(db, target).outstanding > 0 and for_receiving_payment(db, target, actor)[0])


@router.get('/invoice/{invoice_id}/offset-candidates')
def offset_candidates(search: str = Query('', max_length=100), invoice: Invoice = Depends(get_accessible_invoice),
                      claims=Depends(valid_access_token), db: Session = Depends(get_db)):
    if 'treasurer' not in roles_for(claims):
        raise HTTPException(403, 'Nur die Kasse kann Verrechnungen erfassen.')
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    column = Invoice.customer_name if invoice.is_outgoing else Invoice.supplier_name
    candidates = db.query(Invoice).filter_by(is_outgoing=invoice.is_outgoing, currency=invoice.currency, is_archived=False).filter(
        Invoice.id != invoice.id, column.ilike(counterparty(invoice) or '', escape='\\'))
    if search.strip():
        term = search.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        candidates = candidates.filter(Invoice.invoice_number.ilike('%' + term + '%', escape='\\'))
    results = []
    for target in candidates.order_by(Invoice.created_at.desc(), Invoice.id):
        if offset_candidate(db, invoice, target, actor):
            results.append(dict(id=target.id, version=target.version, number=target.invoice_number,
                                outstanding=str(balance(db, target).outstanding)))
            if len(results) == 20:
                break
    return {'items': results}


def apply_reduction(db, invoice, actor, command, option):
    kind = 'discount' if command.close_with == 'discount' else 'goodwill'
    note = 'Skonto innerhalb der vereinbarten Frist gewährt.' if kind == 'discount' else command.evidence
    reduction = record_settlement(db, invoice, actor, kind, Decimal(option['deduction']), command.booking_date, note)
    option.update(kind=kind, id=reduction.id, reason=note)
    return reduction


class WaiverDecision(Revision):
    decision: Literal['approve', 'reject', 'withdraw']
    reason: str | None = Field(default=None, max_length=1000)


@router.post('/invoice/{invoice_id}/waiver')
def decide_waiver(command: WaiverDecision, invoice: Invoice = Depends(get_accessible_invoice),
                  claims=Depends(valid_access_token), db: Session = Depends(get_db)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    check_revision(invoice, str(command.expected_invoice_version))
    request = receipt_waiver.pending(invoice)
    if not request:
        raise HTTPException(409, 'Der Antrag ist nicht mehr aktuell.')
    if receipt_waiver.decide(db, invoice, actor, 'treasurer' in roles_for(claims), command.decision, command.reason):
        allowed, reason = for_receiving_payment(db, invoice, actor)
        if not allowed:
            raise HTTPException(409, reason)
        from core.invoice_duplicates import require_cleared
        require_cleared(db, claims, invoice)
        payment = Settlement(expected_invoice_version=invoice.version, kind='remainder',
            amount=request['amount'], booking_date=request['booking_date'],
            close_with='request_waiver', evidence=request['reason'])
        option = check_receipt_reduction(db, invoice, balance(db, invoice), payment)
        cancel_stale_reminders(db, invoice)
        apply_reduction(db, invoice, actor, payment, option)
        confirm_adjusted_closure(db, invoice, actor, payment.booking_date, receipt_reduction=option)
        if not invoice.is_archived:
            raise HTTPException(409, 'Der Restbetrag konnte nicht vollständig ausgeglichen werden.')
    result = dict(balance=balance(db, invoice).payload(), version=invoice.version)
    db.commit()
    return result


@router.post('/invoice/{invoice_id}/bank-review')
def verify_statement(command: Revision, request: Request, invoice_id: InvoiceId, db: Session = Depends(get_db)):
    from core.bank_review import finish
    _, claims, actor = locked_financial_context(db, request, 'bank.import')
    invoice = validate_invoice_access(db, invoice_id, actor, True, for_update=True)
    check_revision(invoice, str(command.expected_invoice_version))
    if not finish(db, invoice, claims, verifier=actor):
        raise HTTPException(409, 'Keine offene Kontoauszugsprüfung.')
    db.commit()
    return dict(confirmed=True)


@router.post('/invoice/{invoice_id}/settle')
def settle(command: Settlement, invoice: Invoice = Depends(get_accessible_invoice), claims=Depends(valid_access_token),
           db: Session = Depends(get_db)):
    result = apply_settlement(db, claims, invoice, command)
    db.commit()
    return result


def apply_settlement(db, claims, invoice, command):
    if 'treasurer' not in roles_for(claims):
        raise HTTPException(403, 'Nur die Kasse kann Zahlungen und Verrechnungen erfassen.')
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    check_revision(invoice, str(command.expected_invoice_version))
    outgoing_payment = invoice.is_outgoing and command.kind in {'payment', 'remainder'}
    if (command.kind == 'remainder' and not command.close_with) or (command.close_with and not outgoing_payment):
        raise HTTPException(422, 'Ein Restbetrag kann nur bei einer Ausgangsrechnung ausdrücklich ausgeglichen werden.')
    supplier = invoice.is_supplier_credit
    if not supplier and command.expense_reduction is not None:
        raise HTTPException(422, 'Die Ausgabenminderung gilt nur für eigenständige Lieferantengutschriften.')
    if supplier:
        if command.kind == 'refund' or command.confirm_overpayment:
            raise HTTPException(422, 'Für eine Lieferantengutschrift sind nur Zahlungseingang und Verrechnung möglich.')
        if invoice.cash_paid_amount is not None and command.expense_reduction not in (None, invoice.expense_reduction):
            raise HTTPException(409, 'Nach dem ersten Ausgleich bleibt die Buchungsart unverändert.')
    if not outgoing_payment and not (supplier and command.kind == 'payment') and len(command.evidence) < 10:
        raise HTTPException(422, 'Bitte einen Nachweis mit mindestens 10 Zeichen eingeben.')
    if (command.kind == 'offset') != bool(command.offset_invoice_id and command.offset_invoice_version):
        raise HTTPException(422, 'Für die Verrechnung sind Zielrechnung und Belegversion erforderlich.')
    if command.kind != 'offset' and (command.offset_invoice_id or command.offset_invoice_version):
        raise HTTPException(422, 'Eine Zielrechnung ist nur für die Verrechnung zulässig.')
    from core import budget_year
    if command.booking_date > budget_year.today() or (invoice.invoice_date and command.booking_date < invoice.invoice_date.date()):
        raise HTTPException(422, 'Das Buchungsdatum muss zwischen Rechnungsdatum und heute liegen.')
    value = balance(db, invoice)
    if value.correction_pending:
        raise HTTPException(409, 'Zuerst den ausstehenden Korrekturversand bestätigen.')
    if command.close_with and receipt_waiver.pending(invoice):
        raise HTTPException(409, 'Bitte zuerst den offenen Verzichtsantrag abschließen oder zurückziehen.')
    requesting = command.close_with == 'request_waiver'
    option = check_receipt_reduction(db, invoice, value, command) if command.close_with else None
    if requesting and command.kind == 'payment' and command.booking_date.year != budget_year.today().year:
        raise HTTPException(422, 'Eine Teilzahlung mit ausstehender Freigabe darf nicht ins Vorjahr zurückdatiert werden.')
    if not option and command.booking_date.year != budget_year.today().year and (
            command.kind != 'payment' or command.amount < value.outstanding or invoice.is_archived):
        raise HTTPException(422, 'Nur eine abschließende Zahlung darf ins Vorjahr zurückdatiert werden.')
    target = None
    overpayment = None
    if command.kind in {'payment', 'remainder'} or supplier:
        allowed, reason = for_receiving_payment(db, invoice, actor)
        if not allowed:
            raise HTTPException(409, reason)
        if not value.outstanding:
            raise HTTPException(409, 'Für diese Rechnung ist kein Betrag mehr offen.')
        if command.amount > value.outstanding:
            if not outgoing_payment:
                raise HTTPException(422, 'Die Zahlung überschreitet den noch offenen Betrag.')
            if not command.confirm_overpayment:
                raise HTTPException(422, 'Bitte bestätigen, dass der höhere Betrag tatsächlich eingegangen ist.')
            overpayment = command.amount - value.outstanding
        if supplier and invoice.cash_paid_amount is None:
            invoice.expense_reduction = command.expense_reduction is True
        invoice.cash_paid_amount = value.paid + (command.amount if command.kind == 'payment' else 0)
    else:
        manual_maximum = manual_refundable(db, invoice, value)
        if command.amount > manual_maximum:
            raise HTTPException(422, 'Der Ausgleich überschreitet das noch offene Guthaben.')
    if command.kind == 'offset':
        target = validate_invoice_access(db, command.offset_invoice_id, actor, True, for_update=True)
        check_revision(target, str(command.offset_invoice_version))
        if not offset_candidate(db, invoice, target, actor) or command.amount > balance(db, target).outstanding:
            raise HTTPException(422, 'Die Zielrechnung muss einen ausreichenden offenen Betrag für dieselbe Partei und Währung haben.')
        if target.invoice_date and command.booking_date < target.invoice_date.date():
            raise HTTPException(422, 'Das Buchungsdatum liegt vor dem Datum der Verrechnungsrechnung.')
    if command.kind in {'payment', 'remainder'}:
        cancel_stale_reminders(db, invoice)
    if target:
        cancel_stale_reminders(db, target)
    from core.invoice_duplicates import require_cleared
    require_cleared(db, claims, invoice)
    if target:
        require_cleared(db, claims, target)
    event = None
    if command.kind != 'remainder':
        event = record_settlement(db, invoice, actor, command.kind, command.amount,
                                  command.booking_date, command.evidence, offset=target)
    if option and not requesting:
        reduction = apply_reduction(db, invoice, actor, command, option)
        if command.kind == 'remainder':
            event = reduction
    if supplier:
        from core.supplier_credit import book
        book(db, invoice, event, actor)
    elif command.kind != 'payment' and not invoice.is_outgoing:
        apply_incoming_settlement(db, invoice, command.amount)
        full = incoming_cases(db, invoice).filter_by(kind='storno', state='refund_pending').first()
        if full:
            full.version += 1
            if not balance(db, invoice).refundable:
                full.state, full.confirmed_at, full.confirmed_by = 'settled', utcnow(), actor
                full.booking_date = command.booking_date
    if event:
        details = dict(id=event.id, kind=event.kind, amount=str(event.amount), booking_date=event.booking_date.isoformat(),
                       offset_invoice_number=event.offset_number)
        if supplier:
            details['expense_reduction'] = invoice.expense_reduction
        if overpayment is not None:
            details['overpayment'] = str(overpayment)
        record_invoice_change(db, invoice, actor, 'invoice.settlement_' + event.kind, correction=details, comment=command.evidence)
    if target:
        record_invoice_change(db, target, actor, 'invoice.settlement_offset_received',
                              correction=details | {'source_invoice_number': invoice.invoice_number}, comment=command.evidence)
        confirm_adjusted_closure(db, target, actor, command.booking_date)
    if requesting:
        receipt_waiver.submit(db, invoice, actor, option, command)
    elif command.kind in {'payment', 'remainder'} or supplier:
        confirm_adjusted_closure(db, invoice, actor, command.booking_date, allow_refundable=overpayment is not None,
                                 receipt_reduction=option)
        if option and not invoice.is_archived:
            raise HTTPException(409, 'Der Restbetrag konnte nicht vollständig ausgeglichen werden.')
    result = dict(balance=balance(db, invoice).payload(), version=invoice.version)
    return result


@router.get('/settlements')
def settlements(page: int = Query(1, ge=1), direction: Literal['all', 'incoming', 'outgoing'] = 'all',
                db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    if 'treasurer' not in roles_for(claims):
        return {'items': [], 'total': 0, 'can_settle': False}
    incoming = db.query(IncomingCancellation.original_invoice_id).filter(IncomingCancellation.original_invoice_id.is_not(None))
    credits = db.query(OutgoingCredit.invoice_id).filter_by(state='issued')
    full = db.query(OutgoingCancellation.invoice_id).filter(OutgoingCancellation.delivered_at.is_not(None))
    offset_received = select(func.coalesce(func.sum(InvoiceSettlement.amount), 0)).where(
        InvoiceSettlement.offset_invoice_id == Invoice.id).scalar_subquery()
    overpaid = Invoice.is_outgoing.is_(True) & (
        Invoice.cash_paid_amount + offset_received > func.coalesce(Invoice.payment_amount, Invoice.amount))
    query = db.query(Invoice).options(load_only(Invoice.id, Invoice.version, Invoice.is_outgoing, Invoice.status,
        Invoice.currency, Invoice.invoice_number, Invoice.supplier_name, Invoice.customer_name, Invoice.invoice_date,
        Invoice.cash_paid_amount, Invoice.payment_amount, Invoice.amount)).filter(or_(
        Invoice.id.in_(incoming), Invoice.id.in_(credits), Invoice.id.in_(full), overpaid))
    if direction != 'all':
        query = query.filter(Invoice.is_outgoing.is_(direction == 'outgoing'))
    items = []
    for invoice in query.order_by(Invoice.updated_at.desc(), Invoice.id):
        value = balance(db, invoice)
        remaining = manual_refundable(db, invoice, value)
        if remaining > 0 and not value.correction_pending:
            data = value.payload() | {'refundable': str(remaining)}
            items.append(dict(id=invoice.id, version=invoice.version, is_outgoing=invoice.is_outgoing,
                              number=invoice.invoice_number, party=counterparty(invoice), currency=invoice.currency,
                              balance=data))
    return {'items': items[(page - 1) * 25:page * 25], 'total': len(items), 'can_settle': True}
