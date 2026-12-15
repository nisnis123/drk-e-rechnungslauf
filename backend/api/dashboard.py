"""
API-Endpunkte für das Dashboard
Stellt aggregierte Daten für verschiedene Visualisierungen bereit
"""
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.sql import func
from sqlalchemy import Integer, extract
from core import budget_year
from datetime import datetime, timezone
import calendar

# Erweiterte Imports für hierarchische Berechtigungen
from core.security import valid_access_token, has_global_finance_access, require_permission
from core.access import assigned_org_ids, all_org_ids
from database import get_db
from models.user import User as UserModel
from models.budget import Budget as BudgetModel
from core.budget_income import budget_income_totals, income_invoice_counts
from core.budget_journal import budget_payment_totals

router = APIRouter(
    prefix="/dashboard",
    dependencies=[Depends(require_permission("budget.read"))],
    tags=["dashboard"],
    responses={404: {"description": "Not found"}},
)

# --- Erweiterte Hilfsfunktionen ---

def get_dashboard_accessible_org_ids(db: Session, user_id: int, is_treasurer: bool = False) -> List[int]:
    """
    Gibt alle Organisationseinheiten zurück, die im Dashboard sichtbar sein sollen.
    Verwendet dieselbe Logik wie die Invoice API für konsistente Berechtigungen.
    """
    return all_org_ids(db) if is_treasurer else assigned_org_ids(db, user_id)

# --- Erweiterte Pydantic Modelle ---

class BudgetOverviewItem(BaseModel):
    monitoring: dict | None = None
    id: int
    name: str
    total_amount: Optional[float] = Field(None, description="Gesamtbudget")
    outgoing_amount: Optional[float] = Field(None, description="Bestätigte Einnahmen aus bezahlten Ausgangsrechnungen und manuellen Einnahmen in EUR")
    outstanding_income_amount: float = Field(0, description="Unbezahlte, versandte Ausgangsrechnungen in EUR")
    outstanding_income_count: int = 0
    unconverted_income_count: int = 0
    paid_expense_total: float = 0
    open_expense_total: float = 0
    unconverted_invoice_count: int = 0
    outgoing_target: Optional[float] = Field(None, description="Zielbetrag für ausgehende Zahlungen")  # NEU
    remaining_amount: Optional[float] = Field(None, description="Verbleibendes Budget (BudgetModel.remaining_amount)")
    used_amount: Optional[float] = Field(None, description="Verbrauchtes Budget (total_amount - remaining_amount)")
    usage_percentage: Optional[float] = Field(None, description="Prozentualer Verbrauch des Budgets")
    outgoing_percentage: Optional[float] = Field(None, description="Prozentualer Anteil Ausgangsrechnungen am Ziel")  # NEU
    org_unit_id: Optional[int] = None
    org_unit_name: Optional[str] = Field(None, description="Name der Organisationseinheit")
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    is_active: bool = Field(description="Gibt an, ob das Budget aktuell aktiv ist")
    is_archived: bool = Field(default=False, description="Archivierungsstatus")  # NEU

    class Config:
        from_attributes = True

class TotalAccessibleAmountSummary(BaseModel):
    sum_of_total_amounts: float = Field(description="Gesamtsumme aller 'total_amount' der zugänglichen Budgets.")
    count_budgets: int = Field(description="Anzahl der zugänglichen Budgets")  # NEU
    count_active_budgets: int = Field(description="Anzahl der aktiven Budgets")  # NEU
    count_archived_budgets: int = Field(description="Anzahl der archivierten Budgets")  # NEU

class TotalAccessibleOutgoingSummary(BaseModel):
    sum_of_outgoing_amounts: float = Field(description="Gesamtsumme aller 'outgoing_amount' der zugänglichen Budgets.")
    sum_of_outgoing_targets: float = Field(description="Gesamtsumme aller 'outgoing_target' der zugänglichen Budgets.")  # NEU
    outgoing_target_percentage: float = Field(description="Prozentuale Erfüllung der Outgoing-Ziele")  # NEU

