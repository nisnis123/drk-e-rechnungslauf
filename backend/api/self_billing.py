"""Generate buyer-issued invoices and submit them to the normal expense workflow."""
import base64
import hashlib
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StrictBool, ValidationError, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from api.e_invoices_outgoing import checked_document
from api.invoices import can_access_budget, create_invoice_record, validate_invoice_access
from api.letterhead import active_letterhead
from core.access import FINANCE_ROLES, roles_for
from core import budget_distribution as distribution
from core.audit import record_invoice_change
from core.browser_sessions import get_configuration, utcnow
from core.config import settings
from core.financial_access import locked_financial_context
from core.generated_invoices import document_fields, invoice_record, safe_number
from core.invoice_balance import today
from core.invoice_attachments import additional_file, attachment_options, attach_documents
from core.invoice_document import DocumentModel, InvoiceDocument, InvoiceLine, IssuerProfile
from core.invoice_ids import InvoiceId
from core.invoice_integrity import check_revision
from core.invoice_preview_cache import invoice_previews, preview_key
from core.mailbox_state import transport
from core.outgoing import reserve_number, settings_for
from core.security import get_accessible_invoice, require_permission
from core.self_billing import MAIL_PURPOSE, default_delivery_mail, delivery, delivery_role, may_create, requires_delivery, set_delivery
from core.customer_refunds import delivered, label, reference, refund_mail
from database import get_db
from models.mail_outbox import MailOutbox
from models.outgoing import OutgoingNumber
from models.user import User
from schema.budget_distribution import DistributionLine
from schema.e_invoice import DokumentPruefbericht
from workflows.approval_policy import payment_permission

router = APIRouter(prefix='/self-billing', tags=['Eigenständige Gutschriften'])
invoice_writer = require_permission('invoice.write')
invoice_reader = require_permission('invoice.read')


class Supplier(IssuerProfile):
    kontoname: str = Field(min_length=1, max_length=200)

    @model_validator(mode='after')
    def identifiable(self):
        if not (self.ust_idnr or self.steuernummer):
            raise ValueError('Bitte die Steuernummer oder USt-ID des Leistungserbringers angeben.')
        if not self.iban:
            raise ValueError('Bitte die IBAN des Leistungserbringers angeben.')
        return self


class SelfBillingDraft(DocumentModel):
    include_additional_file: StrictBool = False
    reservation: UUID
    revision: int = Field(ge=1)
    budget_id: int = Field(ge=1)
    format: Literal['xrechnung', 'zugferd']
    supplier: Supplier
    buyer_reference: str | None = Field(None, max_length=100)
    subject: str = Field(min_length=1, max_length=500)
    service_start: date
    service_end: date
    due_date: date
    # Older clients may still submit internal evidence.
    agreement_date: date | None = None
    agreement_reference: str | None = Field(None, min_length=5, max_length=500)
    agreement_confirmed: StrictBool | None = None
    notes: str | None = Field(None, max_length=2000)
    lines: list[InvoiceLine] = Field(min_length=1, max_length=200)
    budget_distribution: list[DistributionLine] | None = Field(None, max_length=200)


class SaveSelfBilling(SelfBillingDraft):
    pdf_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    xml_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class DeliveryCommand(DocumentModel):
    include_additional_file: StrictBool | None = None
    version: int = Field(ge=1)
    method: Literal['manual', 'email']
    evidence: str = Field('', max_length=500)


def configured_buyer(config):
    profile = (config.organization or {}).get('issuer')
    return IssuerProfile.model_validate(profile) if profile else None


@router.get('/options')
def options(db: Session = Depends(get_db), claims=Depends(invoice_writer)):
    config = get_configuration(db)
    allowed = may_create(config, roles_for(claims))
    buyer = configured_buyer(config) if allowed else None
    defaults = settings_for(config, for_editor=True) if allowed else None
    return {
        'can_create': allowed, 'revision': config.revision,
        'buyer': ({field: getattr(buyer, 'lieferant_' + field) for field in ('name', 'adresse', 'plz', 'ort', 'land')}
                  if buyer else None),
        'due_date': today() + timedelta(days=defaults.payment_days) if defaults else None,
        'tax_defaults': (defaults.model_dump(mode='json', include={'tax_category', 'tax_rate', 'exemption_reason'})
                         if defaults else None),
    }


