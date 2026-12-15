"""Admin/treasurer retention controls; all writes are revision checked."""
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from core import budget_year, retention
from core.invoice_ids import canonical_uuid
from core.browser_sessions import utcnow
from core.financial_access import locked_financial_context
from core.provisioning import security_event
from core.security import require_permission
from database import get_db
from core.budget_search import search_budgets
from models.budget import Budget
from models.retention import RetentionHold, RetentionRun

router = APIRouter(prefix="/admin/retention", tags=["Aufbewahrung und Löschung"],
                   dependencies=[Depends(require_permission("retention.manage"))])


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=1)


class Years(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoices: int = Field(ge=retention.DEFAULT_YEARS["invoices"], le=100)
    ledger: int = Field(ge=retention.DEFAULT_YEARS["ledger"], le=100)
    correspondence: int = Field(ge=retention.DEFAULT_YEARS["correspondence"], le=100)


class Policy(Revision):
    enabled: bool
    years: Years


class Hold(Revision):
    scope: Literal["all", "year", "invoice", "budget", "inbox", "outbox"]
    target_id: str = Field(max_length=100)
    kind: Literal["examination", "dispute"]
    reason: str = Field(min_length=5, max_length=500)


class Release(Revision):
    reason: str = Field(min_length=5, max_length=500)


def edit_context(db, request, revision):
    _, _, actor = locked_financial_context(db, request, "retention.manage")
    policy = retention.configuration(db, locked=True)
    if policy.revision != revision:
        raise HTTPException(409, "Löschregeln oder Sperren wurden geändert. Bitte neu laden.")
    return policy, actor


def public(db, policy):
    holds = db.query(RetentionHold).filter(RetentionHold.released_at.is_(None)).order_by(RetentionHold.created_at.desc()).all()
    runs = db.query(RetentionRun).order_by(RetentionRun.created_at.desc(), RetentionRun.id).limit(20).all()
    return {"revision": policy.revision, "enabled": policy.enabled, "years": policy.years,
        "defaults": retention.DEFAULT_YEARS, "last_run_at": policy.last_run_at,
        "next_run_at": policy.next_run_at, "last_error": policy.last_error,
        "holds": [{"id": h.id, "scope": h.scope, "target_id": h.target_id, "kind": h.kind,
            "reason": h.reason, "created_at": h.created_at, "created_by": h.created_by} for h in holds],
        "runs": [{"id": r.id, "created_at": r.created_at, "kind": r.kind,
            "examined": r.examined, "deleted": r.deleted, "blocked": r.blocked,
            "policy_revision": r.policy_revision} for r in runs]}


@router.get("")
def read(db: Session = Depends(get_db)):
    return public(db, retention.configuration(db))


def ledger_budgets(db):
    return retention.query_for(db, "ledger").with_entities(Budget.id, Budget.name, Budget.start_date)


def budget_option(row):
    year = f" · {row.start_date.year}" if row.start_date else ""
    return {"id": row.id, "name": row.name or "Budget", "subtitle": f"B{row.id}{year}"}


@router.get("/budgets")
def find_budgets(search: str = Query("", max_length=100), db: Session = Depends(get_db)):
    query = search_budgets(ledger_budgets(db), search, organization=False)
    return {"items": [budget_option(row) for row in query.order_by(Budget.name, Budget.id).limit(25)]}


@router.get("/budgets/{budget_id}")
def resolve_budget(budget_id: int, db: Session = Depends(get_db)):
    row = ledger_budgets(db).filter(Budget.id == budget_id).first()
    if not row:
        raise HTTPException(404, "Budget nicht verfügbar.")
    return budget_option(row)


def hold_budgets(db):
    # A budget can still protect invoices and mail after its journal was purged.
    return db.query(Budget.id, Budget.name, Budget.start_date, Budget.is_archived,
                    Budget.retention_purged_at, budget_year.available().label("bookable"))


def hold_budget_option(row):
    option = budget_option(row)
    status = "Archiviert" if row.is_archived else "Buchbar" if row.bookable else "Nicht buchbar"
    option["subtitle"] += f" · {status}"
    if row.retention_purged_at:
        option["subtitle"] += " · Buchungsjournal bereits gelöscht"
    return option


@router.get("/hold-budgets")
def find_hold_budgets(search: str = Query("", max_length=100), db: Session = Depends(get_db)):
    query = search_budgets(hold_budgets(db), search, organization=False)
    return {"items": [hold_budget_option(row) for row in query.order_by(Budget.name, Budget.id).limit(25)]}


@router.get("/hold-budgets/{budget_id}")
def resolve_hold_budget(budget_id: int, db: Session = Depends(get_db)):
    row = hold_budgets(db).filter(Budget.id == budget_id).first()
    if not row:
        raise HTTPException(404, "Budget nicht verfügbar.")
    return hold_budget_option(row)


@router.put("")
def save(value: Policy, request: Request, db: Session = Depends(get_db)):
    policy, actor = edit_context(db, request, value.revision)
    before = {"enabled": policy.enabled, "years": policy.years}
    policy.enabled, policy.years = value.enabled, value.years.model_dump()
    policy.revision += 1
    policy.scan_kind, policy.scan_after, policy.next_run_at = 0, None, None
    security_event(db, "retention.policy_updated", actor_id=actor,
        details={"before": before, "enabled": policy.enabled, "years": policy.years, "revision": policy.revision})
    db.commit()
    return public(db, policy)


@router.post("/standard")
def standard(value: Revision, request: Request, db: Session = Depends(get_db)):
    policy, actor = edit_context(db, request, value.revision)
    before = policy.years
    policy.years = dict(retention.DEFAULT_YEARS)
    policy.revision += 1
    policy.scan_kind, policy.scan_after, policy.next_run_at = 0, None, None
    security_event(db, "retention.standard_adopted", actor_id=actor,
                   details={"before": before, "years": policy.years, "revision": policy.revision})
    db.commit()
    return public(db, policy)


def invoice_target(value: str) -> str:
    try:
        return canonical_uuid(value)
    except ValueError:
        raise HTTPException(422, "Eine gültige Rechnungs-UUID angeben.") from None


@router.get("/preview")
def preview(kind: Literal["ledger", "invoices", "inbox", "outbox"] = "invoices",
            after: str | None = Query(None, max_length=100), target: str | None = Query(None, max_length=100),
            db: Session = Depends(get_db)):
    if kind == "ledger" and any(v and (not v.isascii() or not v.isdecimal() or len(v) > 18) for v in (after, target)):
        raise HTTPException(422, "Eine numerische ID angeben.")
    if kind == "invoices":
        after, target = (invoice_target(value) if value else None for value in (after, target))
    policy = retention.configuration(db)
    rows = retention.rows(db, kind, after, 26, target)
    return {"revision": policy.revision, "items": [retention.assess(db, kind, row, policy) for row in rows[:25]],
            "next": str(rows[24].id) if len(rows) > 25 else None}


@router.post("/holds", status_code=201)
def hold(value: Hold, request: Request, db: Session = Depends(get_db)):
    policy, actor = edit_context(db, request, value.revision)
    target, reason = value.target_id.strip(), value.reason.strip()
    if len(reason) < 5:
        raise HTTPException(422, "Bitte eine nachvollziehbare Begründung angeben.")
    if value.scope == "all":
        target = "*"
    elif value.scope == "year":
        if not target.isascii() or not target.isdecimal() or not 1900 <= int(target) <= 9999:
            raise HTTPException(422, "Bitte ein gültiges Kalenderjahr angeben.")
        target = str(int(target))
    else:
        kind = next(k for k, scope in retention.SCOPES.items() if scope == value.scope)
        if kind == "ledger":
            if not target.isascii() or not target.isdecimal() or len(target) > 18:
                raise HTTPException(422, "Eine gültige ID angeben.")
            target = str(int(target))
        if kind == "invoices":
            target = invoice_target(target)
        if db.get(retention.MODELS[kind], int(target) if kind == "ledger" else target) is None:
            raise HTTPException(404, "Der zu sperrende Datensatz wurde nicht gefunden oder bereits gelöscht.")
    row = RetentionHold(id=str(uuid4()), scope=value.scope, target_id=target, kind=value.kind,
        reason=reason, created_by=actor, created_at=utcnow())
    db.add(row)
    policy.revision += 1
    security_event(db, "retention.hold_created", actor_id=actor, target_id=row.id,
        details={"scope": row.scope, "target_id": target, "kind": row.kind, "reason": reason})
    db.commit()
    return public(db, policy)


@router.post("/holds/{hold_id}/release")
def release(hold_id: str, value: Release, request: Request, db: Session = Depends(get_db)):
    policy, actor = edit_context(db, request, value.revision)
    row = db.get(RetentionHold, hold_id)
    if not row or row.released_at is not None:
        raise HTTPException(409, "Diese Sperre ist nicht mehr aktiv.")
    if len(value.reason.strip()) < 5:
        raise HTTPException(422, "Bitte den Abschluss der Prüfung oder des Streitfalls begründen.")
    row.released_at, row.released_by, row.release_reason = utcnow(), actor, value.reason.strip()
    policy.revision += 1
    policy.scan_kind, policy.scan_after, policy.next_run_at = 0, None, None
    security_event(db, "retention.hold_released", actor_id=actor, target_id=row.id, details={"reason": row.release_reason})
    db.commit()
    return public(db, policy)


@router.post("/run")
def run(value: Revision, request: Request, db: Session = Depends(get_db)):
    policy, actor = edit_context(db, request, value.revision)
    if not policy.enabled:
        raise HTTPException(409, "Die Löschroutine zuerst in den Einstellungen aktivieren.")
    security_event(db, "retention.run_requested", actor_id=actor, details={"revision": policy.revision})
    return retention.run_batch(db, force=True)
