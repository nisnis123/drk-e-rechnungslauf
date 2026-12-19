"""Authenticated outgoing generation; never claim conformance without evidence."""

import base64
import hashlib
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import StrictBool, ValidationError

from core.invoice_ids import InvoiceId
from core.document_client import generate_invoice_document
from core.invoice_preview_cache import invoice_previews, preview_key
from core.security import require_permission
from schema.e_invoice import DokumentPruefbericht
from fastapi import Request
from sqlalchemy.orm import Session
from database import get_db
from core.outgoing import OutgoingInvoiceDocument, PaymentDays, require_number, remember_recipient
from starlette.concurrency import run_in_threadpool

router = APIRouter(
    prefix="/outgoing-e-invoices",
    tags=["E-Rechnung Rechnungsausgang"],
    dependencies=[Depends(require_permission("invoice.write"))],
)


async def checked_document(document, format_, letterhead=None, *, reuse_preview=False):
    if format_ == "xrechnung":
        try:
            document.require_xrechnung()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    result = invoice_previews.get(preview_key(document, format_, letterhead)) if reuse_preview else None
    if result is None:
        result = await generate_invoice_document(document, format_, letterhead["payload"]) if letterhead else await generate_invoice_document(document, format_)
    try:
        report = DokumentPruefbericht.model_validate(result.get("pruefbericht"))
        if (
            report.status != "gueltig"
            or report.partial_profile
            or result.get("generated") is not True
        ):
            code = 503 if report.status == "fehler" else 422
            raise HTTPException(
                code,
                {
                    "message": "Die Rechnung hat die technische Prüfung nicht bestanden.",
                    "pruefbericht": report.model_dump(mode="json"),
                },
            )
        xml = base64.b64decode(result["xml_base64"], validate=True)
        pdf = base64.b64decode(result["pdf_base64"], validate=True)
        if (
            not xml.startswith(b"<?xml")
            or not pdf.startswith(b"%PDF-")
            or len(pdf) > 2 * 1024 * 1024
            or len(xml) > 512 * 1024
        ):
            raise ValueError()
        if (
            hashlib.sha256(xml).hexdigest() != result["xml_sha256"]
            or hashlib.sha256(pdf).hexdigest() != result["pdf_sha256"]
        ):
            raise ValueError()
        expected = (
            result["pdf_sha256"] if format_ == "zugferd" else result["xml_sha256"]
        )
        if (
            report.input_sha256 != expected
            or not report.report_sha256
            or not report.validator_manifest_sha256
        ):
            raise ValueError()
        if format_ == "zugferd" and not (
            report.scope == "hybrid_pdf" and report.pdfa_valid and report.xml_valid
        ):
            raise ValueError()
        if format_ == "xrechnung" and report.scope != "xml":
            raise ValueError()
        if letterhead:
            result["letterhead"] = letterhead["provenance"]
        return result, xml, pdf, report
    except (ValidationError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Ungültige Antwort der Rechnungserzeugung.") from None


@router.post("/generate")
async def generate(
    document: OutgoingInvoiceDocument,
    request: Request,
    budget_id: int = Query(..., gt=0),
    invoice_id: InvoiceId | None = None,
    db: Session = Depends(get_db),
    format: Literal["xrechnung", "zugferd"] = Query("zugferd"),
):
    letterhead = await run_in_threadpool(check_preview_number, document, request, db, budget_id, invoice_id)
    result, _, _, _ = await checked_document(document, format, letterhead)
    invoice_previews.put(preview_key(document, format, letterhead), result)
    return result


@router.post("/generate-xrechnung-xml", response_class=Response)
async def generate_xrechnung_xml_endpoint(document: OutgoingInvoiceDocument, request: Request,
    budget_id: int = Query(..., gt=0), invoice_id: InvoiceId | None = None, db: Session = Depends(get_db)):
    letterhead = await run_in_threadpool(check_preview_number, document, request, db, budget_id, invoice_id)
    result, xml, _, report = await checked_document(document, "xrechnung", letterhead)
    return Response(
        xml,
        media_type="application/xml",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote("XRechnung_" + document.rechnungsnummer + ".xml", safe=""),
            "X-Invoice-Validation": report.status,
            "X-Content-SHA256": result["xml_sha256"],
            "Cache-Control": "no-store",
        },
    )