# NEU: Budget-Status-Übersicht
class BudgetStatusSummary(BaseModel):
    total_budgets: int = Field(description="Gesamtanzahl zugänglicher Budgets")
    active_budgets: int = Field(description="Anzahl aktiver Budgets")
    archived_budgets: int = Field(description="Anzahl archivierter Budgets")
    over_budget_count: int = Field(description="Anzahl Budgets mit Überziehung")
    under_target_outgoing_count: int = Field(description="Anzahl Budgets unter Outgoing-Ziel")

# --- API Endpunkte ---
class ComprehensiveBudgetSummary(BaseModel):
    total_budget_amount: float = Field(description="Summe aller total_amount Werte")
    total_remaining_amount: float = Field(description="Summe aller remaining_amount Werte")
    total_used_amount: float = Field(description="Summe des verbrauchten Budgets (total - remaining)")
    over_budget_count: int = Field(description="Anzahl Budgets mit remaining_amount < 0")
    total_outgoing_amount: float = Field(description="Bestätigte Einnahmen aus bezahlten Ausgangsrechnungen und manuellen Einnahmen in EUR")
    total_outstanding_income_amount: float = 0
    outstanding_income_count: int = 0
    unconverted_income_count: int = 0
    total_outgoing_target: float = Field(description="Summe aller outgoing_target Werte")
    budget_count: int = Field(description="Gesamtanzahl der Budgets")
    active_budget_count: int = Field(description="Anzahl aktiver Budgets")
    usage_percentage: float = Field(description="Durchschnittliche prozentuale Nutzung")
    outgoing_target_percentage: float = Field(description="Prozentuale Erfüllung der Outgoing-Ziele")


