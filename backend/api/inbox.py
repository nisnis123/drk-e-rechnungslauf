"""Permission-scoped incoming documents and explicit secretariat review."""
from hashlib import sha256
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, case, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from core.invoice_ids import InvoiceId
from core import invoice_duplicates
from core.invoice_routing import can_route, require_route, targets, target
from api.invoices import create_invoice_record
from core.access import FINANCE_ROLES, finance_org_ids, roles_for, responsible_org_ids
from core.budget_distribution import source_lines, validate_sources
from core.mailbox_actions import complete_message, enqueue, action_info
from core.browser_sessions import utcnow
from core.mailbox_rules import (ReferenceRequest, RuleInput, RulePreview, preview_rule, reserve_reference,
                                rule_conflict, rule_values, validate_reference)
from core.provisioning import security_event
from core.security import valid_access_token, require_permission
from core.financial_access import locked_financial_context
from core.incoming_documents import check_incoming
from core.invoice_discounts import ManualTerms
from database import get_db
from models.budget import Budget
from models.mailbox import InboxBuyerReference, InboxDocument, InboxMessage, InboxRule, InboxMailboxAction
from models.invoice import Invoice
from models.user import User
from schema.invoice import InvoiceCreate
from core.mailbox_cases import (message_documents, members, require_resolved, require_bundle_open,
                                require_source_choice, kind, match, same_xml_copy)

router = APIRouter(prefix="/inbox", tags=["Posteingang"],
                   dependencies=[Depends(require_permission("invoice.read"))])


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class Assignment(Mutation):
    reason: str = Field(min_length=5, max_length=500)
    budget_id: int | None = Field(ge=1)


class Ignore(Mutation):
    reason: str = Field(min_length=5, max_length=500)


class Clarification(Mutation):
    reason: str = Field(min_length=10, max_length=1000)


class Disposition(Ignore):
    kind: Literal["irrelevant", "spam", "fraud"]


class Conversion(Mutation):
    manual_discount: ManualTerms | None = None
    duplicate_decision: invoice_duplicates.Decision | None = None
    is_supplier_credit: StrictBool = False
    invoice: InvoiceCreate
    reviewed: bool = False
    review_reason: str | None = Field(None, max_length=2000)


def secretariat(token):
    if "secretary" not in roles_for(token):
        raise HTTPException(403, "Diese Funktion ist dem Sekretariat vorbehalten.")


def actor(db, token):
    return User.get_internal_id_by_keycloak_id(db, token["sub"])


def documents(db, token, *, read_escalations=False):
    query = db.query(InboxDocument)
    if "secretary" not in roles_for(token):
        # Once converted, the invoice's current budget governs all originals.
        query = query.outerjoin(Invoice, Invoice.id == InboxDocument.invoice_id).outerjoin(
            Budget, Budget.id == case((Invoice.id.isnot(None), Invoice.budget_id), else_=InboxDocument.budget_id))
        scope = Budget.org_unit_id.in_(finance_org_ids(db, token))
        if read_escalations:
            from core.inbox_reminders import escalated_document_ids
            scope = or_(scope, InboxDocument.id.in_(escalated_document_ids(db, actor(db, token))))
        query = query.filter(scope)
    return query


def document(db, token, document_id, version=None, *, read_escalations=False):
    query = documents(db, token, read_escalations=read_escalations).filter(InboxDocument.id == document_id)
    if version is not None:
        query = query.populate_existing().with_for_update(of=InboxDocument)
    row = query.first()
    if row is None:
        raise HTTPException(404, "Dokument nicht gefunden.")
    if version is not None and row.version != version:
        raise HTTPException(409, "Das Dokument wurde inzwischen bearbeitet. Bitte neu laden.")
    return row


