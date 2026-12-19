"""
API-Endpunkte für Rechnungsverwaltung mit hierarchischer Sichtbarkeit
Ermöglicht das Erstellen, Abrufen, Aktualisieren, Löschen und Hochladen von Rechnungen
"""
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from fastapi import Request, APIRouter, Depends, HTTPException, status, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, defer, selectinload
from sqlalchemy import or_, func
from sqlalchemy.exc import IntegrityError
from math import ceil
from io import BytesIO

from core.invoice_ids import InvoiceId
from core.operations import emit
from database import get_db
from models.invoice import Invoice as InvoiceModel, InvoiceItem as InvoiceItemModel
from models.user import User as UserModel
from models.budget import Budget as BudgetModel
from core.org_memberships import assignments_for
from schema.invoice import (
    Invoice, InvoiceDetail, InvoiceCreate, InvoiceUpdate, InvoiceStatusUpdate,
    InvoiceFilter, InvoiceList, InvoiceItem, InvoiceItemCreate, InvoiceItemUpdate, InvoiceStatus
)
from core.security import valid_access_token, has_role, has_global_finance_access, require_permission
from core.access import assigned_org_ids, all_org_ids, roles_for
from core.invoice_integrity import lock_invoice, require_editable, check_revision
from core.invoice_identity import incoming_conflict
from core import invoice_duplicates as duplicates
from core.invoice_balance import balance, has_balance_changes, outgoing_gross
from core.generated_invoices import outgoing_position_view
from core.audit import record_invoice_change
from models.audit import AuditEvent, BudgetEntry
from models.workflows import Workflows as WorkflowModel
from core.uploads import read_document
from workflows.workflows import Workflow
from workflows.escalation import Escalation
from core import budget_distribution as distribution

router = APIRouter(
    prefix="/invoices",
    dependencies=[Depends(require_permission("invoice.read"))],
    tags=["invoices"],
    responses={404: {"description": "Not found"}},
)

# --- Erweiterte Hilfsfunktionen ---

def get_user_org_assignments(db: Session, user_id: int) -> List[dict]:
    """
    Gibt alle Organisationseinheiten-Zuweisungen des Benutzers zurück.
    
    Returns:
        Liste mit Dicts: [{"org_unit_id": int, "responsible": bool}, ...]
    """
    assignments = assignments_for(db, user_id)
    
    return [{"org_unit_id": assignment[0], "responsible": assignment[1]} for assignment in assignments]


def get_accessible_org_unit_ids_hierarchical(db: Session, user_id: int, is_treasurer: bool = False) -> List[int]:
    """
    Gibt alle Organisationseinheiten zurück, auf die der Benutzer Zugriff hat.
    
    Regeln:
    - Treasurer: Alles
    - Responsible: Eigene OE + alle hierarchisch darunter liegenden
    - Nicht-Responsible: Nur die eigene OE
    
    Args:
        db: Datenbank-Session
        user_id: ID des Benutzers
        is_treasurer: Ob der Benutzer Treasurer ist
        
    Returns:
        Liste der zugänglichen Organisationseinheiten-IDs
    """
    return all_org_ids(db) if is_treasurer else assigned_org_ids(db, user_id)