@router.get("/summary/comprehensive", response_model=ComprehensiveBudgetSummary)
def get_comprehensive_budget_summary(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    org_unit_id: Optional[int] = Query(None, description="Filtern nach spezifischer Organisationseinheit"),
    fiscal_year: Optional[int] = Query(None, ge=2000, le=2100, description="Filtern nach Geschäftsjahr (z.B. 2024)"),
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")
) -> ComprehensiveBudgetSummary:
    """
    Umfassende Budget-Zusammenfassung mit allen wichtigen Kennzahlen.
    Respektiert die hierarchischen Berechtigungen und unterstützt Filterung nach OrgUnit und Geschäftsjahr.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return ComprehensiveBudgetSummary(
            total_budget_amount=0.0,
            total_remaining_amount=0.0,
            total_used_amount=0.0,
            over_budget_count=0,
            total_outgoing_amount=0.0,
            total_outgoing_target=0.0,
            budget_count=0,
            active_budget_count=0,
            usage_percentage=0.0,
            outgoing_target_percentage=0.0
        )
    
    # Basis-Query mit Berechtigungsfilter
    query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids))
    
    # Archivierungsfilter
    if not include_archived:
        query = query.filter(BudgetModel.is_archived == False)
    
    # Organisationseinheit-Filter
    if org_unit_id is not None:
        if org_unit_id in accessible_org_ids:
            query = query.filter(BudgetModel.org_unit_id == org_unit_id)
        else:
            # Keine Berechtigung für diese OrgUnit
            return ComprehensiveBudgetSummary(
                total_budget_amount=0.0,
                total_remaining_amount=0.0,
                total_used_amount=0.0,
                over_budget_count=0,
                total_outgoing_amount=0.0,
                total_outgoing_target=0.0,
                budget_count=0,
                active_budget_count=0,
                usage_percentage=0.0,
                outgoing_target_percentage=0.0
            )
    
    # Geschäftsjahr-Filter
    if fiscal_year is not None:
        # Geschäftsjahr-Bereich berechnen (Annahme: Kalenderjahr)
        fy_start = datetime(fiscal_year, 1, 1, tzinfo=timezone.utc)
        fy_end = datetime(fiscal_year + 1, 1, 1, tzinfo=timezone.utc)
        
        # Budgets die im Geschäftsjahr aktiv sind (Überschneidung)
        query = query.filter(
            BudgetModel.start_date != None,
            BudgetModel.end_date != None,
            BudgetModel.start_date < fy_end,
            BudgetModel.end_date >= fy_start
        )
    
    # Alle gefilterten Budgets holen
    budgets = query.all()
    
    if not budgets:
        return ComprehensiveBudgetSummary(
            total_budget_amount=0.0,
            total_remaining_amount=0.0,
            total_used_amount=0.0,
            over_budget_count=0,
            total_outgoing_amount=0.0,
            total_outgoing_target=0.0,
            budget_count=0,
            active_budget_count=0,
            usage_percentage=0.0,
            outgoing_target_percentage=0.0
        )
    
    # Aggregationen berechnen
    total_budget_amount = sum(b.total_amount or 0 for b in budgets)
    total_remaining_amount = sum(b.remaining_amount or 0 for b in budgets)
    total_used_amount = total_budget_amount - total_remaining_amount
    over_budget_count = sum(1 for b in budgets if (b.remaining_amount or 0) < 0)
    income = budget_income_totals(db, [b.id for b in budgets])
    outstanding_count, unconverted_count = income_invoice_counts(db, [b.id for b in budgets])
    total_outgoing_amount = sum(item.paid for item in income.values())
    total_outgoing_target = sum(b.outgoing_target or 0 for b in budgets)
    budget_count = len(budgets)
    
    active_budget_count = sum(b.is_active for b in budgets)

    # Durchschnittliche Nutzung berechnen
    usage_percentage = 0.0
    if total_budget_amount > 0:
        usage_percentage = (total_used_amount / total_budget_amount) * 100
    
    # Outgoing-Ziel-Erfüllung berechnen
    outgoing_target_percentage = 0.0
    if total_outgoing_target > 0:
        outgoing_target_percentage = (total_outgoing_amount / total_outgoing_target) * 100
    
    return ComprehensiveBudgetSummary(
        total_budget_amount=round(total_budget_amount, 2),
        total_remaining_amount=round(total_remaining_amount, 2),
        total_used_amount=round(total_used_amount, 2),
        over_budget_count=over_budget_count,
        total_outgoing_amount=round(total_outgoing_amount, 2),
        total_outstanding_income_amount=sum(item.outstanding for item in income.values()),
        outstanding_income_count=outstanding_count,
        unconverted_income_count=unconverted_count,
        total_outgoing_target=round(total_outgoing_target, 2),
        budget_count=budget_count,
        active_budget_count=active_budget_count,
        usage_percentage=round(usage_percentage, 2),
        outgoing_target_percentage=round(outgoing_target_percentage, 2)
    )
@router.get("/budgets/overview", response_model=List[BudgetOverviewItem])
def get_budgets_overview(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),  # Für hierarchische Berechtigungen benötigt
    is_treasurer: bool = Depends(has_global_finance_access),  # NEU
    filter_specific_org_unit_id: Optional[int] = Query(None, description="Optional: Auf eine spezifische OE filtern (innerhalb der zugänglichen Hierarchie)"),
    search_name: Optional[str] = Query(None, description="Nach Budgetnamen suchen (Teilübereinstimmung)"),
    fiscal_year: Optional[int] = Query(None, ge=2000, le=2100, description="Budgets im ausgewählten Haushaltsjahr"),
    show_active: Optional[bool] = Query(None, description="Nur aktive Budgets (true), nur inaktive (false), oder alle (null/nicht gesetzt)"),
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")  # NEU
) -> List[BudgetOverviewItem]:
    """
    Liefert eine Übersicht der Budgets mit hierarchischen Berechtigungen.
    Rückwärtskompatibel: Standardmäßig werden nur nicht-archivierte Budgets angezeigt.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)

    if not accessible_org_ids:
        return []

    if budget_year.ensure_year(db):
        db.commit()
    query = db.query(BudgetModel).options(selectinload(BudgetModel.org_unit))
    query = query.filter(BudgetModel.org_unit_id.in_(accessible_org_ids))

    # NEU: Archivierungsfilter (standardmäßig nur nicht-archivierte)
    if not include_archived:
        query = query.filter(BudgetModel.is_archived == False)

    if filter_specific_org_unit_id is not None:
        if filter_specific_org_unit_id in accessible_org_ids:
            query = query.filter(BudgetModel.org_unit_id == filter_specific_org_unit_id)
        else:
            return []

    if search_name:
        query = query.filter(BudgetModel.name.ilike(f"%{search_name}%"))

    if fiscal_year is not None:
        query = query.filter(
            BudgetModel.start_date < datetime(fiscal_year + 1, 1, 1, tzinfo=timezone.utc),
            BudgetModel.end_date >= datetime(fiscal_year, 1, 1, tzinfo=timezone.utc),
        )

    if show_active is not None:
        query = query.filter(budget_year.available() if show_active else ~budget_year.available())

    budgets_orm = query.order_by(BudgetModel.name).all()
    from core.budget_monitoring import statuses
    monitoring = statuses(db, budgets_orm)
    income = budget_income_totals(db, [b.id for b in budgets_orm])
    payments = budget_payment_totals(db, [b.id for b in budgets_orm], income=income)
    result_list: List[BudgetOverviewItem] = []

    for budget in budgets_orm:
        # Verbrauchsberechnungen
        used_amount = None
        usage_percentage = None
        if budget.total_amount is not None and budget.remaining_amount is not None:
            used_amount = budget.total_amount - budget.remaining_amount
            usage_percentage = ((used_amount / budget.total_amount) * 100) if budget.total_amount > 0 else None

        # NEU: Outgoing-Ziel-Berechnungen
        outgoing_percentage = None
        if budget.outgoing_target is not None and budget.outgoing_target > 0:
            outgoing_percentage = (income[budget.id].paid / budget.outgoing_target) * 100

        item = BudgetOverviewItem(
            monitoring=monitoring[budget.id],
            id=budget.id, 
            name=budget.name, 
            total_amount=budget.total_amount,
            outgoing_amount=payments.get(budget.id, {}).get('paid_income_total', 0),
            outstanding_income_amount=payments.get(budget.id, {}).get('open_income_total', 0),
            outstanding_income_count=income[budget.id].outstanding_count,
            unconverted_income_count=income[budget.id].unconverted_count,
            paid_expense_total=payments.get(budget.id, {}).get('paid_expense_total', 0),
            open_expense_total=payments.get(budget.id, {}).get('open_expense_total', 0),
            unconverted_invoice_count=payments.get(budget.id, {}).get('unconverted_invoice_count', 0),
            outgoing_target=budget.outgoing_target,  # NEU
            remaining_amount=budget.remaining_amount,
            used_amount=used_amount, 
            usage_percentage=round(usage_percentage, 2) if usage_percentage is not None else None,
            outgoing_percentage=round(outgoing_percentage, 2) if outgoing_percentage is not None else None,  # NEU
            org_unit_id=budget.org_unit_id, 
            org_unit_name=budget.org_unit.name if budget.org_unit else None,
            start_date=budget.start_date, 
            end_date=budget.end_date, 
            is_active=budget.is_active,
            is_archived=budget.is_archived  # NEU
        )
        result_list.append(item)
    return result_list


