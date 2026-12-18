"""One shared draft per year. Only a release mutates the live budgets."""
from hashlib import sha256
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import extract, select
from sqlalchemy.orm import Session

from core import budget_year as years
from core.browser_sessions import utcnow
from core.budget_journal import budget_payment_totals
from core.budget_monitoring import policy, policy_view, schedule
from core.financial_access import locked_financial_context
from core.security import require_permission
from database import get_db
from models.audit import AuditEvent
from models.budget import Budget, BudgetPlan
from models.organizational_unit import OrganizationalUnit
from schema.money import Money
from workflows.escalation import BudgetEscalation

router = APIRouter(tags=['Haushaltsplanung'])
manage = [Depends(require_permission('budget.manage'))]
settings = [Depends(require_permission('process.thresholds.manage'))]


class YearSetting(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    enabled: StrictBool


@router.get('/admin/budget-year', dependencies=settings)
def read_setting(db: Session = Depends(get_db)):
    row = years.year_policy(db)
    return dict(enabled=row.enabled, revision=row.revision, current_year=years.today().year)


@router.put('/admin/budget-year', dependencies=settings)
def save_setting(value: YearSetting, request: Request, db: Session = Depends(get_db)):
    _, _, actor = locked_financial_context(db, request, 'process.thresholds.manage')
    row = years.year_policy(db, lock=True)
    if row.revision != value.revision:
        raise HTTPException(409, 'Einstellung inzwischen geändert. Bitte neu laden.')
    year = years.today().year
    if row.enabled != value.enabled:
        row.enabled, row.last_year = value.enabled, year
        row.revision += 1
        if not row.enabled:
            for budget in db.query(Budget).filter(years.in_year(year),
                    Budget.plan_status == 'provisional').order_by(Budget.id).with_for_update():
                if budget.id == row.donation_budget_id:
                    continue
                budget.plan_status = 'carried'
                schedule(db, budget.id, actor_id=actor)
        db.add(AuditEvent(actor_id=actor, entity_type='budget_policy', entity_id=str(row.revision),
            action='budget.year_policy', data={'enabled': value.enabled, 'year': year}))
        db.commit()
    return read_setting(db)


class Row(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: int | None = Field(default=None, gt=0)
    previous_budget_id: int | None = Field(default=None, gt=0)
    name: str = Field(min_length=1, max_length=100)
    org_unit_id: int = Field(gt=0)
    total_amount: Money
    outgoing_target: Money | None = None
    action: Literal['keep', 'delete', 'archive'] = 'keep'


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    fingerprint: str = Field(min_length=64, max_length=64)
    release: StrictBool
    rows: list[Row]


def validate_year(year):
    if not 1900 <= year <= years.today().year + 3:
        raise HTTPException(422, 'Unzulässiges Geschäftsjahr.')


def unit_list(db):
    children = {}
    for unit in db.query(OrganizationalUnit).filter_by(is_archived=False):
        children.setdefault(unit.parent_id, []).append(unit)
    result, seen = [], set()

    def visit(parent=None, depth=0):
        for unit in sorted(children.get(parent, []), key=lambda o: (o.name.casefold(), o.id)):
            if unit.id in seen:
                continue
            seen.add(unit.id)
            result.append(dict(id=unit.id, name=unit.name, depth=depth))
            visit(unit.id, depth + 1)

    visit()
    return result


def definition(item):
    return dict(id=item.id, name=item.name, org_unit_id=item.org_unit_id, plan_status=item.plan_status,
        total_amount=str(item.total_amount), outgoing_target=str(item.outgoing_target) if item.outgoing_target is not None else None,
        previous_budget_id=item.previous_budget_id)


def snapshot(db, year, *, lock=False):
    validate_year(year)
    query = db.query(Budget).filter(Budget.start_date >= years.period(year-1)[0],
        Budget.start_date < years.period(year+1)[0], Budget.retention_purged_at.is_(None)).order_by(Budget.id)
    if lock:
        query = query.populate_existing().with_for_update()
    all_budgets = query.all()
    current = {b.id: b for b in all_budgets if b.start_date.year == year and not b.is_archived}
    previous = {b.id: b for b in all_budgets if b.start_date.year == year - 1}
    plan = db.get(BudgetPlan, year, populate_existing=True)
    fingerprint = sha256(json.dumps([definition(b) | {'archived': b.is_archived} for b in all_budgets],
                                    sort_keys=True).encode()).hexdigest()
    return plan, current, previous, fingerprint


def view(db, year, actor):
    plan, current, previous, fingerprint = snapshot(db, year)
    units = unit_list(db)
    order = {u['id']: index for index, u in enumerate(units)}
    used = years.referenced_ids(db, list(current))
    totals = budget_payment_totals(db, list(previous))
    transferred = set(db.scalars(select(Budget.previous_budget_id).where(
        Budget.target_year == year, Budget.previous_budget_id.is_not(None))))
    prior = []
    for b in previous.values():
        values = totals.get(b.id, {})
        prior.append(definition(b) | dict(paid_expense_total=str(values.get('paid_expense_total', 0)),
            paid_income_total=str(values.get('paid_income_total', 0)), is_archived=b.is_archived, already_transferred=b.id in transferred))
    rows = [definition(b) | dict(can_delete=b.id not in used, action='keep') for b in current.values()]
    rows.sort(key=lambda r: (order.get(r['org_unit_id'], len(order)), r['name'].casefold(), r['id']))
    now = years.today().year
    return dict(year=year, current_year=now, actor_id=actor, units=units, previous=prior, rows=rows,
        monitoring=policy_view(policy(db)), revision=plan.revision if plan else 0,
        draft=plan.draft if plan and year >= now else None, fingerprint=fingerprint)


@router.get('/budget-plans/years', dependencies=manage)
def list_years(db: Session = Depends(get_db)):
    current = years.today().year
    years_present = {int(y) for y in db.scalars(select(extract('year', Budget.start_date)).distinct()) if y}
    return {'current_year': current, 'years': sorted(years_present | set(range(current-1, current+4)), reverse=True)}


@router.get('/budget-plans/{year}', dependencies=manage)
def load_plan(year: int, db: Session = Depends(get_db), token=Depends(require_permission('budget.manage'))):
    from models.user import User
    if years.ensure_year(db):
        db.commit()
    return view(db, year, User.get_internal_id_by_keycloak_id(db, token['sub']))


def validate_rows(db, rows, current, previous):
    units = {u['id'] for u in unit_list(db)}
    rules = years.year_policy(db)
    used = years.referenced_ids(db, list(current))
    names, sources, ids = set(), set(), set()
    for r in rows:
        item = current.get(r.id)
        if r.id is not None:
            if not item or r.id in ids or r.previous_budget_id != item.previous_budget_id:
                raise HTTPException(409, 'Budget oder Vorjahresbezug nicht mehr aktuell. Bitte neu laden.')
            ids.add(r.id)
        if r.action != 'keep':
            if item:
                years.require_replaceable(rules, item)
            if not item or (r.action == 'delete' and r.id in used):
                raise HTTPException(409, 'Das Budget wird bereits verwendet. Nur Archivierung möglich.')
            continue
        if r.org_unit_id not in units:
            raise HTTPException(422, 'Bitte eine aktive Organisationseinheit wählen.')
        key = (r.org_unit_id, years.same_name(r.name))
        if key in names:
            raise HTTPException(422, f'„{r.name}“ kommt in einer Organisationseinheit mehrfach vor.')
        names.add(key)
        if r.previous_budget_id is not None:
            source = previous.get(r.previous_budget_id)
            if r.previous_budget_id in sources or (not item and (not source or source.is_archived)):
                raise HTTPException(409, 'Ein Vorjahresbudget wurde bereits übernommen oder archiviert.')
            sources.add(r.previous_budget_id)
    if ids != current.keys():
        raise HTTPException(409, 'Der Plan enthält nicht mehr alle Budgets. Bitte neu laden.')


def release(db, year, actor, rows, current, previous):
    for row in rows:
        item = current.get(row.id)
        create = item is None
        if row.action == 'delete':
            db.delete(item)
            continue
        if row.action == 'archive':
            item.is_archived = True
            schedule(db, item.id, actor_id=actor)
            continue
        if create:
            if row.previous_budget_id:
                item, created = years.successor(db, previous[row.previous_budget_id], year, 'released')
                if not created:
                    raise HTTPException(409, 'Das Budget ist bereits übertragen. Bitte neu laden.')
            else:
                start, end = years.period(year)
                item = Budget(start_date=start, end_date=end, total_amount=0, remaining_amount=0,
                              outgoing_amount=0, plan_status='released')
                db.add(item)
        before = None if create else definition(item)
        if not create and item.plan_status == 'released' and (
                item.name, item.org_unit_id, item.total_amount, item.outgoing_target
        ) == (row.name, row.org_unit_id, row.total_amount, row.outgoing_target):
            continue
        if item.description == item.name:
            item.description = row.name
        item.remaining_amount += row.total_amount - item.total_amount
        item.name, item.org_unit_id, item.total_amount = row.name, row.org_unit_id, row.total_amount
        item.outgoing_target, item.plan_status = row.outgoing_target, 'released'
        db.flush()
        db.expire(item, ['org_unit'])
        schedule(db, item.id, actor_id=actor)
        db.add(AuditEvent(actor_id=actor, entity_type='budget', entity_id=str(item.id),
            action='budget.released', data={'before': before, 'after': definition(item)}))
        BudgetEscalation(db=db, budget=item, user_id=actor).notifyResponsible(is_creation=create)
    db.flush()
    years.follow_rules(db, year)


@router.put('/budget-plans/{year}', dependencies=manage)
def save_plan(year: int, value: ChangeSet, request: Request, db: Session = Depends(get_db)):
    _, _, actor = locked_financial_context(db, request, 'budget.manage')
    years.editable(year)
    years.year_policy(db, lock=True)
    years.ensure_year(db)
    plan, current, previous, fingerprint = snapshot(db, year, lock=True)
    if value.revision != (plan.revision if plan else 0) or value.fingerprint != fingerprint:
        raise HTTPException(409, 'Budgets oder Entwurf wurden inzwischen geändert. Bitte neu laden und prüfen.')
    validate_rows(db, value.rows, current, previous)
    if not plan:
        plan = BudgetPlan(year=year, revision=0)
        db.add(plan)
    plan.revision += 1
    plan.updated_by, plan.updated_at = actor, utcnow()
    if value.release:
        release(db, year, actor, value.rows, current, previous)
        plan.draft = None
    else:
        plan.draft = dict(rows=[r.model_dump(mode='json') for r in value.rows],
                          base=[definition(b) for b in current.values()], fingerprint=fingerprint)
    db.add(AuditEvent(actor_id=actor, entity_type='budget_plan', entity_id=str(year),
        action='budget.plan_released' if value.release else 'budget.plan_saved',
        data=dict(revision=plan.revision, rows=[r.model_dump(mode='json') for r in value.rows])))
    db.commit()
    return view(db, year, actor)