@router.post("/generate-einvoice-pdf", response_class=Response)
async def generate_einvoice_pdf(
    document: OutgoingInvoiceDocument,
    request: Request,
    budget_id: int = Query(..., gt=0),
    invoice_id: InvoiceId | None = None,
    db: Session = Depends(get_db),
    xml_format: Literal["zugferd", "xrechnung"] = Query("zugferd"),
):
    letterhead = await run_in_threadpool(check_preview_number, document, request, db, budget_id, invoice_id)
    if xml_format == "xrechnung":
        raise HTTPException(
            422,
            "XRechnung wird als XML ausgegeben. Bitte den XRechnung-XML-Download verwenden; für ein Hybrid-PDF ZUGFeRD wählen.",
        )
    result, _, pdf, report = await checked_document(document, "zugferd", letterhead)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote("Rechnung_" + document.rechnungsnummer + "_ZUGFeRD.pdf", safe=""),
            "X-PDF-Standard": "PDF/A-" + report.pdfa_flavour.upper(),
            "X-XML-Format": "ZUGFERD",
            "X-Invoice-Validation": report.status,
            "X-Content-SHA256": result["pdf_sha256"],
            "Cache-Control": "no-store",
        },
    )


# Persistence is separate from preview: files, data, workflow and budget entries
# commit atomically, after independent validation and a fresh permission check.
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import IntegrityError
from core.access import roles_for, FINANCE_ROLES
from core.financial_access import locked_financial_context
from core.generated_invoices import check_issuer, document_fields, invoice_record
from core.invoice_integrity import check_revision, require_editable
from core.audit import record_invoice_change
from core.security import valid_access_token
from api.invoices import (
    can_access_budget,
    create_invoice_record,
    validate_invoice_access,
    lock_budgets,
    update_budget_outgoing_amount,
)
from models.invoice import InvoiceItem, InvoiceStatus
from models.workflows import Workflows
from schema.invoice import Invoice as InvoiceResponse
from workflows.workflows import Workflow
from core import budget_distribution as distribution
from core.return_decisions import Replacement, replace_return
from schema.budget_distribution import DistributionLine


def check_preview_number(document, request, db, budget_id, invoice_id):
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    global_finance = bool(roles_for(claims) & FINANCE_ROLES)
    if not can_access_budget(db, budget_id, actor, global_finance):
        raise HTTPException(403, "Kein Zugriff auf das Budget.")
    invoice = validate_invoice_access(db, invoice_id, actor, global_finance) if invoice_id else None
    if invoice:
        require_editable(db, invoice, generated=True)
    require_number(db, document, actor, budget_id, invoice)
    from api.letterhead import active_letterhead
    letterhead = active_letterhead(db)
    db.rollback()
    return letterhead


class SaveDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: OutgoingInvoiceDocument
    replaces_return: Replacement | None = None
    format: Literal["zugferd", "xrechnung"]
    budget_id: int = Field(gt=0)
    issuer_revision: int = Field(ge=1)
    save_recipient: StrictBool = False
    include_additional_file: StrictBool = False
    notes: str | None = Field(None, max_length=5000)
    budget_distribution: list[DistributionLine] | None = Field(None, max_length=200)
    payment_days: PaymentDays | None = None
    custom_payment_terms: StrictBool | None = None
    manual_invoice_date: StrictBool = False
    manual_date_confirmed: StrictBool = False

    @model_validator(mode="after")
    def confirmed_manual_date(self):
        if self.manual_invoice_date and not self.manual_date_confirmed:
            raise ValueError("Ein manuelles Rechnungsdatum muss ausdrücklich bestätigt werden.")
        return self