def get_accessible_budget_ids(db: Session, user_id: int, is_treasurer: bool = False) -> List[int]:
    """
    Gibt alle Budget-IDs zurück, auf die der Benutzer Zugriff hat.
    """
    accessible_org_ids = get_accessible_org_unit_ids_hierarchical(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return []
    
    # Budgets der zugänglichen Organisationseinheiten
    budget_ids = db.query(BudgetModel.id).filter(
        BudgetModel.org_unit_id.in_(accessible_org_ids)
    ).all()
    
    return [budget_id[0] for budget_id in budget_ids]


def can_access_budget(db: Session, budget_id: int, user_id: int, is_treasurer: bool = False) -> bool:
    """
    Prüft, ob ein Benutzer Zugriff auf ein bestimmtes Budget hat.
    """
    if is_treasurer:
        return True
    
    accessible_budget_ids = get_accessible_budget_ids(db, user_id, is_treasurer)
    return budget_id in accessible_budget_ids


def validate_invoice_access(db: Session, invoice_id: InvoiceId, user_id: int, is_treasurer: bool = False, *, for_update: bool = False, review_read: bool = False):
    """
    Überprüft, ob der Benutzer Zugriff auf die Rechnung hat.
    
    Jeder kann Rechnungen für zugängliche Budgets erstellen/bearbeiten/löschen.
    Treasurer haben Vollzugriff.
    """
    invoice = (lock_invoice(db, invoice_id) if for_update else
               db.query(InvoiceModel).filter(InvoiceModel.id == invoice_id).first())
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rechnung nicht gefunden")
    
    if is_treasurer:
        return invoice
    
    # Prüfe ob das Budget der Rechnung für den Benutzer zugänglich ist
    from processes.units import review_access
    if not any(can_access_budget(db, bid, user_id, is_treasurer) for bid in distribution.amounts(invoice)) and not (
            review_read and not for_update and review_access(db, invoice, user_id)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, 
            detail="Keine Berechtigung für diese Rechnung"
        )
    
    return invoice


def lock_budgets(db: Session, *budget_ids: int):
    # Consistent lock ordering prevents deadlocks when invoices exchange budgets.
    return (db.query(BudgetModel).filter(BudgetModel.id.in_(sorted(
        {value for value in budget_ids if value is not None})))
        .order_by(BudgetModel.id).populate_existing().with_for_update().all())


def update_budget_remaining_amount(db: Session, budget_id: int, amount_change, invoice_id=None):
    if not budget_id:
        return
    budget = db.query(BudgetModel).filter_by(id=budget_id).with_for_update().first()
    if budget:
        if budget.retention_purged_at:
            raise HTTPException(409, "Das Buchungsjournal wurde nach Fristablauf gelöscht. Dieses Budget ist abgeschlossen.")
        amount_change = Decimal(str(amount_change))
        budget.remaining_amount -= amount_change
        db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice_id, incoming_delta=amount_change,
                           outgoing_delta=0, reason="invoice.reserve" if amount_change >= 0 else "invoice.release"))
        db.flush()
        from core.budget_monitoring import schedule
        schedule(db, budget_id)


def update_budget_outgoing_amount(db: Session, budget_id: int, amount_change, invoice_id=None):
    if not budget_id:
        return
    budget = db.query(BudgetModel).filter_by(id=budget_id).with_for_update().first()
    if budget:
        if budget.retention_purged_at:
            raise HTTPException(409, "Das Buchungsjournal wurde nach Fristablauf gelöscht. Dieses Budget ist abgeschlossen.")
        amount_change = Decimal(str(amount_change))
        budget.outgoing_amount = (budget.outgoing_amount or 0) + amount_change
        db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice_id, incoming_delta=0,
                           outgoing_delta=amount_change, reason="invoice.reserve" if amount_change >= 0 else "invoice.release"))
        db.flush()


def notify_budget_overrun(db: Session, invoice: InvoiceModel, user_id: int, *,
                          previous_budget_id=None, previous_amount=Decimal(0), previous_totals=None):
    """The shared transactional monitor handles threshold transitions once per budget."""
    from core.budget_monitoring import schedule
    from core.customer_refunds import reference
    if not invoice.is_outgoing and not invoice.is_supplier_credit and not reference(invoice):
        schedule(db, *distribution.amounts(invoice), previous_budget_id, *(previous_totals or {}), actor_id=user_id)


# --- API Endpunkte ---

