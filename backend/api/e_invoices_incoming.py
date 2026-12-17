"""Authenticated facade for the isolated PDF/XML document worker."""
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, StrictBool, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from core.invoice_ids import InvoiceId
from core.invoice_discounts import with_discounts
from core.document_client import process_document
from core.security import require_permission, valid_access_token, get_accessible_invoice
from core import invoice_duplicates as duplicates
from models.invoice import Invoice
from models.user import User
from models.mailbox import InboxMessage
from core.uploads import read_document
from schema.e_invoice import ERechnungVerarbeitungAntwort
from schema.invoice import Invoice as InvoiceResponse, InvoiceCreate
from database import get_db
from core.access import FINANCE_ROLES, roles_for
from core.financial_access import locked_financial_context
from core.incoming_documents import check_incoming, suggested_fields
from core.mailbox_rules import invoice_values, matching_rules
from core.payment_detection import direct_debit_hint
from core.incoming_policy import policy, validate_intake, submission_errors
from core.invoice_integrity import check_revision, require_editable
from core.invoice_identity import incoming_conflict
from core.audit import record_invoice_change
from api.invoices import (can_access_budget, create_invoice_record, validate_invoice_access,
                          lock_budgets, update_budget_remaining_amount, notify_budget_overrun)
from models.invoice import InvoiceItem
from models.workflows import Workflows
from workflows.workflows import Workflow
from core import budget_distribution as distribution

router = APIRouter(prefix="/incoming-e-invoices", tags=["E-Rechnung Rechnungseingang"],
                   dependencies=[Depends(require_permission("invoice.write"))])


@router.post("/rechnung-verarbeiten", response_model=ERechnungVerarbeitungAntwort)
async def api_rechnung_verarbeiten(datei: Annotated[UploadFile, File(...)]):
    try:
        data = await read_document(datei, {".pdf", ".xml"})
        result = await process_document(data, suffix=Path(datei.filename or "").suffix.lower())
        return ERechnungVerarbeitungAntwort.model_validate({**result, "original_dateiname": datei.filename or ""})
    except ValidationError:
        raise HTTPException(502, "Ungültige Antwort der Dokumentverarbeitung.") from None
    finally:
        await datei.close()


class IncomingSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duplicate_decision: duplicates.Decision | None = None
    invoice: InvoiceCreate
    is_supplier_credit: StrictBool = False
    reviewed: bool
    review_reason: str | None = Field(None, max_length=2000)


@router.post('/duplicate-check')
def duplicate_check(value: duplicates.DuplicateProbe, db: Session = Depends(get_db),
                    claims=Depends(valid_access_token)):
    invoice, root_id = None, None
    hashes, sender = value.hashes, None
    if value.invoice_id:
        actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
        invoice = validate_invoice_access(db, value.invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES))
        hashes = [invoice.match_file, invoice.match_xml]
    elif value.document_id:
        from api.inbox import document
        row = document(db, claims, value.document_id)
        root_id = row.related_to or row.id
        sender = db.query(InboxMessage.sender).filter_by(id=row.message_id).scalar()
        hashes = [row.sha256, *hashes]
    data = duplicates.source(value.model_dump(), hashes, invoice_id=value.invoice_id, sender=sender)
    if invoice:
        stored = duplicates.invoice_source(invoice)
        data.update({k: stored[k] for k in ('order', 'seller', 'lines')})
    else:
        from core.invoice_identity import normalized
        data.update(lines=sorted(value.lines), order=normalized(value.order), seller=normalized(value.seller))
    from api.inbox import documents
    related = duplicates.inbox_matches(documents(db, claims), {0: data}, {0: root_id})
    return {'report': duplicates.check(db, claims, data, invoice), 'documents': related.get(0, [])}


@router.post('/invoice/{invoice_id}/duplicate-review')
def review_duplicate(value: duplicates.Decision, request: Request,
                     invoice: Invoice = Depends(get_accessible_invoice), claims=Depends(valid_access_token),
                     db: Session = Depends(get_db)):
    from core.invoice_integrity import require_open
    require_open(invoice)
    check_revision(invoice, request.headers.get('if-match'))
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    if not duplicates.can_review(db, claims, invoice, actor):
        raise HTTPException(403, 'Nur die zuständige Bearbeitung darf den Treffer klären.')
    report = duplicates.for_invoice(db, claims, invoice)
    if not report or not report['blocked']:
        raise HTTPException(409, 'Keine offene Dublettenprüfung. Bitte neu laden.')
    invoice.duplicate_review = duplicates.review_value(db, actor, report, value, allow_request=True)
    record_invoice_change(db, invoice, actor, 'duplicate.review')
    db.commit()
    return {'version': invoice.version}