@router.get("/summary/accessible-total-budget-amount", response_model=TotalAccessibleAmountSummary)
def get_sum_total_budget_amount_for_user(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),  # Für hierarchische Berechtigungen
    is_treasurer: bool = Depends(has_global_finance_access),  # NEU
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")  # NEU
) -> TotalAccessibleAmountSummary:
    """
    Erweiterte Budget-Summen mit zusätzlichen Statistiken.
    Rückwärtskompatibel: Standardmäßig nur nicht-archivierte Budgets.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return TotalAccessibleAmountSummary(
            sum_of_total_amounts=0.0, 
            count_budgets=0, 
            count_active_budgets=0, 
            count_archived_budgets=0
        )

    base_query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids))
    
    # Gesamtsumme (mit/ohne archivierte)
    if include_archived:
        sum_query = base_query
    else:
        sum_query = base_query.filter(BudgetModel.is_archived == False)
    
    sum_value = sum_query.with_entities(func.sum(BudgetModel.total_amount)).scalar()
    count_budgets = sum_query.count()
    
    # Zusätzliche Statistiken
    count_active = base_query.filter(budget_year.available()).count()
    count_archived = base_query.filter(BudgetModel.is_archived == True).count()
    
    return TotalAccessibleAmountSummary(
        sum_of_total_amounts=sum_value if sum_value is not None else 0.0,
        count_budgets=count_budgets,
        count_active_budgets=count_active,
        count_archived_budgets=count_archived
    )


@router.get("/summary/accessible-total-outgoing-amount", response_model=TotalAccessibleOutgoingSummary)
def get_sum_total_outgoing_amount_for_user(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),  # Für hierarchische Berechtigungen
    is_treasurer: bool = Depends(has_global_finance_access),  # NEU
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")  # NEU
) -> TotalAccessibleOutgoingSummary:
    """
    Erweiterte Outgoing-Summen mit Ziel-Vergleich.
    Rückwärtskompatibel: Standardmäßig nur nicht-archivierte Budgets.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return TotalAccessibleOutgoingSummary(
            sum_of_outgoing_amounts=0.0,
            sum_of_outgoing_targets=0.0,
            outgoing_target_percentage=0.0
        )

    base_query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids))
    
    if not include_archived:
        base_query = base_query.filter(BudgetModel.is_archived == False)
    
    sum_outgoing = base_query.with_entities(func.sum(BudgetModel.outgoing_amount)).scalar()
    sum_targets = base_query.with_entities(func.sum(BudgetModel.outgoing_target)).scalar()
    
    # Prozentuale Zielerfüllung berechnen
    target_percentage = 0.0
    if sum_targets and sum_targets > 0 and sum_outgoing:
        target_percentage = (sum_outgoing / sum_targets) * 100
    
    return TotalAccessibleOutgoingSummary(
        sum_of_outgoing_amounts=sum_outgoing if sum_outgoing is not None else 0.0,
        sum_of_outgoing_targets=sum_targets if sum_targets is not None else 0.0,
        outgoing_target_percentage=round(target_percentage, 2)
    )