def create_invoice_record(db, invoice_data, user_id, global_finance=False, *, file_blob=None, xml_blob=None, document_fields=None, treasury_creator=False):
    """Create all financial records in the caller's transaction; never commit."""
    if not invoice_data.budget_id:
        raise HTTPException(422, "Bitte ein Budget zuordnen, bevor die Rechnung angelegt wird.")
    if not can_access_budget(db, invoice_data.budget_id, user_id, global_finance):
        raise HTTPException(403, "Keine Berechtigung für das angegebene Budget")
    locked = lock_budgets(db, invoice_data.budget_id, *distribution.target_budget_ids(invoice_data.budget_distribution))
    budget = next((row for row in locked if row.id == invoice_data.budget_id), None)
    if not budget:
        raise HTTPException(404, "Budget nicht gefunden")
    if budget.is_archived:
        raise HTTPException(409, "Für archivierte Budgets können keine neuen Rechnungen angelegt werden.")
    invoice = InvoiceModel(**invoice_data.model_dump(exclude={"items", "budget_distribution"}), creator_id=user_id,
                           file_blob=file_blob, xml_blob=xml_blob, **(document_fields or {}))
    if invoice.is_supplier_credit:
        from core.supplier_credit import check_original
        check_original(db, invoice.validation_report['input_sha256'], standalone=True)
    db.add(invoice)
    db.flush()
    for item in invoice_data.items or []:
        db.add(InvoiceItemModel(invoice_id=invoice.id, **item.model_dump()))
    distribution.replace(db, invoice, invoice_data.budget_distribution, user_id, global_finance, previous={})
    Workflow(invoice, db).init(treasury_creator=treasury_creator)
    from core.incoming_policy import validate_intake
    validate_intake(db, invoice)
    if invoice.is_outgoing and any(s.step_id == 'LEAD_APPROVAL' for s in db.query(WorkflowModel).filter_by(invoice_id=invoice.id)):
        from workflows.notifications import notify_leadership
        notify_leadership(db, invoice, approval=True, actor_id=user_id)
    notify_budget_overrun(db, invoice, user_id)
    action = "invoice.self_billing_submitted" if invoice.is_self_billed else "invoice.created"
    record_invoice_change(db, invoice, user_id, action, increment=False)
    if not invoice.is_outgoing and not invoice.is_supplier_credit:
        from core.incoming_cancellation import reconcile_original
        reconcile_original(db,invoice)
    return invoice


class IncomingCreate(InvoiceCreate):
    duplicate_decision: duplicates.Decision | None = None


class IncomingUpdate(InvoiceUpdate):
    duplicate_decision: duplicates.Decision | None = None