def creation_context(db, request, value):
    config, claims, actor = locked_financial_context(db, request, 'invoice.write')
    roles = roles_for(claims)
    if not may_create(config, roles):
        raise HTTPException(403, 'Eigenständige Gutschriften sind für Ihre Rolle nicht freigeschaltet.')
    if config.revision != value.revision:
        raise HTTPException(409, 'Die Konfiguration wurde geändert. Bitte neu laden.')
    global_finance = bool(roles & FINANCE_ROLES)
    budgets = {value.budget_id} | distribution.target_budget_ids(value.budget_distribution)
    if any(not can_access_budget(db, budget_id, actor, global_finance) for budget_id in budgets):
        raise HTTPException(403, 'Kein Zugriff auf eines der ausgewählten Budgets.')
    return config, roles, actor, global_finance


def make_document(value, buyer, number, issued):
    agreement = (value.agreement_date, value.agreement_reference, value.agreement_confirmed)
    if any(field is not None for field in agreement):
        if not all(agreement) or value.agreement_date > issued:
            raise HTTPException(422, 'Bitte die vorab getroffene Vereinbarung zur Abrechnung per Gutschrift bestätigen.')
    if not value.service_start <= value.service_end <= issued:
        raise HTTPException(422, 'Bitte einen abgeschlossenen Leistungszeitraum mit Beginn und Ende angeben.')
    supplier = value.supplier.model_dump()
    supplier['lieferant_id'] = supplier['lieferant_id'] or (None if supplier['ust_idnr'] else supplier['steuernummer'])
    buyer_fields = {
        'kunde_' + field: getattr(buyer, 'lieferant_' + field)
        for field in ('name', 'adresszusatz', 'adresse', 'plz', 'ort', 'land', 'email', 'endpoint', 'endpoint_scheme')
    }
    buyer_vat = None if all(line.steuerkategorie == 'O' for line in value.lines) else buyer.ust_idnr
    try:
        document = InvoiceDocument(
            **supplier, **buyer_fields, kunde_ust_idnr=buyer_vat, kundennummer=value.buyer_reference,
            dokumenttyp='389', rechnungsnummer=number, rechnungsdatum=issued, faelligkeitsdatum=value.due_date,
            betreff=value.subject, waehrung='EUR', leistung_beginn=value.service_start,
            leistung_ende=value.service_end, posten=value.lines,
        )
    except ValidationError as exc:
        message = exc.errors(include_input=False, include_context=False)[0]['msg']
        raise HTTPException(422, message.removeprefix('Value error, ')) from None
    distribution.validate_sources(value.budget_distribution, distribution.document_lines(document))
    return document


def prepare_preview(db, request, value):
    config, _, actor, _ = creation_context(db, request, value)
    buyer = configured_buyer(config)
    if buyer is None:
        raise HTTPException(409, 'Bitte zuerst die eigenen Daten unter Administration → Rechnungssteller einrichten.')
    old = db.get(OutgoingNumber, str(value.reservation))
    if old and old.actor_id == actor and not old.invoice_id and old.invoice_date != today():
        raise HTTPException(409, 'Das Belegdatum hat sich geändert. Bitte mit einer neuen Vorschau prüfen.')
    allocation = reserve_number(db, config, actor, value.budget_id, today(), str(value.reservation))
    document = make_document(value, buyer, allocation.number, allocation.invoice_date)
    letterhead = active_letterhead(db)
    db.commit()
    return document, letterhead


@router.post('/preview', dependencies=[Depends(invoice_writer)])
async def preview(value: SelfBillingDraft, request: Request, db: Session = Depends(get_db)):
    document, letterhead = await run_in_threadpool(prepare_preview, db, request, value)
    result, _, _, _ = await checked_document(document, value.format, letterhead, reuse_preview=True)
    invoice_previews.put(preview_key(document, value.format, letterhead), result)
    return {**result, 'number': document.rechnungsnummer, 'amount': str(document.payable)}


