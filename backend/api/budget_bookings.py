"""Recorded cash movements without invoices, scoped to responsible budget owners."""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from core.access import finance_org_ids, responsible_org_ids, roles_for
from core.financial_access import locked_financial_context
from core.budget_journal import read_budget_journal
from core.security import require_permission, valid_access_token
from database import get_db
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.budget_booking import BudgetBooking
from models.user import User
from schema.budget_booking import BookingCreate, BookingReversal, BookingView, BookingList, BudgetJournal

router = APIRouter(prefix="/budgets", tags=["budget-bookings"],
                   dependencies=[Depends(require_permission("budget.read"))])


def may_book(db, claims, budget):
    if budget.retention_purged_at:
        return False
    user_id = User.get_internal_id_by_keycloak_id(db, claims["sub"])
    return "treasurer" in roles_for(claims) or budget.org_unit_id in responsible_org_ids(db, user_id)


def load_budget(db, claims, budget_id, *, write=False):
    query = db.query(Budget).filter_by(id=budget_id).populate_existing()
    budget = (query.with_for_update() if write else query).first()
    if not budget:
        raise HTTPException(404, "Budget nicht gefunden.")
    if write:
        allowed = may_book(db, claims, budget)
    else:
        allowed = "treasurer" in roles_for(claims) or budget.org_unit_id in finance_org_ids(db, claims)
    if not allowed:
        raise HTTPException(403, "Für dieses Budget fehlt die Berechtigung. Buchen dürfen Kassier und zuständige Budgetverantwortliche.")
    return budget


def view(db, row):
    result = BookingView.model_validate(row)
    result.reversed_by_id = db.scalar(
        db.query(BudgetBooking.id).filter_by(reversal_of_id=row.id).statement)
    return result


def append_booking(db, budget, actor_id, values, *, original=None, reason=None):
    sign = Decimal(-1 if original else 1)
    amount = values["amount"] * sign
    expense = amount if values["kind"] == "expense" else Decimal(0)
    income = amount if values["kind"] == "income" else Decimal(0)
    budget.remaining_amount -= expense
    budget.outgoing_amount = (budget.outgoing_amount or Decimal(0)) + income
    entry = BudgetEntry(budget_id=budget.id, incoming_delta=expense, outgoing_delta=income,
                        reason="manual.reverse" if original else "manual.book")
    db.add(entry)
    db.flush()
    user = db.get(User, actor_id)
    name = " ".join(part for part in [user.first_name, user.last_name] if part) or user.username
    row = BudgetBooking(**values, budget_id=budget.id, entry_id=entry.id, actor_id=actor_id,
                        actor_name=name, reversal_of_id=original.id if original else None,
                        reversal_reason=reason)
    db.add(row)
    db.flush()
    db.add(AuditEvent(actor_id=actor_id, entity_type="budget_booking", entity_id=str(row.id),
                      action=entry.reason, data=BookingView.model_validate(row).model_dump(mode="json")))
    from core.budget_monitoring import schedule
    schedule(db, budget.id, actor_id=actor_id)
    db.flush()
    return view(db, row)


@router.get("/{budget_id}/bookings", response_model=BookingList)
def list_bookings(budget_id: int, db: Session = Depends(get_db),
                  claims: dict = Depends(valid_access_token),
                  page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                  search: str = Query("", max_length=200), kind: Literal["expense", "income"] | None = None):
    budget = load_budget(db, claims, budget_id)
    base = db.query(BudgetBooking).filter_by(budget_id=budget_id)
    signed_amount = case((BudgetBooking.reversal_of_id.is_not(None), -BudgetBooking.amount), else_=BudgetBooking.amount)
    totals = dict(db.query(BudgetBooking.kind, func.sum(signed_amount)).filter_by(
        budget_id=budget_id).group_by(BudgetBooking.kind).all())
    query = base
    if search.strip():
        term = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.filter(or_(*(column.ilike(term, escape="\\") for column in [
            BudgetBooking.description, BudgetBooking.counterparty, BudgetBooking.reference,
            BudgetBooking.authorization_reference, BudgetBooking.reversal_reason])))
    if kind:
        query = query.filter_by(kind=kind)
    total = query.count()
    rows = query.order_by(BudgetBooking.created_at.desc(), BudgetBooking.id.desc()).offset((page-1)*page_size).limit(page_size).all()
    reversals = dict(db.query(BudgetBooking.reversal_of_id, BudgetBooking.id).filter(
        BudgetBooking.reversal_of_id.in_([row.id for row in rows])).all())
    return BookingList(items=[BookingView.model_validate(row).model_copy(update={"reversed_by_id": reversals.get(row.id)}) for row in rows],
                       total=total, page=page, page_size=page_size, can_book=budget.is_active and budget.plan_status == 'released' and may_book(db, claims, budget),
                       is_archived=budget.is_archived, expense_total=totals.get("expense", 0), income_total=totals.get("income", 0))