@router.get('/requirements')
def requirements(request: Request, invoice_id: InvoiceId | None = None, db: Session = Depends(get_db)):
    _, claims, actor = locked_financial_context(db, request, 'invoice.write')
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES)) if invoice_id else None
    return policy(db, invoice)


def upload_assignment(db, request, metadata):
    """Suggest one accessible budget, without exposing rules or overriding the submitted choice."""
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    # No mail envelope exists on upload. A supplier's contact address is not a sender.
    matches = matching_rules(db, **invoice_values(None, metadata))
    budgets = {rule.budget_id for rule in matches}
    if len(budgets) > 1:
        return {"rule_conflict": True}
    if budgets:
        budget_id = budgets.pop()
        if can_access_budget(db, budget_id, actor, bool(roles_for(claims) & FINANCE_ROLES)):
            return {"rule_budget_id": budget_id}
    return {}


@router.post("/preview")
async def preview(request: Request, datei: Annotated[UploadFile, File(...)], db: Session = Depends(get_db)):
    try:
        data = await read_document(datei, {".pdf", ".xml"})
        await run_in_threadpool(db.rollback)
        checked = await check_incoming(data, datei.filename or "")
        result = checked.preview()
        if checked.structured:
            result.update(await run_in_threadpool(upload_assignment, db, request, checked.metadata))
        return result
    finally:
        await datei.close()


def prepare_intake(value, request, db):
    if not value.reviewed:
        raise HTTPException(422, "Bitte die Angaben mit dem Original abgleichen und die Prüfung bestätigen.")
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    global_finance = bool(roles_for(claims) & FINANCE_ROLES)
    if not value.invoice.budget_id or not can_access_budget(db, value.invoice.budget_id, actor, global_finance):
        raise HTTPException(403, "Kein Zugriff auf das gewählte Budget.")
    db.rollback()


async def persist(value, request, db, data, filename, invoice_id=None):
    await run_in_threadpool(prepare_intake, value, request, db)
    checked = await check_incoming(data, filename)
    return await run_in_threadpool(persist_checked, value, request, db, data, filename, invoice_id, checked)


def persist_checked(value, request, db, data, filename, invoice_id, checked):
    record = checked.record(value.invoice, value.review_reason, supplier_credit=value.is_supplier_credit)
    if checked.structured:
        distribution.validate_sources(record.budget_distribution, distribution.source_lines(checked.metadata))
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    global_finance = bool(roles_for(claims) & FINANCE_ROLES)
    files = checked.persistence(value.review_reason, record)
    files["document_fields"]["is_supplier_credit"] = value.is_supplier_credit
    try:
        if invoice_id is None:
            files['document_fields']['duplicate_review'] = duplicates.intake(
                db, claims, actor, duplicates.from_intake(record, files), value.duplicate_decision)
            invoice = create_invoice_record(db, record, actor, global_finance, **files)
        else:
            invoice = validate_invoice_access(db, invoice_id, actor, global_finance, for_update=True)
            require_editable(db, invoice, generated=True)
            check_revision(invoice, request.headers.get("if-match"))
            if invoice.is_outgoing:
                raise HTTPException(422, "Dies ist keine Eingangsrechnung.")
            if invoice.is_supplier_credit != value.is_supplier_credit:
                raise HTTPException(409, 'Die Belegart eines gespeicherten Vorgangs kann nicht geändert werden.')
            # No endpoint can replace the stored original in this editing flow.
            original = invoice.file_blob if filename.lower().endswith(".pdf") else invoice.xml_blob
            if original != data:
                raise HTTPException(409, "Das Original wurde inzwischen geändert. Bitte neu laden.")
            if not can_access_budget(db, record.budget_id, actor, global_finance):
                raise HTTPException(403, "Kein Zugriff auf das gewählte Budget.")
            old_budget, old_amount = invoice.budget_id, invoice.amount
            old_totals, old_distribution = distribution.amounts(invoice), invoice.budget_distribution
            budgets = lock_budgets(db, old_budget, record.budget_id, *old_totals, *distribution.target_budget_ids(record.budget_distribution))
            target = next((b for b in budgets if b.id == record.budget_id), None)
            if not target or target.is_archived:
                raise HTTPException(409, "Das gewählte Budget ist nicht verfügbar.")
            # Do not silently discard an unrelated separately stored XML.
            if invoice.xml_blob and files["xml_blob"] != invoice.xml_blob:
                raise HTTPException(409, "Die separat gespeicherte XML passt nicht zum Original. Bitte den Altbeleg fachlich klären.")
            invoice.duplicate_review = duplicates.intake(db, claims, actor,
                duplicates.from_intake(record, files, invoice_id=invoice.id), value.duplicate_decision, invoice)
            if (invoice.document_data or {}).get('mailbox_source_id'):
                files['document_fields']['document_data']['mailbox_source_id'] = invoice.document_data['mailbox_source_id']
            for key, val in {**record.model_dump(exclude={"items", "budget_distribution"}), **files["document_fields"],
                             "file_blob": files["file_blob"], "xml_blob": files["xml_blob"]}.items():
                setattr(invoice, key, val)
            validate_intake(db, invoice)
            db.query(InvoiceItem).filter_by(invoice_id=invoice.id).delete(synchronize_session=False)
            for item in record.items or []:
                db.add(InvoiceItem(invoice_id=invoice.id, **item.model_dump()))
            distribution.replace(db, invoice, record.budget_distribution, actor, global_finance, previous=old_totals)
            if old_budget != invoice.budget_id or old_amount != invoice.amount or old_distribution != invoice.budget_distribution:
                db.query(Workflows).filter_by(invoice_id=invoice.id).delete(synchronize_session=False)
                db.flush()
                Workflow(invoice, db).init()
                notify_budget_overrun(db, invoice, actor,
                                      previous_budget_id=old_budget, previous_amount=old_amount, previous_totals=old_totals)
            record_invoice_change(db, invoice, actor, "invoice.incoming_reviewed")
        db.commit()
        db.refresh(invoice)
        return invoice
    except IntegrityError as exc:
        db.rollback()
        raise incoming_conflict(exc) from None
    except Exception:
        db.rollback()
        raise