@router.post('/invoices', status_code=201, dependencies=[Depends(invoice_writer)])
def create(value: SaveSelfBilling, request: Request, db: Session = Depends(get_db)):
    config, roles, actor, global_finance = creation_context(db, request, value)
    allocation = db.get(OutgoingNumber, str(value.reservation))
    if not allocation or (allocation.actor_id, allocation.budget_id) != (actor, value.budget_id):
        raise HTTPException(409, 'Bitte eine geprüfte Vorschau für dieses Budget erstellen.')
    hashes = {key: getattr(value, key) for key in ('pdf_sha256', 'xml_sha256')}
    # Keep duplicate submissions from earlier clients identifiable.
    exclude = {}
    if value.budget_distribution is None:
        exclude['budget_distribution'] = True
    if value.supplier.lieferant_adresszusatz is None:
        exclude['supplier'] = {'lieferant_adresszusatz'}
    input_hash = hashlib.sha256(value.model_dump_json(exclude=exclude).encode()).hexdigest()
    if allocation.invoice_id:
        invoice = validate_invoice_access(db, allocation.invoice_id, actor, global_finance)
        if invoice.is_self_billed and invoice.document_data.get('_self_billing', {}).get('submission_sha256') == input_hash:
            return {'id': invoice.id, 'number': invoice.invoice_number}
        raise HTTPException(409, 'Die Nummernreservierung wurde bereits verwendet.')
    buyer = configured_buyer(config)
    if buyer is None:
        raise HTTPException(409, 'Die eigenen Ausstellerdaten fehlen. Bitte zuerst die Einstellungen prüfen.')
    if allocation.invoice_date != today():
        raise HTTPException(409, 'Das Belegdatum hat sich geändert. Bitte mit einer neuen Vorschau prüfen.')
    document = make_document(value, buyer, allocation.number, allocation.invoice_date)
    letterhead = active_letterhead(db)
    result = invoice_previews.get(preview_key(document, value.format, letterhead))
    if not result or any(result.get(key) != digest for key, digest in hashes.items()):
        raise HTTPException(409, 'Die geprüfte Vorschau ist abgelaufen oder wurde geändert. Bitte neu prüfen.')
    report = DokumentPruefbericht.model_validate(result['pruefbericht'])
    fields = document_fields(document, value.format, report)
    fields['file_name'] = f'Gutschrift_{safe_number(document.rechnungsnummer)}.pdf'
    fields['is_self_billed'] = True
    if value.include_additional_file:
        fields['dispatch_data'] = {'include_additional_file': True}
    fields['document_data']['_artifacts'] = hashes | ({'letterhead': result['letterhead']} if result.get('letterhead') else {})
    evidence = {'submission_sha256': input_hash}
    if value.agreement_date:
        evidence.update(agreement_date=value.agreement_date.isoformat(), agreement_reference=value.agreement_reference)
    fields['document_data']['_self_billing'] = evidence
    record = invoice_record(document, value.budget_id, value.notes)
    record.is_outgoing = False
    record.extraction_source = 'self_billing'
    record.budget_distribution = value.budget_distribution
    try:
        invoice = create_invoice_record(
            db, record, actor, global_finance, file_blob=base64.b64decode(result['pdf_base64']),
            xml_blob=base64.b64decode(result['xml_base64']), document_fields=fields,
            treasury_creator='treasurer' in roles,
        )
        allocation.invoice_id = invoice.id
        db.commit()
        return {'id': invoice.id, 'number': document.rechnungsnummer}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Die Gutschrift oder ihre Belegnummer ist bereits erfasst.') from None


def delivery_mail(invoice):
    refund = reference(invoice)
    if not refund:
        return default_delivery_mail(invoice)
    content = refund.get('mail') or {}
    defaults = refund_mail(refund['kind'], invoice.invoice_number, refund['original_number'],
                           invoice.amount, currency=invoice.currency, sender=invoice.customer_name)
    return {key: content.get(key) or value for key, value in defaults.items()}