@router.get("/invoice/{invoice_id}")
def read_document(
    invoice_id: InvoiceId,
    request: Request,
    db: Session = Depends(get_db),
    claims: dict = Depends(valid_access_token),
):
    _, claims, actor = locked_financial_context(db, request, "invoice.write")
    invoice = validate_invoice_access(
        db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES), review_read=True
    )
    if not invoice.is_outgoing:
        raise HTTPException(422, "Dies ist keine Ausgangsrechnung.")
    source = invoice.document_data or {}
    if (invoice.status == InvoiceStatus.OUT_DRAFT_CREATED or (invoice.return_review or {}).get('pending')) and source and invoice.customer_email:
        # A withdrawn, never-attempted delivery may have corrected a typo.
        source = {**source, 'kunde_email': invoice.customer_email}
    return {
        "document": {k: v for k, v in source.items() if k != "_artifacts"} or None,
        "format": invoice.document_format,
        "version": invoice.version,
        "budget_id": invoice.budget_id,
        "notes": invoice.notes,
        "budget_distribution": invoice.budget_distribution,
        "dispatch_data": invoice.dispatch_data,
    }


def prepare_save(value, request, db, invoice_id=None):
    config, claims, actor = locked_financial_context(db, request, "invoice.write")
    from core.outgoing_dispatch import scheduling_data
    scheduling_data(value, actor)
    global_finance = bool(roles_for(claims) & FINANCE_ROLES)
    check_issuer(config, value.document, value.issuer_revision)
    if not can_access_budget(db, value.budget_id, actor, global_finance):
        raise HTTPException(403, "Kein Zugriff auf das Budget.")
    if value.document.dokumenttyp != "380":
        raise HTTPException(
            422,
            "Die finanzielle Verbuchung von Gutschriften ist noch nicht freigegeben. Die technische Dokumentprüfung bleibt verfügbar.",
        )
    current = None
    if invoice_id and value.replaces_return:
        raise HTTPException(422, 'Die Ersatzrechnung muss neu erstellt werden.')
    if invoice_id:
        current = validate_invoice_access(db, invoice_id, actor, global_finance)
        check_revision(current, request.headers.get("if-match"))
        require_editable(db, current, generated=True)
        if not current.is_outgoing:
            raise HTTPException(422, "Dies ist keine Ausgangsrechnung.")
    require_number(db, value.document, actor, value.budget_id, current)
    from api.letterhead import active_letterhead
    letterhead = active_letterhead(db)
    db.rollback()  # no database locks while external document tools run
    return letterhead


async def save_document(value, request, db, invoice_id=None):
    # PostgreSQL locks can wait for another request's authentication transaction.
    # Never block the event loop while that other request needs it to proceed.
    letterhead = await run_in_threadpool(prepare_save, value, request, db, invoice_id)
    # Reuse only a matching, recently checked server-side preview. Hashes and
    # report evidence are verified again below; financial access is checked on
    # both sides of this call, even on a cache hit. A miss uses the full worker.
    result, xml, pdf, report = await checked_document(value.document, value.format, letterhead, reuse_preview=True)
    return await run_in_threadpool(persist_document, value, request, db, invoice_id, result, xml, pdf, report)