@router.post("/", response_model=Invoice, status_code=status.HTTP_201_CREATED)
def create_invoice(
    invoice_data: IncomingCreate,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
     is_secretary: bool = Depends(has_role("secretary")) 
):
    """
    Erstellt eine neue Rechnung dynamisch mit allen übergebenen Feldern.
    
    Berechtigungen:
    - Jeder kann Rechnungen für zugängliche Budgets erstellen
    - Treasurer können für alle Budgets Rechnungen erstellen
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    if invoice_data.is_outgoing:
        raise HTTPException(422, "Ausgangsrechnungen bitte über die Dokumenterfassung mit automatischer Rechnungsnummer anlegen.")
    try:
        from core.browser_sessions import get_configuration
        get_configuration(db, locked=True)
        values = invoice_data.model_dump(exclude={'duplicate_decision'})
        review = duplicates.intake(db, token_data, user_id, duplicates.source(values), invoice_data.duplicate_decision)
        db_invoice = create_invoice_record(db, InvoiceCreate.model_validate(values), user_id, is_treasurer or is_secretary,
                                           document_fields={'duplicate_review': review})
        db.commit()
        db.refresh(db_invoice)
        return db_invoice
    except IntegrityError as exc:
        db.rollback()
        raise incoming_conflict(exc) from None
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        emit("invoice.create", state="failed", code="INVOICE_TRANSACTION_FAILED", exc=e)
        raise HTTPException(500, "Rechnung konnte nicht vollständig gespeichert werden.") from e


@router.get('/overview')
def invoice_overview(is_outgoing: bool, year: int | None = Query(None, ge=1900, le=9998),
                     db: Session = Depends(get_db), token: dict = Depends(valid_access_token)):
    from core.invoice_overview import overview
    return overview(db, token, is_outgoing, year)


@router.get("/", response_model=InvoiceList)
def get_invoices(
    page: int = Query(1, ge=1), 
    page_size: int = Query(10, ge=1, le=100), 
    is_archived: Optional[bool] = Query(None), 
    is_outgoing: Optional[bool] = Query(None), 
    is_supplier_credit: Optional[bool] = Query(None),
    filters: InvoiceFilter = Depends(), 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    is_secretary: bool = Depends(has_role("secretary")) 
):
    """
    Gibt eine paginierte und filterbare Liste von Rechnungen zurück.
    
    Sichtbarkeit:
    - Responsible: Rechnungen der eigenen OE + aller hierarchisch darunter liegenden OEs
    - Nicht-Responsible: Nur Rechnungen der direkt zugewiesenen OE
    - Treasurer: Alle Rechnungen
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    if is_secretary == True: # Für accessible Budget gleich ob secretary oder treasurer
        is_treasurer = True
    # Zugängliche Budget-IDs basierend auf hierarchischen Berechtigungen
    accessible_budget_ids = get_accessible_budget_ids(db, user_id, is_treasurer)
    
    if not accessible_budget_ids and not is_treasurer:
        return {"total": 0, "items": [], "page": page, "page_size": page_size, "pages": 1}
    
    query = db.query(InvoiceModel)
    if not is_treasurer:
        query = query.filter(distribution.scope(accessible_budget_ids))
    
    # Filter anwenden
    if filters.status:
        query = query.filter(InvoiceModel.status == filters.status)
    if is_archived is not None:
        query = query.filter(InvoiceModel.is_archived == is_archived)
    if is_outgoing is not None:
        query = query.filter(InvoiceModel.is_outgoing == is_outgoing)
    if is_supplier_credit is not None:
        query = query.filter(InvoiceModel.is_supplier_credit == is_supplier_credit)
    from core.invoice_overview import apply_view
    query = apply_view(query, filters.view)
    gross = outgoing_gross() if is_outgoing else InvoiceModel.amount
    if filters.min_amount is not None:
        query = query.filter(gross >= filters.min_amount)
    if filters.max_amount is not None:
        query = query.filter(gross <= filters.max_amount)
    if filters.start_date and filters.end_date and filters.start_date.date() > filters.end_date.date():
        raise HTTPException(422, "Das Enddatum darf nicht vor dem Startdatum liegen.")
    date_column = func.coalesce(InvoiceModel.invoice_date, InvoiceModel.created_at)
    if filters.start_date:
        start = filters.start_date.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
        query = query.filter(date_column >= start)
    if filters.end_date:
        end = filters.end_date.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
        if end.year == 9999 and end.month == 12 and end.day == 31:
            raise HTTPException(422, "Das Enddatum liegt außerhalb des unterstützten Bereichs.")
        query = query.filter(date_column < end + timedelta(days=1))
    if filters.budget_id:
        # Zusätzliche Prüfung ob das gefilterte Budget zugänglich ist
        if filters.budget_id in accessible_budget_ids:
            query = query.filter(distribution.scope([filters.budget_id]))
        else:
            return {"total": 0, "items": [], "page": page, "page_size": page_size, "pages": 1}
    if filters.org_unit_id:
        # Filter nach Organisationseinheit (nur wenn zugänglich)
        accessible_org_ids = get_accessible_org_unit_ids_hierarchical(db, user_id, is_treasurer)
        if filters.org_unit_id in accessible_org_ids:
            subquery = db.query(BudgetModel.id).filter(BudgetModel.org_unit_id == filters.org_unit_id).subquery()
            query = query.filter(distribution.scope(subquery.select()))
        else:
            return {"total": 0, "items": [], "page": page, "page_size": page_size, "pages": 1}
    if filters.search:
        search_term = f"%{filters.search}%"
        query = query.filter(or_(
            InvoiceModel.invoice_number.ilike(search_term), 
            InvoiceModel.description.ilike(search_term), 
            InvoiceModel.supplier_name.ilike(search_term), 
            InvoiceModel.customer_name.ilike(search_term)
        ))
    
    total = query.count()
    # Lists need attachment flags, not the potentially multi-megabyte originals.
    # Keep the response contract and compute flags from the exact stored bytes.
    rows = query.options(
        selectinload(InvoiceModel.budget).selectinload(BudgetModel.org_unit),
        defer(InvoiceModel.file_blob, raiseload=True), defer(InvoiceModel.xml_blob, raiseload=True),
        defer(InvoiceModel.document_data, raiseload=True), selectinload(InvoiceModel.items),
    ).add_columns(
        func.length(InvoiceModel.file_blob) > 0,
        func.substr(InvoiceModel.file_blob, 1, 5) == b"%PDF-",
        func.length(InvoiceModel.xml_blob) > 0,
        has_balance_changes(),
    ).order_by(InvoiceModel.created_at.desc(), InvoiceModel.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    from core.invoice_responsibility import context, describe
    from core.payment_discount import list_discount_deadlines
    scope = context(db, user_id)
    deadlines = list_discount_deadlines(db, (row for row, _, _, _, adjusted in rows if not adjusted))
    flags = {"has_file", "has_pdf", "has_xml", "responsibility", "current_amounts"}
    invoices = [{**{name: getattr(row, name) for name in Invoice.model_fields if name not in flags},
                 'responsibility': describe(row, scope),
                 'discount_deadlines': deadlines.get(row.id, []),
                 'current_amounts': balance(db, row).current_amounts(row) if has_adjustments else None,
                 "has_file": bool(has_file), "has_pdf": bool(has_pdf), "has_xml": bool(has_xml)}
                for row, has_file, has_pdf, has_xml, has_adjustments in rows]
    
    return {"total": total, "items": invoices, "page": page, "page_size": page_size, "pages": ceil(total / page_size) if total > 0 else 1}


@router.get("/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(
    invoice_id: InvoiceId,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    is_secretary: bool = Depends(has_role("secretary")) 
):
    """
    Gibt eine bestimmte Rechnung anhand ihrer ID zurück.
    
    Berechtigung: Zugriff auf das zugehörige Budget erforderlich.
    """
    if is_secretary:
        is_treasurer = True
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, review_read=True)
    from core.invoice_responsibility import context, describe
    invoice.responsibility = describe(invoice, context(db, user_id))
    invoice.duplicate_check = duplicates.for_invoice(db, token_data, invoice)
    if not invoice.is_outgoing and not invoice.is_self_billed:
        from api.inbox import documents
        invoice.duplicate_documents = duplicates.inbox_matches(documents(db, token_data),
            {0: duplicates.invoice_source(invoice)}, {}).get(0, [])
    if invoice.duplicate_check:
        invoice.duplicate_check['can_review'] = duplicates.can_review(db, token_data, invoice, user_id)
    if invoice.is_outgoing or invoice.is_supplier_credit or invoice.cash_paid_amount is not None:
        value = balance(db, invoice)
        invoice.current_amounts = value.current_amounts(invoice)
        invoice.applied_discount = value.discount or None
        invoice.applied_goodwill = value.goodwill or None
    if invoice.is_outgoing:
        invoice.outgoing_positions = outgoing_position_view(invoice.document_data)
    else:
        from core.customer_refunds import reference
        if info := reference(invoice):
            invoice.refund_reference = {key: info[key] for key in ('original_id', 'original_number', 'kind')}
    return invoice


