"""Prepare a read-only cancellation, then atomically stop and optionally mail it."""
from uuid import uuid4
from datetime import timezone
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from core.invoice_ids import InvoiceId
from core.access import FINANCE_ROLES, roles_for
from core.browser_sessions import utcnow
from core.financial_access import locked_financial_context
from core.generated_invoices import document_fields, safe_number
from core.invoice_document import InvoiceDocument
from core.invoice_integrity import check_revision
from core.outgoing import reserve_number
from core.outgoing_cancellation import (confirmed_original, default_mail, finish, options,
    require_cancellable, require_intact, reversal_document)
from core.security import get_accessible_invoice, require_permission, valid_access_token
from database import get_db
from models.invoice import Invoice
from models.outgoing_cancellation import OutgoingCancellation
from models.user import User
from schema.workflows import CancelWorkflowRequest, CancellationDraftRequest

router = APIRouter(prefix='/workflows', tags=['workflows'],
    dependencies=[Depends(require_permission('invoice.read'))])


def context(db, request, invoice_id, expected_version):
    from api.invoices import validate_invoice_access
    config, claims, actor = locked_financial_context(db, request, 'invoice.read')
    invoice = validate_invoice_access(db, invoice_id, actor, bool(roles_for(claims) & FINANCE_ROLES), for_update=True)
    check_revision(invoice, str(expected_version))
    require_cancellable(db, invoice, actor)
    return config, invoice, actor


@router.get('/invoice/{invoice_id}/cancel-options')
def cancel_options(invoice: Invoice = Depends(get_accessible_invoice), db: Session = Depends(get_db),
                   claims: dict = Depends(valid_access_token)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    return options(db, invoice, actor)


def prepare_draft(db, request, invoice_id, expected_version):
    config, invoice, actor = context(db, request, invoice_id, expected_version)
    from core.invoice_balance import has_partial_credit
    if has_partial_credit(db, invoice):
        raise HTTPException(409, 'Nach einer Teilgutschrift ist der interne Workflow-Abbruch verfügbar.')
    if not confirmed_original(db, invoice):
        raise HTTPException(409, 'Eine Stornorechnung ist erst nach bestätigtem Versand der Originalrechnung möglich.')
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if not cancellation or cancellation.original_version != invoice.version:
        issued = utcnow().replace(tzinfo=timezone.utc).astimezone(ZoneInfo('Europe/Berlin')).date()
        allocation = reserve_number(db, config, actor, invoice.budget_id, issued, str(uuid4()))
        document = reversal_document(invoice, allocation.number, issued)
        if cancellation is None:
            cancellation = OutgoingCancellation(invoice_id=invoice.id, created_at=utcnow())
            db.add(cancellation)
        cancellation.original_version = invoice.version
        cancellation.number_key, cancellation.invoice_number = allocation.key, allocation.number
        cancellation.document_format = invoice.document_format
        cancellation.document_data = document.model_dump(mode='json')
        cancellation.file_blob = cancellation.xml_blob = cancellation.validation_report = None
    document = InvoiceDocument.model_validate({k: v for k, v in cancellation.document_data.items() if k != '_artifacts'})
    ready = bool(cancellation.file_blob and cancellation.xml_blob)
    number, format_ = cancellation.invoice_number, cancellation.document_format
    db.commit()  # no database locks while independent document tools run
    return document, format_, number, ready


def draft_response(invoice, cancellation):
    data = {k:v for k,v in cancellation.document_data.items() if k != '_artifacts'}
    document = InvoiceDocument.model_validate(data)
    from core.invoice_attachments import attachment_options, additional_file
    return {**default_mail(invoice, cancellation), 'recipient':invoice.customer_email or document.kunde_email,
        **attachment_options([cancellation], additional_file(invoice)),
        'file_name': cancellation.file_name, 'xml_name': cancellation.xml_name,
        'cancellation_number':cancellation.invoice_number, 'original_invoice_number':invoice.invoice_number,
        'expected_invoice_version':invoice.version, 'document':data,
        'totals':dict(net=str(document.net), gross=str(document.gross)),
        'format':cancellation.document_format, 'validation_report':cancellation.validation_report}


def persist_draft(db, request, invoice_id, expected_version, number, document, generated):
    _, invoice, _ = context(db, request, invoice_id, expected_version)
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if not cancellation or cancellation.original_version != invoice.version or cancellation.invoice_number != number:
        raise HTTPException(409, 'Der Vorgang wurde inzwischen geändert. Bitte neu laden.')
    if generated is not None and not (cancellation.file_blob and cancellation.xml_blob):
        result, xml, pdf, report = generated
        fields = document_fields(document, cancellation.document_format, report)
        fields['document_data']['_artifacts'] = {key:result[key] for key in ['pdf_sha256', 'xml_sha256']}
        for key in ('document_data', 'validation_report'):
            setattr(cancellation, key, fields[key])
        cancellation.file_blob, cancellation.xml_blob = pdf, xml
        suffix = safe_number(number)
        cancellation.file_name, cancellation.xml_name = f'Stornorechnung_{suffix}.pdf', f'Stornorechnung_{suffix}.xml'
    require_intact(cancellation)
    response = draft_response(invoice, cancellation)
    db.commit()
    return response


@router.post('/invoice/{invoice_id}/cancellation-draft')
async def cancellation_draft(invoice_id: InvoiceId, value: CancellationDraftRequest, request: Request, db: Session = Depends(get_db)):
    document, format_, number, ready = await run_in_threadpool(prepare_draft, db, request, invoice_id, value.expected_invoice_version)
    generated = None
    if not ready:
        from api.e_invoices_outgoing import checked_document
        generated = await checked_document(document, format_)
    return await run_in_threadpool(persist_draft, db, request, invoice_id, value.expected_invoice_version, number, document, generated)


@router.post('/invoice/{invoice_id}/cancel')
def cancel_workflow(invoice_id: InvoiceId, value: CancelWorkflowRequest, request: Request, db: Session = Depends(get_db)):
    _, invoice, actor = context(db, request, invoice_id, value.expected_invoice_version)
    return finish(db, invoice, actor, value)


@router.get('/invoice/{invoice_id}/cancellation-document/{kind}')
def cancellation_document(kind: Literal['pdf', 'xml'], invoice: Invoice = Depends(get_accessible_invoice), db: Session = Depends(get_db)):
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if (not cancellation or (cancellation.completed_at and cancellation.mode != 'storno')
            or (not cancellation.completed_at and cancellation.original_version != invoice.version)):
        raise HTTPException(404, 'Keine Stornorechnung für diese Belegversion vorhanden.')
    require_intact(cancellation)
    blob = cancellation.file_blob if kind == 'pdf' else cancellation.xml_blob
    name = cancellation.file_name if kind == 'pdf' else cancellation.xml_name
    return Response(blob, media_type='application/pdf' if kind == 'pdf' else 'application/xml',
        headers={'Content-Disposition':f'inline; filename="{name}"', 'Cache-Control':'no-store'})