def info(db, token, row, *, duplicates=None, budgets=None, routing_org_ids=None, siblings=None, finance_ids=None):
    # Do not return the outer subject/body: one email can contain documents for
    # several organizational units with unrelated access permissions.
    # Only disclose duplicates the requesting user can read.
    siblings = siblings if siblings is not None else message_documents(db, row.message_id)
    bundle_ids = {r.id for r in members(siblings, row)}
    same_files = sum(r.sha256 == row.sha256 and r.status != "ignored" for r in members(siblings, row))
    duplicate_count = (max(0, duplicates.get(row.sha256, 0) - same_files) if duplicates is not None else
                       documents(db, token).filter(InboxDocument.sha256 == row.sha256, InboxDocument.status != "ignored",
                                                   InboxDocument.id.notin_(bundle_ids)).count())
    budget = (budgets.get(row.budget_id) if budgets is not None else
              db.get(Budget, row.budget_id) if row.budget_id else None)
    can_reassign = (can_route(db, token, row.budget_id) if routing_org_ids is None else
                    bool(roles_for(token) & {"secretary", "treasurer"}) or
                    bool(budget and budget.org_unit_id in routing_org_ids))
    from core.mailbox_cases import unresolved
    request = (row.extracted or {}).get('duplicate_request')
    finance = bool(roles_for(token) & FINANCE_ROLES)
    return {"id": row.id, "filename": row.filename, "media_type": row.media_type, "status": row.status,
            "duplicate_request": ({"pending": True, "can_resolve": finance,
                "reason": request['reason'] if finance else None, "at": request['at'],
                "actor": request['actor']} if request and row.status in {"new", "assigned"} else None),
            "error_code": row.error_code, "budget_id": row.budget_id, "budget_name": budget.name if budget else None, "invoice_id": row.invoice_id,
            "version": row.version, "created_at": row.created_at, "sha256": row.sha256,
            "buyer_reference": (row.extracted or {}).get("buyer_reference"), "duplicate_count": duplicate_count,
            "rule_conflict": bool((row.extracted or {}).get("rule_conflict") and row.status == "new"),
            "validation_report": (row.extracted or {}).get("validation_report"),
            "validation_error": (row.extracted or {}).get("validation_error"),
            "incoming_cancellation_id": (row.extracted or {}).get('incoming_cancellation_id'),
            "can_reassign": row.status in {"new", "assigned"} and not row.error_code and can_reassign,
            "read_only": not ("secretary" in roles_for(token) or
                              bool(budget and budget.org_unit_id in
                                   (finance_ids if finance_ids is not None else finance_org_ids(db, token)))),
            "ai_assignment": (row.extracted or {}).get("ai_assignment"),
            "last_assignment": (row.extracted or {}).get("last_assignment"),
            "related_to": row.related_to, "source_kind": kind(row),
            "original_count": len(members(siblings, row)), "needs_attachment_review": bool(unresolved(siblings)),
            "message_id": row.message_id if "secretary" in roles_for(token) else None}


def require_mail_text(db, token, budget_id):
    if roles_for(token) & {"secretary", "treasurer"}:
        return
    budget = db.get(Budget, budget_id) if budget_id else None
    if not budget or budget.org_unit_id not in responsible_org_ids(db, actor(db, token)):
        raise HTTPException(403, "Der Mailtext ist nur für zuständige Budgetverantwortliche, Kasse und Sekretariat sichtbar.")


def message_text(db, message_id):
    row = db.get(InboxMessage, message_id)
    # Deliberately exclude attachment lists, original download and remote IDs.
    return {"subject": row.subject, "sender": row.sender, "preview_text": row.preview_text,
            "imported_at": row.imported_at}