@router.get('/{budget_id}/journal', response_model=BudgetJournal)
def get_budget_journal(budget_id: int, db: Session = Depends(get_db),
                       claims: dict = Depends(valid_access_token),
                       page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                       search: str = Query('', max_length=200),
                       kind: Literal['expense', 'income'] | None = None,
                       source: Literal['manual', 'invoice', 'refund'] | None = None):
    budget = load_budget(db, claims, budget_id)
    return BudgetJournal(**read_budget_journal(db, budget.id, page=page, page_size=page_size,
                         search=search, kind=kind, source=source),
                         can_book=budget.is_active and budget.plan_status == 'released' and may_book(db, claims, budget), is_archived=budget.is_archived)


@router.post("/{budget_id}/bookings", response_model=BookingView, status_code=201)
def create_booking(budget_id: int, data: BookingCreate, request: Request, db: Session = Depends(get_db)):
    _, claims, actor_id = locked_financial_context(db, request, "budget.book")
    result = record_booking(db, claims, actor_id, budget_id, data)
    db.commit()
    return result


def record_booking(db, claims, actor_id, budget_id, data, *, statement_donation=False):
    budget = load_budget(db, claims, budget_id, write=True)
    values = data.model_dump(exclude={"confirmed"})
    values["request_id"] = str(data.request_id)
    previous = db.query(BudgetBooking).filter_by(actor_id=actor_id, request_id=values["request_id"]).first()
    if previous:
        if previous.budget_id != budget_id or previous.reversal_of_id or any(getattr(previous, key) != value for key, value in values.items()):
            raise HTTPException(409, "Diese Anfrage wurde bereits mit anderen Angaben gebucht. Bitte das Journal neu laden.")
        return view(db, previous)
    from core.budget_year import require_available, today
    require_available(budget)
    if budget.plan_status != 'released' and not (statement_donation and data.kind == 'income'):
        raise HTTPException(409, 'Das Budget ist vorläufig. Nur erkannte Spendeneingänge im Bankimport sind hier direkt buchbar.')
    if budget.is_archived:
        raise HTTPException(409, "Das Budget ist archiviert. Für neue Buchungen muss der Kassier es reaktivieren.")
    if data.booking_date > today():
        raise HTTPException(422, "Das Zahlungsdatum darf nicht in der Zukunft liegen. Bitte nur bereits erfolgte Zahlungen buchen.")
    if ((budget.start_date and data.booking_date < budget.start_date.date()) or
            (budget.end_date and data.booking_date > budget.end_date.date())):
        raise HTTPException(422, "Das Zahlungsdatum liegt außerhalb des Budgetzeitraums. Bitte das passende Budget wählen.")
    return append_booking(db, budget, actor_id, values)


@router.post("/{budget_id}/bookings/{booking_id}/reverse", response_model=BookingView, status_code=201)
def reverse_booking(budget_id: int, booking_id: int, data: BookingReversal, request: Request,
                    db: Session = Depends(get_db)):
    _, claims, actor_id = locked_financial_context(db, request, "budget.book")
    budget = load_budget(db, claims, budget_id, write=True)
    from core.budget_year import require_editable
    require_editable(budget)
    original = db.query(BudgetBooking).filter_by(id=booking_id, budget_id=budget_id).first()
    if not original:
        raise HTTPException(404, "Buchung in diesem Budget nicht gefunden.")
    if original.reversal_of_id:
        raise HTTPException(409, "Eine Stornobuchung kann nicht erneut storniert werden. Bitte bei Bedarf eine neue Buchung anlegen.")
    previous = db.query(BudgetBooking).filter_by(actor_id=actor_id, request_id=str(data.request_id)).first()
    if previous:
        if previous.reversal_of_id != original.id or previous.reversal_reason != data.reason:
            raise HTTPException(409, "Diese Anfrage wurde bereits anderweitig verarbeitet. Bitte das Journal neu laden.")
        return view(db, previous)
    if db.query(BudgetBooking.id).filter_by(reversal_of_id=original.id).first():
        raise HTTPException(409, "Diese Buchung wurde bereits storniert. Bitte das Journal neu laden.")
    values = {key: getattr(original, key) for key in ["kind", "amount", "booking_date", "payment_method", "description", "counterparty", "reference", "authorization_reference"]}
    values["request_id"] = str(data.request_id)
    # The compensating entry belongs to the original budget period; created_at records when it happened.
    result = append_booking(db, budget, actor_id, values, original=original, reason=data.reason)
    db.commit()
    return result