@router.post("/invoice", response_model=InvoiceResponse, status_code=201)
async def create(request: Request, datei: Annotated[UploadFile, File(...)],
                 data: Annotated[str, Form(max_length=64000)], db: Session = Depends(get_db)):
    try:
        try:
            value = IncomingSubmission.model_validate_json(data)
        except ValidationError as exc:
            submission_errors(exc)
        content = await read_document(datei, {".pdf", ".xml"})
        return await persist(value, request, db, content, datei.filename or "")
    finally:
        await datei.close()


@router.put("/invoice/{invoice_id}", response_model=InvoiceResponse)
async def edit(invoice_id: InvoiceId, value: IncomingSubmission, request: Request, db: Session = Depends(get_db)):
    content, filename = await run_in_threadpool(load_edit_original, invoice_id, request, db)
    return await persist(value, request, db, content, filename, invoice_id)


def load_edit_original(invoice_id, request, db):
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    current = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES))
    require_editable(db, current, generated=True)
    check_revision(current, request.headers.get("if-match"))
    if current.is_outgoing:
        raise HTTPException(422, "Dies ist keine Eingangsrechnung.")
    if current.file_blob and current.file_blob.startswith(b"%PDF-"):
        content, filename = current.file_blob, current.file_name or "Rechnungsoriginal.pdf"
    elif current.xml_blob and not current.file_blob:
        content, filename = current.xml_blob, current.xml_name or "Rechnungsoriginal.xml"
    else:
        raise HTTPException(409, "Dieser Altbeleg hat kein PDF-/XML-Original. Bitte zunächst über die bisherige Bearbeitung vervollständigen.")
    db.rollback()
    return content, filename


@router.get("/invoice/{invoice_id}/source")
def source(invoice_id: InvoiceId, request: Request, db: Session = Depends(get_db)):
    _, claims, actor = locked_financial_context(db, request, "invoice.read")
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES))
    if invoice.is_outgoing:
        raise HTTPException(422, "Dies ist keine Eingangsrechnung.")
    stored = invoice.document_data or {}
    has_pdf = bool(invoice.file_blob and invoice.file_blob.startswith(b"%PDF-"))
    return {"metadata": with_discounts(stored.get("metadata")), "review_reason": stored.get("review_reason"),
            "direct_debit_hint": direct_debit_hint(stored.get('metadata') or {}),
            "suggested": suggested_fields(stored.get('metadata') or {}),
            "has_pdf": has_pdf, "has_xml": bool(invoice.xml_blob),
            "can_review_original": has_pdf or bool(invoice.xml_blob and not invoice.file_blob)}