def persist_document(value, request, db, invoice_id, result, xml, pdf, report):
    config, claims, actor = locked_financial_context(db, request, "invoice.write")
    global_finance = bool(roles_for(claims) & FINANCE_ROLES)
    check_issuer(config, value.document, value.issuer_revision)
    fields = document_fields(value.document, value.format, report)
    fields["document_data"]["_artifacts"] = {
        key: result[key] for key in ["pdf_sha256", "xml_sha256"]
    }
    if result.get("letterhead"):
        fields["document_data"]["_artifacts"]["letterhead"] = result["letterhead"]
    record = invoice_record(value.document, value.budget_id, value.notes)
    from core.outgoing_dispatch import scheduling_data
    fields['dispatch_data'] = scheduling_data(value, actor)
    record.invoice_date = record.due_date = None
    record.budget_distribution = value.budget_distribution
    distribution.validate_sources(value.budget_distribution, distribution.document_lines(value.document))
    try:
        if invoice_id is None:
            allocation = require_number(db, value.document, actor, value.budget_id)
            invoice = create_invoice_record(
                db,
                record,
                actor,
                global_finance,
                file_blob=pdf,
                xml_blob=xml,
                document_fields=fields,
                treasury_creator="treasurer" in roles_for(claims),
            )
            allocation.invoice_id = invoice.id
            if value.replaces_return:
                replace_return(db, invoice, actor, claims, value.replaces_return)
        else:
            invoice = validate_invoice_access(
                db, invoice_id, actor, global_finance, for_update=True
            )
            require_editable(db, invoice, generated=True)
            require_number(db, value.document, actor, value.budget_id, invoice)
            check_revision(invoice, request.headers.get("if-match"))
            if not can_access_budget(db, value.budget_id, actor, global_finance):
                raise HTTPException(403, "Kein Zugriff auf das Budget.")
            old_budget, old_amount, old_currency = invoice.budget_id, invoice.amount, invoice.currency
            old_totals, old_distribution = distribution.amounts(invoice), invoice.budget_distribution
            budgets = lock_budgets(db, old_budget, value.budget_id, *old_totals, *distribution.target_budget_ids(record.budget_distribution))
            target = next((b for b in budgets if b.id == value.budget_id), None)
            if target is None or target.is_archived:
                raise HTTPException(409, "Das gewählte Budget ist nicht verfügbar.")
            for key, val in {
                **record.model_dump(exclude={"items", "budget_distribution"}),
                **fields,
                "file_blob": pdf,
                "xml_blob": xml,
            }.items():
                setattr(invoice, key, val)
            db.query(InvoiceItem).filter_by(invoice_id=invoice.id).delete(
                synchronize_session=False
            )
            db.flush()
            for item in record.items:
                db.add(InvoiceItem(invoice_id=invoice.id, **item.model_dump()))
            distribution.replace(db, invoice, record.budget_distribution, actor, global_finance, previous=old_totals)
            resubmitting = invoice.status == InvoiceStatus.OUT_DRAFT_CREATED
            if resubmitting:
                invoice.status = InvoiceStatus.PENDING
            if old_budget != invoice.budget_id or old_amount != invoice.amount or old_currency != invoice.currency or old_distribution != invoice.budget_distribution:
                db.query(Workflows).filter_by(invoice_id=invoice.id).delete(
                    synchronize_session=False
                )
                db.flush()
                # Editing someone else's invoice must not turn it into the
                # treasurer's own, approval-exempt invoice.
                Workflow(invoice, db).init(treasury_creator=invoice.creator_id == actor and "treasurer" in roles_for(claims))
            elif resubmitting:
                # Returning to draft discarded pending notices. Only a rebuilt
                # workflow queues its initial information steps in init().
                from processes.units import notify_units
                notify_units(db, invoice)
            if db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='LEAD_APPROVAL', completed=False).first():
                from workflows.notifications import notify_leadership
                notify_leadership(db, invoice, approval=True, actor_id=actor)
            record_invoice_change(db, invoice, actor, "invoice.regenerated")
        if value.save_recipient:
            remember_recipient(db, value.document, value.budget_id,
                               default_supplier_id=config.organization["issuer"].get("lieferant_id"))
        db.commit()
        db.refresh(invoice)
        return invoice
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Die Rechnungsnummer ist bereits vergeben oder die Daten wurden zwischenzeitlich geändert.",
        ) from None
    except Exception:
        db.rollback()
        raise


@router.post("/invoice", response_model=InvoiceResponse, status_code=201)
async def create(value: SaveDocument, request: Request, db: Session = Depends(get_db)):
    return await save_document(value, request, db)


@router.put("/invoice/{invoice_id}", response_model=InvoiceResponse)
async def replace(
    invoice_id: InvoiceId,
    value: SaveDocument,
    request: Request,
    db: Session = Depends(get_db),
):
    return await save_document(value, request, db, invoice_id)