# NEU: Budget-Status-Übersicht
@router.get("/summary/budget-status", response_model=BudgetStatusSummary)
def get_budget_status_summary(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access)
) -> BudgetStatusSummary:
    """
    Gibt eine Übersicht über Budget-Status zurück.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return BudgetStatusSummary(
            total_budgets=0, active_budgets=0, archived_budgets=0,
            over_budget_count=0, under_target_outgoing_count=0
        )

    base_query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids))
    
    total_budgets = base_query.count()
    archived_budgets = base_query.filter(BudgetModel.is_archived == True).count()
    
    active_budgets = base_query.filter(budget_year.available()).count()

    # Überbudgetierte (remaining_amount < 0)
    over_budget_count = base_query.filter(
        BudgetModel.remaining_amount < 0,
        BudgetModel.is_archived == False
    ).count()
    
    # Unter Outgoing-Ziel
    under_target_outgoing_count = base_query.filter(
        BudgetModel.outgoing_target != None,
        BudgetModel.outgoing_amount < BudgetModel.outgoing_target,
        BudgetModel.is_archived == False
    ).count()
    
    return BudgetStatusSummary(
        total_budgets=total_budgets,
        active_budgets=active_budgets,
        archived_budgets=archived_budgets,
        over_budget_count=over_budget_count,
        under_target_outgoing_count=under_target_outgoing_count
    )


def _monthly_budget_totals(db, accessible_org_ids, org_unit_id, year, include_archived, *totals):
    if not accessible_org_ids or (org_unit_id is not None and org_unit_id not in accessible_org_ids):
        return []

    # PostgreSQL EXTRACT returns NUMERIC. Both the calendar index and the
    # JSON date fields need integers. Undated budgets have no monthly bucket.
    budget_year = extract('year', BudgetModel.start_date).cast(Integer)
    budget_month = extract('month', BudgetModel.start_date).cast(Integer)
    query = db.query(budget_year.label('year_val'), budget_month.label('month_val'), *totals).filter(
        BudgetModel.org_unit_id.in_(accessible_org_ids),
        budget_month.between(1, 12),
    )
    if not include_archived:
        query = query.filter(BudgetModel.is_archived.is_(False))
    if org_unit_id is not None:
        query = query.filter(BudgetModel.org_unit_id == org_unit_id)
    if year is not None:
        query = query.filter(budget_year == year)
    return query.group_by('year_val', 'month_val').order_by('year_val', 'month_val').all()


@router.get("/budgets-incoming-by-month", response_model=List[Dict[str, Any]])
def get_incoming_budgets_by_month(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),  # Für hierarchische Berechtigungen
    is_treasurer: bool = Depends(has_global_finance_access),  # NEU
    filter_specific_org_unit_id: Optional[int] = Query(None, description="Optional: Auf eine spezifische OE filtern (innerhalb der zugänglichen Hierarchie)"),
    year: Optional[int] = Query(None, description="Jahr für die Aggregation (z.B. 2024)"),
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")  # NEU
) -> List[Dict[str, Any]]:
    """
    Monatliche Budget-Aggregation mit hierarchischen Berechtigungen.
    Rückwärtskompatibel: Standardmäßig nur nicht-archivierte Budgets.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    results = _monthly_budget_totals(
        db, accessible_org_ids, filter_specific_org_unit_id, year, include_archived,
        func.sum(BudgetModel.total_amount).label('sum_total_amount'),
        func.sum(BudgetModel.remaining_amount).label('sum_remaining_amount'),
    )
    return [
        {
            "year": r.year_val, 
            "month_number": r.month_val, 
            "month_name": calendar.month_name[r.month_val], 
            "aggregated_total_amount": r.sum_total_amount,
            "aggregated_remaining_amount": r.sum_remaining_amount
        } 
        for r in results
    ]


