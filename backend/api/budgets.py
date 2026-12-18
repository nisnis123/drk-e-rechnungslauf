"""
API-Endpunkte für die Budgetverwaltung
Ermöglicht das Erstellen, Abrufen, Aktualisieren und Löschen von Budgets
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Path
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.exc import IntegrityError
from sqlalchemy import extract, or_
from core import budget_year
from math import ceil
from workflows.escalation import BudgetEscalation
from database import get_db
from core.budget_search import search_budgets
from models.budget import Budget as BudgetModel
from models.user import User as UserModel
from models.invoice import Invoice as InvoiceModel
from models.audit import BudgetEntry
from schema.budget import (
    Budget, BudgetCreate, BudgetUpdate, BudgetList, BudgetCopyRequest, BudgetCopyResult
)
from core.security import valid_access_token, get_current_user_accessible_org_ids, has_role, require_permission


router = APIRouter(
    prefix="/budgets",
    dependencies=[Depends(require_permission("budget.read"))],
    tags=["budgets"],
    responses={404: {"description": "Not found"}},
)

@router.post("/", response_model=Budget, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_permission("budget.manage"))])
def create_budget(
    budget_data: BudgetCreate,
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    """
    Erstellt ein neues Budget. Die org_unit_id muss für den Benutzer zugänglich sein.
    """
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    if not is_treasurer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur der Kassierer kann Budgets erstellen.",
        )
    if budget_data.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Die angegebene Organisationseinheit ist für diesen Benutzer nicht zugänglich.",
        )

    budget_year.editable(budget_data.start_date.year)
    rules = budget_year.year_policy(db, lock=True)
    budget_year.ensure_year(db)
    if budget_data.end_date.year != budget_data.start_date.year:
        raise HTTPException(422, 'Ein Budget muss innerhalb eines Geschäftsjahres liegen.')
    if db.query(BudgetModel).filter(budget_year.in_year(budget_data.start_date.year),
            BudgetModel.org_unit_id == budget_data.org_unit_id, BudgetModel.name == budget_data.name,
            BudgetModel.previous_budget_id.is_not(None)).first():
        raise HTTPException(409, 'Dieses Budget ist bereits übernommen. Bitte die Sammelbearbeitung verwenden.')
    from core.budget_monitoring import validate_exemption, schedule
    validate_exemption(budget_data.monitoring_enabled, budget_data.monitoring_reason, budget_data.monitoring_reference)
    try:
        db_budget = BudgetModel(
            monitoring_enabled=budget_data.monitoring_enabled,
            monitoring_reason=budget_data.monitoring_reason,
            monitoring_reference=budget_data.monitoring_reference,
            name=budget_data.name,
            description=budget_data.description,
            total_amount=budget_data.total_amount,
            remaining_amount=budget_data.total_amount,
            outgoing_amount=0,
            outgoing_target=budget_data.outgoing_target,  # NEU: outgoing_target setzen
            start_date=budget_data.start_date,
            end_date=budget_data.end_date,
            org_unit_id=budget_data.org_unit_id,
            notes=budget_data.notes,
            color=budget_data.color,
            is_archived=False,  # NEU: Standardmäßig nicht archiviert
        )
        
        db.add(db_budget)
        db.flush()
        budget_year.update_donation_budget(db, rules, db_budget, budget_data, user_id)
        escalation = BudgetEscalation(db=db, budget=db_budget, user_id=user_id)
        escalation.notifyResponsible(is_creation=True)
        schedule(db, db_budget.id, actor_id=user_id)
        if not db_budget.monitoring_enabled:
            from core.budget_monitoring import notify_exemption
            notify_exemption(db, db_budget, user_id)
        db.commit()
        db.refresh(db_budget)
        db_budget.is_donation_default = db_budget.id == rules.donation_budget_id
        return db_budget

    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fehler beim Erstellen des Budgets. Überprüfen Sie die Eingabedaten.",
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Erstellen des Budgets: {str(e)}",
        )

@router.get("/", response_model=BudgetList)
def get_budgets(
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    page: int = Query(1, description="Seite", ge=1),
    page_size: int = Query(10, description="Einträge pro Seite", ge=1, le=100),
    fiscal_year: Optional[int] = Query(None, ge=1900, le=9998),
    is_active: Optional[bool] = Query(None, description="Filter nach aktiven Budgets"),
    is_archived: Optional[bool] = Query(None, description="Filter nach archivierten Budgets"),
    filter_specific_org_unit_id: Optional[int] = Query(None, description="Filter nach spezifischer Organisationseinheit (innerhalb der zugänglichen)"),
    min_amount: Optional[float] = Query(None, description="Mindestbetrag (total_amount)"),
    max_amount: Optional[float] = Query(None, description="Höchstbetrag (total_amount)"),
    search: Optional[str] = Query(None, description="Suche nach Name, B-Nummer, Organisationseinheit oder Beschreibung"),
     is_treasurer: bool = Depends(has_role("treasurer")),
     is_secretary: bool = Depends(has_role("secretary")) 
     
):
    if budget_year.ensure_year(db):
        db.commit()
    if not is_treasurer and not is_secretary:
        if not accessible_org_ids:
            return BudgetList(total=0, items=[], page=1, page_size=page_size, pages=1)

        query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids))
    else:
        query = db.query(BudgetModel) 
    # Archivierungsfilter
    if is_archived is not None:
        query = query.filter(BudgetModel.is_archived == is_archived)
  
    if fiscal_year is not None:
        query = query.filter(budget_year.in_year(fiscal_year))
    if is_active is not None:
        query = query.filter(budget_year.available() if is_active else ~budget_year.available())
   
    if filter_specific_org_unit_id is not None:
        if filter_specific_org_unit_id in accessible_org_ids:
            query = query.filter(BudgetModel.org_unit_id == filter_specific_org_unit_id)
        else:
            return BudgetList(total=0, items=[], page=1, page_size=page_size, pages=1)

    if min_amount is not None:
        query = query.filter(BudgetModel.total_amount >= min_amount)
    if max_amount is not None:
        query = query.filter(BudgetModel.total_amount <= max_amount)
    query = search_budgets(query, search, description=True)

    total = query.count()
    skip = (page - 1) * page_size
    budgets = query.options(selectinload(BudgetModel.org_unit)).order_by(BudgetModel.name, BudgetModel.id).offset(skip).limit(page_size).all()

    donation_id = budget_year.year_policy(db).donation_budget_id
    for budget in budgets:
        budget.is_donation_default = budget.id == donation_id
        budget.org_unit_name = budget.org_unit.name if budget.org_unit else None

    return BudgetList(
        total=total,
        items=budgets,
        page=page,
        page_size=page_size,
        pages=ceil(total / page_size) if total > 0 else 1,
    )


@router.get("/journal-years")
def journal_years(
    budget_id: Optional[int] = Query(None, gt=0),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
):
    """Year picker for readers, including archived budgets and visible transfers."""
    if budget_year.ensure_year(db):
        db.commit()
    current = budget_year.today().year
    year = extract("year", BudgetModel.start_date)
    visible = db.query(year).filter(BudgetModel.org_unit_id.in_(accessible_org_ids),
                                    BudgetModel.start_date.isnot(None))
    if budget_id is None:
        years = {int(value) for value, in visible.distinct()}
        linked = {}
    else:
        rows = visible.with_entities(BudgetModel.id, BudgetModel.previous_budget_id, year).all()
        years = {int(value) for _, _, value in rows}
        linked = budget_year.linked_journal_budgets(rows, budget_id)
    return dict(current_year=current, years=sorted(years | {current, current - 1}, reverse=True),
                linked_budgets=linked)


@router.get("/{budget_id}", response_model=Budget)
def get_budget(
    budget_id: int = Path(..., description="ID des Budgets"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids)
):
    """
    Gibt ein einzelnes Budget anhand seiner ID zurück.
    Der Benutzer muss Zugriff auf die zugehörige Organisationseinheit haben.
    """
    budget = db.query(BudgetModel).filter(BudgetModel.id == budget_id).first()
    
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget nicht gefunden")
    
    if budget.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung für dieses Budget.",
        )
    
    # org_unit_name für Response setzen
    budget.is_donation_default = budget.id == budget_year.year_policy(db).donation_budget_id
    budget.org_unit_name = Budget.get_org_unit_name(db, budget.org_unit_id)
    
    return budget
# Verbesserte update_budget Funktion mit org_unit_name
@router.put("/{budget_id}", response_model=Budget, dependencies=[Depends(require_permission("budget.manage"))])
def update_budget(
    budget_id: int = Path(..., description="ID des Budgets"),
    token_data: dict = Depends(valid_access_token),
    budget_data: BudgetUpdate = None,
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])
    if not is_treasurer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur der Kassierer kann Budgets aktualisieren.",
        )
    rules = budget_year.year_policy(db, lock=True)
    budget_year.ensure_year(db)
    budget = db.query(BudgetModel).filter(BudgetModel.id == budget_id).populate_existing().with_for_update().first()

    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget nicht gefunden")

    if budget.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung, dieses Budget zu aktualisieren (aktuelle OE nicht zugänglich).",
        )

    budget_year.require_editable(budget)
    update_data = budget_data.model_dump(exclude_unset=True, exclude={'is_donation_default', 'expected_donation_budget_id'})
    if not update_data and budget_data.is_donation_default is not None:
        budget_year.update_donation_budget(db, rules, budget, budget_data, user_id)
        db.commit()
        db.refresh(budget)
        budget.is_donation_default = budget.id == rules.donation_budget_id
        budget.org_unit_name = Budget.get_org_unit_name(db, budget.org_unit_id)
        return budget
    if budget.plan_status != 'released':
        raise HTTPException(409, 'Dieses Budget bitte in der Sammelbearbeitung planen und freigeben.')
    if any(d and d.year != budget.start_date.year for d in (budget_data.start_date, budget_data.end_date)):
        raise HTTPException(422, 'Das Geschäftsjahr eines Budgets kann nicht geändert werden.')
    if budget_data.org_unit_id is not None and budget_data.org_unit_id != budget.org_unit_id:
        if budget_data.org_unit_id not in accessible_org_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Die neue Organisationseinheit ist für diesen Benutzer nicht zugänglich.",
            )
    if budget.retention_purged_at:
        raise HTTPException(409, "Das Buchungsjournal wurde nach Fristablauf gelöscht. Dieses Budget bleibt unveränderlich archiviert.")
    
    # Validierung: remaining_amount ist nicht editierbar (wird über Rechnungen berechnet)
    from core.budget_monitoring import validate_exemption, schedule
    validate_exemption(update_data.get('monitoring_enabled', budget.monitoring_enabled),
                      update_data.get('monitoring_reason', budget.monitoring_reason),
                      update_data.get('monitoring_reference', budget.monitoring_reference))
    monitoring_before = {key: getattr(budget, key) for key in ('total_amount', 'monitoring_enabled', 'monitoring_reason', 'monitoring_reference')}

    
    if "remaining_amount" in update_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="remaining_amount kann nicht manuell gesetzt werden. Dieser wird automatisch aus den zugeordneten Eingangsrechnungen berechnet.",
        )
    
    # outgoing_amount ist zwar nicht editierbar, aber es könnte theoretisch im Update-Schema stehen
    # Wir entfernen es einfach aus den Updates, ohne Fehler zu werfen
    if "outgoing_amount" in update_data:
        del update_data["outgoing_amount"]

    # WICHTIG: Alte Werte VOR der Aktualisierung merken
    old_total = budget.total_amount
    old_remaining = budget.remaining_amount
    
    # Spezielle Behandlung für total_amount Änderungen
    if "total_amount" in update_data and update_data["total_amount"] is not None:
        new_total = update_data["total_amount"]
        
        if old_total is not None and old_remaining is not None:
            # Berechne den bereits verbrauchten Betrag (absolut, nicht proportional!)
            used_amount = old_total - old_remaining
            # Neuer remaining_amount = neuer total_amount - bereits verbrauchter Betrag
            new_remaining = new_total - used_amount
            
            # total_amount setzen
            budget.total_amount = new_total
            # remaining_amount entsprechend anpassen
            budget.remaining_amount = new_remaining
            
            # total_amount aus update_data entfernen, da wir es manuell gesetzt haben
            del update_data["total_amount"]
        else:
            # Falls noch keine Rechnungen gebucht wurden oder Daten inkonsistent sind
            budget.total_amount = new_total
            budget.remaining_amount = new_total
            del update_data["total_amount"]

    # Aktualisierung der restlichen erlaubten Felder
    for key, value in update_data.items():
        if value is not None:
            setattr(budget, key, value)

    budget_year.update_donation_budget(db, rules, budget, budget_data, user_id)
    if budget.id == rules.donation_budget_id and not budget_year.bookable(budget):
        raise HTTPException(409, 'Bitte zuerst das Standardbudget für Spenden ändern oder die Zuordnung entfernen.')
    try:
        db.flush()
        
        # org_unit_name für Response setzen
        budget.org_unit_name = Budget.get_org_unit_name(db, budget.org_unit_id)
        escalation = BudgetEscalation(db=db, budget=budget, user_id=user_id)
        escalation.notifyResponsible(is_creation=False)
        from models.audit import AuditEvent
        db.add(AuditEvent(actor_id=user_id, entity_type='budget', entity_id=str(budget.id), action='budget.updated',
            data={'before': {k: str(v) for k,v in monitoring_before.items()},
                  'after': {k: str(getattr(budget,k)) for k in monitoring_before}}))
        schedule(db, budget.id, actor_id=user_id)
        if any(str(getattr(budget, k)) != str(monitoring_before[k]) for k in ('monitoring_enabled','monitoring_reason','monitoring_reference')):
            from core.budget_monitoring import notify_exemption
            notify_exemption(db, budget, user_id)
        db.commit()
        db.refresh(budget)
        budget.is_donation_default = budget.id == rules.donation_budget_id

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fehler beim Aktualisieren des Budgets. Überprüfen Sie die Eingabedaten.",
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Aktualisieren des Budgets: {str(e)}",
        )
        
    return budget

@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_permission("budget.manage"))])
def delete_budget(
    budget_id: int = Path(..., description="ID des Budgets"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids)
):
    rules = budget_year.year_policy(db, lock=True)
    budget = db.query(BudgetModel).filter(BudgetModel.id == budget_id).populate_existing().with_for_update().first()

    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget nicht gefunden")

    if budget.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung, dieses Budget zu löschen.",
        )
    
    budget_year.require_editable(budget)
    budget_year.require_replaceable(rules, budget)
    invoice_count = db.query(InvoiceModel).filter(InvoiceModel.budget_id == budget_id).count()
    if db.query(BudgetEntry).filter_by(budget_id=budget_id).first():
        raise HTTPException(409, "Ein Budget mit Buchungsverlauf kann nur archiviert werden.")
    if invoice_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Diesem Budget sind {invoice_count} Rechnungen zugeordnet. Zuordnungen müssen zuerst entfernt werden.",
        )
    
    if budget_year.referenced_ids(db, [budget.id]):
        raise HTTPException(409, 'Ein bereits verwendetes Budget kann nur archiviert werden.')
    db.delete(budget)
    db.commit()
    return None


# NEU: Separate API-Endpunkte für Archivierung und Reaktivierung (Alternative)
@router.patch("/{budget_id}/archive", response_model=Budget, dependencies=[Depends(require_permission("budget.manage"))])
def archive_budget_simple(
    budget_id: int = Path(..., description="ID des Budgets"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    """
    Archiviert ein Budget (einfache Version ohne Request Body).
    """
    if not is_treasurer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur der Kassierer kann Budgets archivieren.",
        )

    rules = budget_year.year_policy(db, lock=True)
    budget = db.query(BudgetModel).filter(BudgetModel.id == budget_id).populate_existing().with_for_update().first()
    
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget nicht gefunden")
    
    if budget.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung für dieses Budget.",
        )
    
    budget_year.require_editable(budget)
    budget_year.require_replaceable(rules, budget)
    if budget.is_archived:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Budget ist bereits archiviert.",
        )
    
    try:
        budget.is_archived = True
        from core.budget_monitoring import schedule
        schedule(db, budget.id)
        db.commit()
        db.refresh(budget)
        
        budget.org_unit_name = Budget.get_org_unit_name(db, budget.org_unit_id)
        return budget
        
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Archivieren des Budgets: {str(e)}",
        )

@router.patch("/{budget_id}/reactivate", response_model=Budget, dependencies=[Depends(require_permission("budget.manage"))])
def reactivate_budget(
    budget_id: int = Path(..., description="ID des Budgets"),
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    """
    Reaktiviert ein archiviertes Budget.
    """
    if not is_treasurer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur der Kassierer kann Budgets reaktivieren.",
        )
    
    budget = db.query(BudgetModel).filter(BudgetModel.id == budget_id).populate_existing().with_for_update().first()
    
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget nicht gefunden")
    
    if budget.org_unit_id not in accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine Berechtigung für dieses Budget.",
        )
    
    budget_year.require_editable(budget)
    if not budget.is_archived:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Budget ist nicht archiviert und kann daher nicht reaktiviert werden.",
        )
    if budget.retention_purged_at:
        raise HTTPException(409, "Das Buchungsjournal wurde nach Fristablauf gelöscht. Bitte ein neues Budget anlegen.")
    
    try:
        budget.is_archived = False
        from core.budget_monitoring import schedule
        schedule(db, budget.id)
        db.commit()
        db.refresh(budget)
        
        # Org unit name setzen für Response
        budget.org_unit_name = Budget.get_org_unit_name(db, budget.org_unit_id)
        
        return budget
        
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unerwarteter Fehler beim Reaktivieren des Budgets: {str(e)}",
        )
@router.post("/copy-year", response_model=BudgetCopyResult, dependencies=[Depends(require_permission("budget.manage"))])
def copy_budgets_to_new_year(
    copy_request: BudgetCopyRequest,
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    """
    Kopiert Budgets aus einem Quelljahr in ein Zieljahr.
    
    - Sucht alle gültigen Budgets aus dem Quelljahr
    - Erstellt neue Budgets für das Zieljahr mit denselben Grundeinstellungen
    - Verbrauchswerte (remaining_amount, outgoing_amount) werden zurückgesetzt
    - Nur für Kassierer verfügbar
    """
    
    if not is_treasurer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nur der Kassierer kann Budgets kopieren.",
        )
    
    if not accessible_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Keine zugänglichen Organisationseinheiten gefunden.",
        )
    
    year = copy_request.target_year
    budget_year.editable(year)
    if year <= copy_request.source_year:
        raise HTTPException(422, 'Das Zieljahr muss nach dem Quelljahr liegen.')
    budget_year.year_policy(db, lock=True)
    budget_year.ensure_year(db)
    sources = find_budgets_for_year(db, copy_request.source_year, accessible_org_ids,
                                    copy_request.copy_active_only, copy_request.copy_archived)
    result = BudgetCopyResult(source_year=copy_request.source_year, target_year=year,
        budgets_found=len(sources), budgets_copied=0, budgets_skipped=0, copied_budgets=[], errors=[])
    for source in sources:
        target, created = budget_year.successor(db, source, year, 'released')
        if not created:
            result.budgets_skipped += 1
            if target.plan_status != 'released':
                result.errors.append(f'„{target.name}“ ist bereits übernommen. In der Sammelbearbeitung planen und freigeben.')
            continue
        result.budgets_copied += 1
        result.copied_budgets.append(dict(source_id=source.id, new_id=target.id, name=target.name,
            total_amount=target.total_amount, org_unit_id=target.org_unit_id,
            start_date=target.start_date.isoformat(), end_date=target.end_date.isoformat()))
    budget_year.follow_rules(db, year)
    db.commit()
    return result


def find_budgets_for_year(db, year, accessible_org_ids, active_only=True, include_archived=False):
    start, end = budget_year.period(year)
    query = db.query(BudgetModel).filter(BudgetModel.org_unit_id.in_(accessible_org_ids),
                                         BudgetModel.retention_purged_at.is_(None))
    if active_only:
        query = query.filter(BudgetModel.start_date <= end, BudgetModel.end_date >= start)
    else:
        query = query.filter(or_(budget_year.in_year(year), BudgetModel.end_date.between(start, end)))
    if not include_archived:
        query = query.filter(BudgetModel.is_archived.is_(False))
    return query.order_by(BudgetModel.id).with_for_update().all()