@router.get("/documents/{document_id}/message-text")
def document_message_text(document_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    row = db.get(InboxDocument, document_id)
    if row is None:
        raise HTTPException(404, "Dokument nicht gefunden.")
    invoice = db.get(Invoice, row.invoice_id) if row.invoice_id else None
    require_mail_text(db, token, invoice.budget_id if invoice else row.budget_id)
    return message_text(db, row.message_id)


@router.get("/invoices/{invoice_id}/message-text")
def invoice_message_text(invoice_id: InvoiceId, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, "Rechnung nicht gefunden.")
    require_mail_text(db, token, invoice.budget_id)
    row = db.query(InboxDocument).filter_by(invoice_id=invoice_id).first()
    return message_text(db, row.message_id) if row else None


def inbox_entries(visible, state):
    query = visible.filter(InboxDocument.related_to.is_(None))
    if state != "all":
        query = query.filter(InboxDocument.status.notin_(["converted", "ignored"]))
    if state == "unassigned":
        query = query.filter(InboxDocument.budget_id.is_(None))
    return query


def open_mail_count(db, token):
    visible = documents(db, token, read_escalations=True)
    return inbox_entries(visible, "open").with_entities(func.count(func.distinct(InboxDocument.message_id))).scalar()


@router.get("/documents")
def list_documents(state: Literal["open", "unassigned", "all"] = "open", skip: int = Query(0, ge=0),
                   limit: int = Query(25, ge=1, le=100), db: Session = Depends(get_db),
                   token=Depends(valid_access_token), document_id: str | None = Query(None, max_length=36),
                   group_by_mail: bool = False):
    visible = documents(db, token, read_escalations=True)
    query = inbox_entries(visible, state)
    if document_id:
        linked = visible.with_entities(InboxDocument.related_to).filter(InboxDocument.id == document_id).first()
        query = query.filter(InboxDocument.id == (linked.related_to if linked and linked.related_to else document_id))
    if group_by_mail:
        mail_query = query.with_entities(InboxDocument.message_id, func.min(InboxDocument.created_at).label('first_at')).group_by(InboxDocument.message_id)
        total = mail_query.count()
        mail_ids = [r.message_id for r in mail_query.order_by(func.min(InboxDocument.created_at), InboxDocument.message_id).offset(skip).limit(limit)]
        rows = query.filter(InboxDocument.message_id.in_(mail_ids)).options(defer(InboxDocument.content)).order_by(InboxDocument.created_at, InboxDocument.id).all()
    else:
        total = query.count()
        rows = query.options(defer(InboxDocument.content)).order_by(InboxDocument.created_at, InboxDocument.id).offset(skip).limit(limit).all()
    # Scope duplicates to the same authorized query, including other pages and
    # statuses. Resolve display data once per request, never cache permissions.
    duplicates = dict(visible.with_entities(InboxDocument.sha256, func.count(InboxDocument.id)).filter(
        InboxDocument.status != "ignored", InboxDocument.sha256.in_({row.sha256 for row in rows})).group_by(InboxDocument.sha256).all()) if rows else {}
    budgets = {budget.id: budget for budget in db.query(Budget).filter(
        Budget.id.in_({row.budget_id for row in rows if row.budget_id})).all()} if rows else {}
    routing_org_ids = (set() if roles_for(token) & {"secretary", "treasurer"} or not rows else
                       responsible_org_ids(db, actor(db, token)))
    finance_ids = set(finance_org_ids(db, token)) if rows else set()
    siblings = {}
    if rows:
        for item in db.query(InboxDocument).options(defer(InboxDocument.content)).filter(
                InboxDocument.message_id.in_({r.message_id for r in rows})).all():
            siblings.setdefault(item.message_id, []).append(item)
    items = [info(db, token, row, duplicates=duplicates, budgets=budgets,
                  routing_org_ids=routing_org_ids, siblings=siblings[row.message_id], finance_ids=finance_ids) for row in rows]
    groups = []
    if group_by_mail:
        # Group only visible documents. Never expose other departments' files,
        # attachment counts, subjects or senders through a message grouping.
        from core.org_memberships import assignments_for
        direct = {a.org_unit_id for a in assignments_for(db, actor(db, token)) if a.responsible}
        messages_by_id = {m.id: m for m in db.query(InboxMessage).options(defer(InboxMessage.raw_message), defer(InboxMessage.preview_text)).filter(InboxMessage.id.in_(mail_ids))}
        for mail_id in mail_ids:
            visible_rows = [(r, item) for r, item in zip(rows, items) if r.message_id == mail_id]
            can_text = bool(roles_for(token) & {'secretary', 'treasurer'}) or any(
                budgets.get(r.budget_id) and budgets[r.budget_id].org_unit_id in direct for r, _ in visible_rows)
            mail = messages_by_id[mail_id]
            groups.append({'id': mail_id, 'subject': mail.subject if can_text else None,
                           'sender': mail.sender if can_text else None, 'imported_at': mail.imported_at,
                           'items': [item for _, item in visible_rows]})
    if rows:
        senders = dict(db.query(InboxMessage.id, InboxMessage.sender).filter(InboxMessage.id.in_(siblings.keys())).all())
        sources = {r.id: invoice_duplicates.mail_source(r, senders.get(r.message_id)) for r in rows if not r.error_code and r.status != 'ignored'}
        reports = invoice_duplicates.reports(db, token, sources)
        other = invoice_duplicates.inbox_matches(visible, sources, {r.id: r.related_to or r.id for r in rows})
        for item, row in zip(items, rows):
            item['duplicate_check'] = reports.get(row.id)
            data = sources.get(row.id, {})
            item['comparison'] = {k: data.get(k) for k in ('invoice_number', 'supplier_name', 'invoice_date', 'amount', 'currency', 'order')}
            item['comparison']['lines'] = len(data.get('lines', []))
            item['duplicate_documents'] = other.get(row.id, [])
    requests = []
    if group_by_mail and roles_for(token) & FINANCE_ROLES:
        requests = [dict(id=i, invoice_number=n) for i, n in db.query(Invoice.id, Invoice.invoice_number).filter(
            Invoice.is_archived.is_(False), Invoice.duplicate_review['kind'].as_string() == 'request').order_by(Invoice.created_at)]
        requests.extend(dict(document_id=i, filename=name) for i, name in inbox_entries(visible, 'open').filter(
            InboxDocument.extracted['duplicate_request']['at'].as_string().is_not(None)).with_entities(
                InboxDocument.id, InboxDocument.filename).order_by(InboxDocument.created_at))
    return {"total": total, "items": items, 'groups': groups, "can_manage": "secretary" in roles_for(token),
            "duplicate_requests": requests}


@router.get("/documents/{document_id}/file")
def download(document_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    row = document(db, token, document_id, read_escalations=True)
    if row.error_code:
        raise HTTPException(409, "Dieser Anhang wurde ausgesondert und wird nicht direkt geöffnet. Das Sekretariat kann die Originalnachricht prüfen.")
    return Response(row.content, media_type=row.media_type,
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(row.filename, safe=""),
                 "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})


@router.get("/documents/{document_id}/details")
def document_details(document_id: str, version: int = Query(..., ge=1),
                     db: Session = Depends(get_db), token=Depends(valid_access_token)):
    """Read the imported source data without requiring an active intake process.

    Keep decimal strings unchanged; the schema's float coercion would lose
    source precision. Do not return MIME data or siblings from the same mail.
    """
    row = (documents(db, token, read_escalations=True).options(defer(InboxDocument.content))
           .filter(InboxDocument.id == document_id).first())
    if row is None:
        raise HTTPException(404, "Dokument nicht gefunden.")
    if row.version != version:
        raise HTTPException(409, "Das Dokument wurde inzwischen bearbeitet. Bitte den Posteingang neu laden.")
    if row.error_code:
        raise HTTPException(409, "Dieser Anhang wurde ausgesondert. Das Sekretariat kann die Originalnachricht prüfen.")
    extracted = row.extracted or {}
    return {"id": row.id, "version": row.version, "filename": row.filename, "media_type": row.media_type,
            "metadata": extracted.get("metadata") or {},
            "validation_report": extracted.get("validation_report"),
            "validation_error": extracted.get("validation_error")}


@router.get("/documents/{document_id}/assignment-targets")
def assignment_targets(document_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    row = document(db, token, document_id)
    require_route(db, token, row.budget_id)
    return {"items": targets(db)}


@router.put("/documents/{document_id}/assignment")
def assign(document_id: str, value: Assignment, request: Request, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    _, token, user_id = locked_financial_context(db, request, "invoice.write")
    row = document(db, token, document_id, value.version)
    require_route(db, token, row.budget_id)
    if row.status not in {"new", "assigned"} or row.error_code:
        raise HTTPException(409, "Nur ungeprüfte, zulässige Dokumente können zugeordnet werden.")
    if len(value.reason.strip()) < 5:
        raise HTTPException(422, "Bitte die Korrektur begründen.")
    target(db, value.budget_id)
    change = {"from_budget_id": row.budget_id, "to_budget_id": value.budget_id,
              "reason": value.reason.strip(), "actor_id": user_id, "at": utcnow().isoformat()}
    for item in members(message_documents(db, row.message_id, locked=True), row):
        item.budget_id, item.assignment_rule_id = value.budget_id, None
        item.status, item.version, item.modified_at = "assigned" if value.budget_id else "new", item.version + 1, utcnow()
        item.extracted = {**(item.extracted or {}), "last_assignment": change}
    security_event(db, "inbox.assigned", actor_id=user_id, target_id=row.id, details=change)
    db.commit()
    return {"id": row.id, "version": row.version}


@router.get("/unassigned-invoices")
def unassigned_invoices(skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                        db: Session = Depends(get_db), token=Depends(valid_access_token)):
    secretariat(token)
    from models.invoice import Invoice
    query = db.query(Invoice.id, Invoice.invoice_number, Invoice.supplier_name, Invoice.created_at).filter(
        Invoice.budget_id.is_(None), Invoice.is_outgoing.is_(False), Invoice.is_archived.is_(False))
    return {"total": query.count(), "items": [{"id": r.id, "invoice_number": r.invoice_number,
        "supplier_name": r.supplier_name} for r in query.order_by(Invoice.created_at, Invoice.id).offset(skip).limit(limit)]}


@router.post("/documents/{document_id}/ignore")
def ignore(document_id: str, value: Ignore, request: Request, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    _, token, _ = locked_financial_context(db, request, "inbox.manage")
    secretariat(token)
    row = document(db, token, document_id, value.version)
    if row.status in {"converted", "ignored"} or not value.reason.strip():
        raise HTTPException(409, "Das Dokument ist bereits abgeschlossen oder die Begründung fehlt.")
    for item in members(message_documents(db, row.message_id, locked=True), row):
        item.status, item.version, item.modified_at = "ignored", item.version + 1, utcnow()
    security_event(db, "inbox.ignored", actor_id=actor(db, token), target_id=row.id, details={"reason": value.reason.strip()})
    complete_message(db, row.message_id)
    db.commit()
    return info(db, token, row)


@router.post("/documents/{document_id}/duplicate-request")
def request_clarification(document_id: str, value: Clarification, request: Request, db: Session = Depends(get_db)):
    """Keep the original in the inbox for finance, including manually identified scans."""
    from core.audit_display import actor_label
    _, token, user_id = locked_financial_context(db, request, 'invoice.write')
    row = document(db, token, document_id, value.version)
    rows = message_documents(db, row.message_id, locked=True)
    group = require_bundle_open(rows, row)
    if row.error_code or any((item.extracted or {}).get('duplicate_request') for item in group):
        raise HTTPException(409, 'Bitte den Posteingang neu laden und die offene Klärung prüfen.')
    if len(value.reason.strip()) < 10:
        raise HTTPException(422, 'Bitte die Rückfrage mit mindestens zehn Zeichen begründen.')
    now = utcnow()
    note = dict(actor=actor_label(db, user_id), at=now.isoformat(), reason=value.reason.strip())
    for item in group:
        item.extracted = {**(item.extracted or {}), 'duplicate_request': note}
        item.version, item.modified_at = item.version + 1, now
    security_event(db, 'inbox.duplicate_requested', actor_id=user_id, target_id=row.id)
    db.commit()
    return {'requested': True}


@router.post("/documents/{document_id}/invoice", status_code=201)
async def convert(document_id: str, value: Conversion, request: Request,
                  db: Session = Depends(get_db), token=Depends(valid_access_token)):
    content, filename, digest = await run_in_threadpool(prepare_conversion, document_id, value, request, db)
    from core.incoming_check_cache import read
    cached = await run_in_threadpool(read, db, document_id, content, filename)
    checked = cached or await check_incoming(content, filename)
    return await run_in_threadpool(persist_conversion, document_id, value, request, db, content, digest, checked)


def prepare_conversion(document_id, value, request, db):
    _, token, user_id = locked_financial_context(db, request, "invoice.write")
    row = document(db, token, document_id, value.version)
    rows = message_documents(db, row.message_id, locked=True)
    require_resolved(rows)
    require_bundle_open(rows, row)
    require_source_choice(db, token, row)
    if row.status not in {"new", "assigned"} or row.error_code or value.invoice.is_outgoing:
        raise HTTPException(409, "Dieses Dokument kann nicht als Eingangsrechnung übernommen werden.")
    if not value.reviewed:
        raise HTTPException(422, "Bitte die Prüfung am Original bestätigen.")
    if not value.invoice.budget_id or (row.budget_id and value.invoice.budget_id != row.budget_id):
        raise HTTPException(422, "Bitte zuerst das richtige Budget zuordnen.")
    content, filename, digest = row.content, row.filename, row.sha256
    db.rollback()
    return content, filename, digest


def persist_conversion(document_id, value, request, db, content, digest, checked):
    record, files = checked.reviewed_submission(value)
    _, token, user_id = locked_financial_context(db, request, "invoice.write")
    row = document(db, token, document_id, value.version)
    rows = message_documents(db, row.message_id, locked=True)
    require_resolved(rows)
    group = require_bundle_open(rows, row)
    require_source_choice(db, token, row)
    if any((item.extracted or {}).get('duplicate_request') for item in group) and not roles_for(token) & FINANCE_ROLES:
        raise HTTPException(409, 'Die Klärung durch Sekretariat oder Kasse steht noch aus.')
    if (row.status not in {"new", "assigned"} or row.error_code or row.sha256 != digest
            or row.content != content or (row.budget_id and row.budget_id != record.budget_id)):
        raise HTTPException(409, "Das Dokument oder seine Zuordnung wurde inzwischen geändert. Bitte neu laden.")
    if checked.structured and record.budget_distribution:
        validate_sources(record.budget_distribution, source_lines(checked.metadata))
    row.extracted = {**(row.extracted or {}), "metadata": checked.metadata,
                     "validation_report": checked.report, "validation_error": None}
    copies = [item for item in group if (item.extracted or {}).get('xml_copy')]
    if copies and (not checked.xml or sha256(checked.xml).hexdigest() not in (row.extracted.get('original_hashes') or [])
                   or any(not same_xml_copy(row, item) or sha256(item.content).hexdigest() != item.sha256 for item in copies)):
        raise HTTPException(409, 'Die XML-Beilage stimmt nicht mehr mit dem geprüften Original überein.')
    if any(item.id != row.id and (item.extracted or {}).get('case_role') != 'supporting'
           and not match(row, item) for item in group):
        raise HTTPException(409, 'Die erneute Prüfung bestätigt die Übereinstimmung der Originale nicht mehr. Bitte den Vorgang fachlich klären.')
    try:
        files['document_fields']['document_data']['mailbox_source_id'] = row.id
        sender = db.query(InboxMessage.sender).filter_by(id=row.message_id).scalar()
        files['document_fields']['duplicate_review'] = invoice_duplicates.intake(
            db, token, user_id, invoice_duplicates.from_intake(record, files, sender=sender), value.duplicate_decision)
        invoice = create_invoice_record(db, record, user_id, bool(roles_for(token) & {"secretary", "treasurer"}), **files)
        for item in group:
            item.invoice_id, item.budget_id = invoice.id, invoice.budget_id
            item.status, item.version, item.modified_at = "converted", item.version + 1, utcnow()
        security_event(db, "inbox.invoice_created", actor_id=user_id, target_id=row.id,
                       details={"invoice_id": invoice.id, "sha256": row.sha256})
        complete_message(db, row.message_id)
        db.commit()
        return {"invoice_id": invoice.id, "document": info(db, token, row)}
    except IntegrityError as exc:
        db.rollback()
        from core.invoice_identity import incoming_conflict
        raise incoming_conflict(exc) from None


@router.post("/documents/{document_id}/preview")
async def preview(document_id: str, value: Mutation, request: Request,
                  db: Session = Depends(get_db), token=Depends(valid_access_token)):
    content, filename = await run_in_threadpool(prepare_preview, document_id, value, request, db)
    from core.incoming_check_cache import read
    cached = await run_in_threadpool(read, db, document_id, content, filename)
    checked = cached or await check_incoming(content, filename)
    return await run_in_threadpool(finish_preview, document_id, value, request, db, checked)


def prepare_preview(document_id, value, request, db):
    _, token, _ = locked_financial_context(db, request, "invoice.write")
    row = document(db, token, document_id, value.version)
    if row.error_code or row.status not in {"new", "assigned"}:
        raise HTTPException(409, "Dieses Dokument kann nicht übernommen werden.")
    content, filename = row.content, row.filename
    db.rollback()
    return content, filename


def finish_preview(document_id, value, request, db, checked):
    _, token, _ = locked_financial_context(db, request, "invoice.write")
    # No data is returned if access/version changed during the slow check.
    row = document(db, token, document_id, value.version)
    if row.content != checked.original:
        raise HTTPException(409, 'Das Original wurde geändert. Bitte neu laden.')
    from core.incoming_check_cache import pack, unpack
    if unpack(row.check_cache, row.content, row.filename) is None:
        row.check_cache = pack(checked)
    if checked.pdf_hints:
        row.extracted = {**(row.extracted or {}), 'pdf_hints': checked.pdf_hints}
    db.commit()
    return checked.preview()


@router.get("/messages")
def messages(skip: int = Query(0, ge=0), state: Literal["open", "all"] = "open",
             db: Session = Depends(get_db), token=Depends(valid_access_token)):
    secretariat(token)
    query = db.query(InboxMessage).filter(InboxMessage.status != "delivery_failure")
    if state == "open":
        query = query.filter(InboxMessage.status.notin_(["processed", "irrelevant", "spam", "fraud"]))
    rows = query.options(defer(InboxMessage.raw_message), defer(InboxMessage.preview_text)).order_by(
        InboxMessage.imported_at.desc(), InboxMessage.id).offset(skip).limit(25).all()
    return {"total": query.count(),
        "pending_actions": db.query(InboxMailboxAction).filter(InboxMailboxAction.state.in_(["queued", "running"])).count(),
        "failed_actions": db.query(InboxMailboxAction).filter_by(state="failed").count(), "items": [
        {"id": row.id, "subject": row.subject, "sender": row.sender, "status": row.status,
         "error_code": row.error_code, "imported_at": row.imported_at,
         "mailbox_action": action_info(db, row)} for row in rows]}


@router.get("/messages/{message_id}")
def message(message_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    secretariat(token)
    row = db.query(InboxMessage).options(defer(InboxMessage.raw_message)).filter_by(id=message_id).first()
    if not row:
        raise HTTPException(404, "Nachricht nicht gefunden.")
    return {"id": row.id, "subject": row.subject, "sender": row.sender, "preview_text": row.preview_text,
            "status": row.status, "error_code": row.error_code, "raw_sha256": row.raw_sha256,
            "version": row.version, "disposition_reason": row.disposition_reason,
            "mailbox_action": action_info(db, row),
            "can_dispose": row.status not in {"parsing", "delivery_failure", "processed", "irrelevant", "spam", "fraud"}
                and not db.query(InboxDocument.id).filter_by(message_id=row.id, status="converted").first(),
            "documents": [info(db, token, doc) for doc in db.query(InboxDocument).options(defer(InboxDocument.content)).filter_by(message_id=row.id)]}


@router.post("/messages/{message_id}/disposition")
def dispose_message(message_id: str, value: Disposition, request: Request,
                    db: Session = Depends(get_db), token=Depends(valid_access_token)):
    _, token, user_id = locked_financial_context(db, request, "inbox.manage")
    secretariat(token)
    row = db.query(InboxMessage).filter_by(id=message_id).with_for_update().first()
    if row is None:
        raise HTTPException(404, "Nachricht nicht gefunden.")
    if row.version != value.version or row.status in {"parsing", "delivery_failure", "processed", "irrelevant", "spam", "fraud"}:
        raise HTTPException(409, "Die Nachricht wurde inzwischen bearbeitet. Bitte neu laden.")
    if len(value.reason.strip()) < 5:
        raise HTTPException(422, "Bitte die Entscheidung begründen.")
    docs = db.query(InboxDocument).filter_by(message_id=row.id).order_by(InboxDocument.id).with_for_update().all()
    if any(doc.invoice_id or doc.status == "converted" for doc in docs):
        raise HTTPException(409, "Aus dieser Mail wurde bereits eine Rechnung erfasst. Bitte diese im Rechnungsprozess klären.")
    for doc in docs:
        doc.status, doc.version, doc.modified_at = "ignored", doc.version + 1, utcnow()
    row.status, row.disposition_reason, row.version = value.kind, value.reason.strip(), row.version + 1
    if value.kind in {"spam", "fraud"}:
        enqueue(db, row, "Spam")
    security_event(db, "inbox.message_disposed", actor_id=user_id, target_id=row.id,
                   details={"kind": value.kind, "reason": value.reason.strip(), "documents": len(docs)})
    db.commit()
    return {"id": row.id, "version": row.version}


@router.post("/messages/{message_id}/retry-move")
def retry_move(message_id: str, value: Mutation, request: Request,
               db: Session = Depends(get_db), token=Depends(valid_access_token)):
    _, token, user_id = locked_financial_context(db, request, "inbox.manage")
    secretariat(token)
    message = db.query(InboxMessage).filter_by(id=message_id).with_for_update().first()
    action = db.query(InboxMailboxAction).filter_by(message_id=message_id).with_for_update().first()
    if not message or not action:
        raise HTTPException(404, "Postfachaktion nicht gefunden.")
    if message.version != value.version or action.state != "failed":
        raise HTTPException(409, "Die Postfachaktion wurde inzwischen geändert. Bitte neu laden.")
    action.state, action.attempts, action.next_attempt_at, action.error_code = "queued", 0, None, None
    message.version += 1
    security_event(db, "inbox.move_retried", actor_id=user_id, target_id=message_id)
    db.commit()
    return {"id": message_id, "version": message.version}


@router.get("/messages/{message_id}/original")
def original(message_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    secretariat(token)
    row = db.get(InboxMessage, message_id)
    if not row or row.raw_message is None:
        raise HTTPException(404, "Keine gespeicherte Originalnachricht vorhanden.")
    return Response(row.raw_message, media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="original.eml"', "Content-Security-Policy": "sandbox"})


def rule_scope(db, token):
    if roles_for(token) & FINANCE_ROLES:
        return None
    org_ids = responsible_org_ids(db, actor(db, token))
    if not org_ids:
        raise HTTPException(403, "Keine Berechtigung für Zuordnungsregeln.")
    return org_ids


def rule_target(db, budget_id, org_ids):
    if org_ids is not None and not db.query(Budget.id).filter(
            Budget.id == budget_id, Budget.org_unit_id.in_(org_ids)).with_for_update().first():
        raise HTTPException(403, "Für dieses Budget fehlt die Zuständigkeit.")
    target(db, budget_id)


def existing_rule(db, rule_id, version, org_ids, *, lock=False):
    # Check the persisted budget independently of the proposed destination.
    query = db.query(InboxRule).filter(InboxRule.id == rule_id)
    if org_ids is not None:
        query = query.join(Budget, Budget.id == InboxRule.budget_id).filter(Budget.org_unit_id.in_(org_ids))
    if lock:
        query = query.with_for_update(of=InboxRule)
    row = query.first()
    if not row:
        raise HTTPException(404, "Regel nicht gefunden oder keine Zuständigkeit mehr.")
    if row.version != version:
        raise HTTPException(409, "Die Regel wurde inzwischen geändert. Bitte neu laden.")
    return row


@router.get("/rules")
def rules(db: Session = Depends(get_db), token=Depends(valid_access_token)):
    org_ids = rule_scope(db, token)
    rows = db.query(InboxRule, Budget.name, InboxBuyerReference.rule_id).join(
        Budget, Budget.id == InboxRule.budget_id).outerjoin(
        InboxBuyerReference, InboxBuyerReference.rule_id == InboxRule.id).order_by(InboxRule.label, InboxRule.id)
    if org_ids is not None:
        rows = rows.filter(Budget.org_unit_id.in_(org_ids))
    return {"items": [{"id": row.id, "label": row.label, **rule_values(row),
                       "budget_id": row.budget_id, "budget_name": name, "generated": bool(issued),
                       "active": row.active, "version": row.version}
                      for row, name, issued in rows.limit(200)]}


@router.get("/rules/targets")
def rule_targets(db: Session = Depends(get_db), token=Depends(valid_access_token)):
    return {"items": targets(db, org_ids=rule_scope(db, token))}


@router.post("/rules/buyer-reference")
def issue_reference(value: ReferenceRequest, request: Request, db: Session = Depends(get_db)):
    _, claims, actor_id = locked_financial_context(db, request, "inbox.rules.manage")
    rule_target(db, value.budget_id, rule_scope(db, claims))
    allocation, created = reserve_reference(db, value)
    result = {"buyer_reference": allocation.reference, "reservation_id": allocation.request_id}
    if created:
        security_event(db, "inbox.reference_reserved", actor_id=actor_id, target_id=allocation.serial,
                       details={"budget_id": value.budget_id})
    db.commit()
    return result


@router.post("/rules/preview")
def test_rule(value: RulePreview, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    org_ids = rule_scope(db, token)
    rule_target(db, value.budget_id, org_ids)
    row = existing_rule(db, value.rule_id, value.version, org_ids) if value.rule_id else None
    fields = value.conditions()
    validate_reference(db, value, fields, row)
    return {"cases": preview_rule(db, fields, value.budget_id, value.example,
                                  rule_id=value.rule_id, org_ids=org_ids),
            "conflict": rule_conflict(db, value, fields, row), "limited": org_ids is not None}


@router.put("/rules/{rule_id}")
def save_rule(rule_id: str, value: RuleInput, request: Request, db: Session = Depends(get_db)):
    _, claims, actor_id = locked_financial_context(db, request, "inbox.rules.manage")
    org_ids = rule_scope(db, claims)
    fields = value.conditions()
    if value.active or rule_id == "new":
        rule_target(db, value.budget_id, org_ids)
    if rule_id == "new":
        if db.query(InboxRule).count() >= 200:
            raise HTTPException(409, "Höchstens 200 Zuordnungsregeln sind möglich.")
        row = None
    else:
        row = existing_rule(db, rule_id, value.version, org_ids, lock=True)
        if not value.active and row.budget_id != value.budget_id:
            rule_target(db, value.budget_id, org_ids)
    conflict = rule_conflict(db, value, fields, row)
    if conflict:
        raise HTTPException(409, conflict)
    allocation = validate_reference(db, value, fields, row)
    previous_budget_id = row.budget_id if row else None
    if row:
        row.version += 1
    else:
        row = InboxRule(id=str(uuid4()), created_at=utcnow(), version=1)
    default = ("Bestellung " + fields["order_reference"] if fields["order_reference"]
               else "Referenz " + fields["buyer_reference"])
    row.label = (value.label or "").strip() or default[:100]
    for key, field in fields.items():
        setattr(row, key, field)
    row.budget_id, row.active = value.budget_id, value.active
    db.add(row)
    db.flush()
    if allocation:
        allocation.rule_id = row.id
    details = {"budget_id": row.budget_id, "active": row.active}
    if previous_budget_id is not None and previous_budget_id != row.budget_id:
        details["previous_budget_id"] = previous_budget_id
    security_event(db, "inbox.rule_saved", actor_id=actor_id, target_id=row.id, details=details)
    db.commit()
    return {"id": row.id, "version": row.version}