@router.get("/budgets-outgoing-by-month", response_model=List[Dict[str, Any]])
def get_outgoing_budgets_by_month(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),  # Für hierarchische Berechtigungen
    is_treasurer: bool = Depends(has_global_finance_access),  # NEU
    filter_specific_org_unit_id: Optional[int] = Query(None, description="Optional: Auf eine spezifische OE filtern (innerhalb der zugänglichen Hierarchie)"),
    year: Optional[int] = Query(None, description="Jahr für die Aggregation (z.B. 2024)"),
    include_archived: Optional[bool] = Query(False, description="Archivierte Budgets einschließen")  # NEU
) -> List[Dict[str, Any]]:
    """
    Monatliche Outgoing-Aggregation mit hierarchischen Berechtigungen.
    Rückwärtskompatibel: Standardmäßig nur nicht-archivierte Budgets.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    results = _monthly_budget_totals(
        db, accessible_org_ids, filter_specific_org_unit_id, year, include_archived,
        func.sum(BudgetModel.outgoing_amount).label('sum_outgoing_amount'),
        func.sum(BudgetModel.outgoing_target).label('sum_outgoing_target'),
    )
    return [
        {
            "year": r.year_val, 
            "month_number": r.month_val, 
            "month_name": calendar.month_name[r.month_val], 
            "aggregated_outgoing_amount": r.sum_outgoing_amount,
            "aggregated_outgoing_target": r.sum_outgoing_target
        }
        for r in results
    ]
# NEU: Outgoing-Target Übersicht
@router.get("/budgets-outgoing-targets", response_model=List[Dict[str, Any]])
def get_outgoing_targets_overview(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_global_finance_access),
    filter_specific_org_unit_id: Optional[int] = Query(None),
    include_archived: Optional[bool] = Query(False)
) -> List[Dict[str, Any]]:
    """
    Übersicht über Outgoing-Ziele vs. tatsächliche Ausgaben.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    accessible_org_ids = get_dashboard_accessible_org_ids(db, user_id, is_treasurer)
    
    if not accessible_org_ids:
        return []

    query = db.query(BudgetModel).filter(
        BudgetModel.org_unit_id.in_(accessible_org_ids),
        BudgetModel.outgoing_target != None,
        BudgetModel.outgoing_target > 0
    )

    if not include_archived:
        query = query.filter(BudgetModel.is_archived == False)

    if filter_specific_org_unit_id is not None:
        if filter_specific_org_unit_id in accessible_org_ids:
            query = query.filter(BudgetModel.org_unit_id == filter_specific_org_unit_id)
        else:
            return []

    budgets = query.all()
    
    result = []
    for budget in budgets:
        target_percentage = 0.0
        if budget.outgoing_target > 0 and budget.outgoing_amount:
            target_percentage = (budget.outgoing_amount / budget.outgoing_target) * 100
        
        result.append({
            "budget_id": budget.id,
            "budget_name": budget.name,
            "outgoing_target": budget.outgoing_target,
            "outgoing_amount": budget.outgoing_amount or 0.0,
            "target_percentage": round(target_percentage, 2),
            "is_over_target": (budget.outgoing_amount or 0) > budget.outgoing_target,
            "is_under_target": (budget.outgoing_amount or 0) < budget.outgoing_target,
            "org_unit_id": budget.org_unit_id
        })
    
    return result