@router.get("/{invoice_id}/history")
def invoice_history(
    invoice_id: InvoiceId,
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    is_secretary: bool = Depends(has_role("secretary")),
    before: Optional[int] = Query(None, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    validate_invoice_access(db, invoice_id, user_id, is_treasurer or is_secretary, review_read=True)
    query = db.query(AuditEvent).filter_by(entity_type="invoice", entity_id=str(invoice_id))
    if before is not None:
        query = query.filter(AuditEvent.id < before)
    events = query.order_by(AuditEvent.id.desc()).limit(limit).all()
    from core.audit_display import history_entry
    visible_duplicates = duplicates.readable_reviews(db, token_data, events)
    treasury = 'treasurer' in roles_for(token_data)
    return {"items": [history_entry(db, item, visible_duplicates=visible_duplicates, treasury=treasury) for item in events],
            "next_before": events[-1].id if len(events) == limit else None}


@router.put("/{invoice_id}", response_model=Invoice)
def update_invoice(
    request: Request,
    invoice_id: InvoiceId,
    invoice_data: IncomingUpdate,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """
    Aktualisiert eine bestimmte Rechnung anhand ihrer ID.
    
    Berechtigung: Zugriff auf das zugehörige Budget erforderlich.
    """
    from core.browser_sessions import get_configuration
    get_configuration(db, locked=True)
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    update_data = invoice_data.model_dump(exclude_unset=True, exclude={'duplicate_decision'})
    if invoice.is_outgoing and "invoice_number" in update_data and update_data["invoice_number"] != invoice.invoice_number:
        raise HTTPException(422, "Die Rechnungsnummer einer Ausgangsrechnung kann nicht geändert werden.")
    if "status" in update_data and update_data["status"] != invoice.status:
        raise HTTPException(409, "Statusänderungen müssen über den Workflow erfolgen.")
    update_data.pop("status", None)
    require_editable(db, invoice)
    check_revision(invoice, request.headers.get("if-match"))
    for required in {"amount", "invoice_number", "description"} & update_data.keys():
        if update_data[required] is None:
            raise HTTPException(422, f"{required} darf nicht leer sein.")
    old_budget_id, old_amount, old_currency = invoice.budget_id, invoice.amount, invoice.currency
    old_totals = distribution.amounts(invoice)
    old_payment = invoice.payment_amount
    old_distribution = invoice.budget_distribution
    new_distribution = update_data.pop('budget_distribution', old_distribution)
    new_budget_id = update_data.get("budget_id", old_budget_id)
    if new_budget_id != old_budget_id:
        if new_budget_id is None or not can_access_budget(db, new_budget_id, user_id, is_treasurer):
            raise HTTPException(403, "Keine Berechtigung für das neue Budget.")
    locked = lock_budgets(db, old_budget_id, new_budget_id, *old_totals, *distribution.target_budget_ids(new_distribution))
    if new_budget_id and new_budget_id not in {budget.id for budget in locked}:
        raise HTTPException(404, "Budget nicht gefunden.")
    for key, value in update_data.items():
        setattr(invoice, key, value)
    if not invoice.is_outgoing:
        with db.no_autoflush:
            invoice.duplicate_review = duplicates.intake(db, token_data, user_id,
                duplicates.invoice_source(invoice), invoice_data.duplicate_decision, invoice)
    from core.incoming_policy import validate_intake
    validate_intake(db, invoice)
    unchanged = (new_budget_id, invoice.amount, invoice.currency, new_distribution, invoice.payment_amount) == (
        old_budget_id, old_amount, old_currency, old_distribution, old_payment)
    distribution.replace(db, invoice, new_distribution, user_id, is_treasurer,
                         previous=old_totals, unchanged_assignment=unchanged)
    if old_budget_id != invoice.budget_id or old_amount != invoice.amount or old_currency != invoice.currency or old_distribution != invoice.budget_distribution:
        # No approvals exist: regenerate from the new amount and organization.
        db.query(WorkflowModel).filter_by(invoice_id=invoice.id).delete()
        db.flush()
        Workflow(invoice, db).init()
        notify_budget_overrun(db, invoice, user_id,
                              previous_budget_id=old_budget_id, previous_amount=old_amount, previous_totals=old_totals)
    record_invoice_change(db, invoice, user_id, "invoice.update_invoice")
    db.commit()
    db.refresh(invoice)
    return invoice


@router.patch("/{invoice_id}/status", response_model=Invoice)
def update_invoice_status(
    invoice_id: InvoiceId,
    status_data: InvoiceStatusUpdate, 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """
    Aktualisiert den Status einer bestimmten Rechnung.
    
    Berechtigung: Zugriff auf das zugehörige Budget erforderlich.
    """
    raise HTTPException(409, "Statusänderungen müssen über den Workflow erfolgen.")


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice(
    request: Request,
    invoice_id: InvoiceId,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """
    Löscht eine bestimmte Rechnung anhand ihrer ID.
    
    Berechtigung: Zugriff auf das zugehörige Budget erforderlich.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    require_editable(db, invoice, generated=True)
    check_revision(invoice, request.headers.get("if-match"))
    distribution.release(db, invoice)
    invoice.status = InvoiceStatus.REJECTED
    invoice.is_archived = True
    # Preserve invoice, attachments, items and the original approval plan.
    position = max((step.step_position for step in invoice.workflows), default=0) + 1
    db.add(WorkflowModel(invoice_id=invoice.id, step_id="CANCELLED", step_position=position,
                        description="Unfreigegebenen Beleg zurückgezogen", responsible="Ersteller",
                        action="", completed=True, completed_by=user_id,
                        completed_at=datetime.now(timezone.utc)))
    record_invoice_change(db, invoice, user_id, "invoice.delete_invoice")
    db.commit()
    return None


# Alle weiteren Endpunkte mit korrekten Berechtigungen

def prepare_attachment(db, invoice_id, token_data, global_finance, request):
    from core.browser_sessions import get_configuration
    get_configuration(db, locked=True)
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, global_finance, for_update=True)
    require_editable(db, invoice)
    check_revision(invoice, request.headers.get("if-match"))
    return invoice, user_id


def persist_attachment(db, invoice, user_id, content, token_data, *, xml=False):
    if xml:
        invoice.xml_blob = content
    else:
        invoice.file_blob = content
    db.flush()
    report = duplicates.for_invoice(db, token_data, invoice)
    if report and report['hard']:
        raise HTTPException(409, 'Dieses Original wurde bereits erfasst. Bitte den vorhandenen Vorgang verwenden.')
    record_invoice_change(db, invoice, user_id, "invoice.upload_invoice_xml" if xml else "invoice.upload_invoice_file")
    db.commit()
    db.refresh(invoice)
    return Invoice.model_validate(invoice)


@router.post("/{invoice_id}/upload", response_model=Invoice)
async def upload_invoice_file(
    request: Request,
    invoice_id: InvoiceId,
    file: UploadFile = File(...), 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
     is_secretary: bool = Depends(has_role("secretary")) 
):
    """Lädt eine Datei für eine Rechnung hoch und speichert sie als Blob."""
    invoice, user_id = await run_in_threadpool(prepare_attachment, db, invoice_id, token_data,
                                              is_treasurer or is_secretary, request)
    content = await read_document(file, {".pdf", ".jpg", ".jpeg", ".png"})
    return await run_in_threadpool(persist_attachment, db, invoice, user_id, content, token_data)


@router.get("/{invoice_id}/file")
def get_invoice_file(
    invoice_id: InvoiceId,
    expected_version: int | None = Query(None, ge=1),
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    is_secretary: bool = Depends(has_role("secretary")) 
):
    """Gibt die zu einer Rechnung gespeicherte Datei zurück."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    if is_secretary:
        is_treasurer = True
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, review_read=True)
    if expected_version is not None:
        check_revision(invoice, str(expected_version))
    if not invoice.file_blob:
        raise HTTPException(status_code=404, detail="Keine Datei für diese Rechnung vorhanden")
    from urllib.parse import quote
    kind, extension = ("application/pdf", ".pdf")
    if invoice.file_blob.startswith(b"\x89PNG\r\n\x1a\n"):
        kind, extension = "image/png", ".png"
    elif invoice.file_blob.startswith(b"\xff\xd8\xff"):
        kind, extension = "image/jpeg", ".jpg"
    filename = invoice.file_name or f"invoice_{invoice_id}{extension}"
    return StreamingResponse(BytesIO(invoice.file_blob), media_type=kind, headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")
    })


@router.post("/{invoice_id}/upload-xml", response_model=Invoice)
async def upload_invoice_xml(
    request: Request,
    invoice_id: InvoiceId,
    file: UploadFile = File(...), 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
     is_secretary: bool = Depends(has_role("secretary")) 

):
    """Lädt eine XML-Datei für eine Rechnung hoch und speichert sie als Blob."""
    invoice, user_id = await run_in_threadpool(prepare_attachment, db, invoice_id, token_data,
                                              is_treasurer or is_secretary, request)
    content = await read_document(file, {".xml"})
    return await run_in_threadpool(persist_attachment, db, invoice, user_id, content, token_data, xml=True)


@router.get("/{invoice_id}/xml")
def get_invoice_xml(
    invoice_id: InvoiceId,
    expected_version: int | None = Query(None, ge=1),
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Gibt die zu einer Rechnung gespeicherte XML-Datei zurück."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, review_read=True)
    if expected_version is not None:
        check_revision(invoice, str(expected_version))
    if not invoice.xml_blob:
        raise HTTPException(status_code=404, detail="Keine XML-Datei für diese Rechnung vorhanden")
    
    from urllib.parse import quote
    filename = invoice.xml_name or f"invoice_{invoice_id}.xml"
    return StreamingResponse(
        BytesIO(invoice.xml_blob), 
        media_type="application/xml", 
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")}
    )


@router.patch("/{invoice_id}/archive", response_model=Invoice)
def archive_invoice(
    request: Request,
    invoice_id: InvoiceId,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Markiert eine Rechnung als archiviert."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    check_revision(invoice, request.headers.get("if-match"))
    if invoice.status not in {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.OUT_PROCESS_CLOSED}:
        raise HTTPException(409, "Nur abgeschlossene Rechnungen können archiviert werden.")
    invoice.is_archived = True
    record_invoice_change(db, invoice, user_id, "invoice.archive_invoice")
    db.commit()
    db.refresh(invoice)
    return invoice


@router.patch("/{invoice_id}/unarchive", response_model=Invoice)
def unarchive_invoice(
    request: Request,
    invoice_id: InvoiceId,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Hebt die Archivierung einer Rechnung auf."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    check_revision(invoice, request.headers.get("if-match"))
    invoice.is_archived = False
    record_invoice_change(db, invoice, user_id, "invoice.unarchive_invoice")
    db.commit()
    db.refresh(invoice)
    return invoice


# Invoice Items Endpunkte mit hierarchischen Berechtigungen
@router.get("/{invoice_id}/items", response_model=List[InvoiceItem])
def get_invoice_items(
    invoice_id: InvoiceId,
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Gibt alle Positionen einer Rechnung zurück."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    validate_invoice_access(db, invoice_id, user_id, is_treasurer, review_read=True)
    return db.query(InvoiceItemModel).filter_by(invoice_id=invoice_id).order_by(InvoiceItemModel.position).all()


@router.post("/{invoice_id}/items", response_model=InvoiceItem, status_code=status.HTTP_201_CREATED)
def add_invoice_item(
    request: Request,
    invoice_id: InvoiceId,
    item_data: InvoiceItemCreate, 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Fügt eine neue Position zur Rechnung hinzu."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    require_editable(db, invoice)
    check_revision(invoice, request.headers.get("if-match"))
    if db.query(InvoiceItemModel).filter_by(invoice_id=invoice_id, position=item_data.position).first():
        raise HTTPException(status_code=400, detail="Position bereits vorhanden")
    item = InvoiceItemModel(invoice_id=invoice_id, **item_data.model_dump())
    db.add(item)
    record_invoice_change(db, invoice, user_id, "invoice.add_invoice_item")
    db.commit()
    db.refresh(item)
    return item


@router.put("/{invoice_id}/items/{position}", response_model=InvoiceItem)
def update_invoice_item(
    request: Request,
    invoice_id: InvoiceId,
    position: int, 
    item_data: InvoiceItemUpdate, 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Aktualisiert eine Rechnungsposition."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    require_editable(db, invoice)
    check_revision(invoice, request.headers.get("if-match"))
    item = db.query(InvoiceItemModel).filter_by(invoice_id=invoice_id, position=position).first()
    if not item:
        raise HTTPException(status_code=404, detail="Position nicht gefunden")
    update_data = item_data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(item, key, value)
    record_invoice_change(db, invoice, user_id, "invoice.update_invoice_item")
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{invoice_id}/items/{position}")
def delete_invoice_item(
    request: Request,
    invoice_id: InvoiceId,
    position: int, 
    db: Session = Depends(get_db), 
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
):
    """Löscht eine Rechnungsposition."""
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    invoice = validate_invoice_access(db, invoice_id, user_id, is_treasurer, for_update=True)
    require_editable(db, invoice)
    check_revision(invoice, request.headers.get("if-match"))
    item = db.query(InvoiceItemModel).filter_by(invoice_id=invoice_id, position=position).first()
    if not item:
        raise HTTPException(status_code=404, detail="Position nicht gefunden")
    db.delete(item)
    record_invoice_change(db, invoice, user_id, "invoice.delete_invoice_item")
    db.commit()
    return {"version": invoice.version}