def delivery_payload(db, invoice, roles, actor):
    data = delivery(invoice)
    outbox = db.get(MailOutbox, data['mail_id']) if data.get('mail_id') and not data.get('at') else None
    may_deliver, reason = False, ''
    if not data and delivery_role(db, invoice, actor, roles):
        may_deliver, reason = payment_permission(db, invoice, actor, before_self_billing_delivery=True)
    active = transport(db) if may_deliver and invoice.supplier_email else None
    can_email = bool(may_deliver and invoice.supplier_email and (
        active['outgoing_enabled'] if active else settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED
    ))
    agreement = invoice.document_data.get('_self_billing', {})
    return {
        **attachment_options([invoice], additional_file(invoice)),
        'agreement_date': agreement.get('agreement_date'), 'agreement_reference': agreement.get('agreement_reference'),
        'version': invoice.version, 'can_deliver': may_deliver, 'can_email': can_email, 'reason': reason,
        'mail': delivery_mail(invoice) if can_email else None,
        'recipient': invoice.supplier_email, 'delivery_at': data.get('at'), 'method': data.get('method'),
        'document_label': label(reference(invoice)['kind']) if reference(invoice) else 'Gutschrift',
        'evidence': data.get('evidence'), 'mail_state': outbox.state if outbox else None,
    }


@router.get('/invoices/{invoice_id}/delivery')
def read_delivery(invoice=Depends(get_accessible_invoice), db: Session = Depends(get_db), claims=Depends(invoice_reader)):
    if not requires_delivery(invoice):
        raise HTTPException(404, 'Gutschrift nicht gefunden.')
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    return delivery_payload(db, invoice, roles_for(claims), actor)


@router.post('/invoices/{invoice_id}/delivery', dependencies=[Depends(invoice_writer)])
def confirm_delivery(invoice_id: InvoiceId, value: DeliveryCommand, request: Request, db: Session = Depends(get_db)):
    _, claims, actor = locked_financial_context(db, request, 'invoice.write')
    roles = roles_for(claims)
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles & FINANCE_ROLES), for_update=True)
    if not requires_delivery(invoice):
        raise HTTPException(404, 'Gutschrift nicht gefunden.')
    if not delivery_role(db, invoice, actor, roles):
        raise HTTPException(403, 'Keine Berechtigung für die Zustellung dieses Belegs.')
    check_revision(invoice, str(value.version))
    if delivery(invoice):
        raise HTTPException(409, 'Für die Gutschrift gibt es bereits einen Versandvorgang.')
    view = delivery_payload(db, invoice, roles, actor)
    if not view['can_deliver']:
        raise HTTPException(409, view['reason'])
    data = {'method': value.method, 'actor_id': actor}
    refund = reference(invoice)
    if value.method == 'manual':
        if len(value.evidence) < 10:
            raise HTTPException(422, 'Bitte Datum, Versandweg und die Zustellung an den Leistungserbringer dokumentieren.')
        timestamp = utcnow()
        data.update(at=timestamp.isoformat(), evidence=value.evidence)
        delivered(db, invoice, actor, timestamp)
        action = 'invoice.customer_refund_delivered' if refund else 'invoice.self_billing_delivered'
    else:
        if not view['can_email']:
            raise HTTPException(409, 'Für den Versand fehlt eine Empfängeradresse oder ein aktives Postfach.')
        from workflows.mail import Mail
        try:
            mail = Mail(db=db, invoice_id=invoice.id, purpose=MAIL_PURPOSE,
                        subject=view['mail']['subject'], text_body=view['mail']['body'])
            mail.add_address('to', invoice.supplier_email)
            attach_documents(mail, [invoice], additional_file(invoice, value.include_additional_file))
            mail.send()
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
        data['mail_id'] = mail.outbox_id
        action = 'invoice.customer_refund_queued' if refund else 'invoice.self_billing_queued'
    set_delivery(invoice, data)
    record_invoice_change(db, invoice, actor, action, comment=value.evidence or None)
    db.commit()
    return delivery_payload(db, invoice, roles, actor)
