"""Configuration, scoped status previews and explicit board approvals."""
from core.board import board_name
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session
from core.invoice_ids import InvoiceId
from core.access import finance_org_ids
from core.browser_sessions import get_configuration, utcnow
from core.security import valid_access_token, require_permission, get_accessible_invoice
from core.invoice_integrity import check_revision, require_open
from core import budget_monitoring as control
from database import get_db
from models.budget import Budget
from models.budget_monitoring import BudgetMonitoringPolicy, BudgetLimitApproval
from models.invoice import Invoice
from models.user import User
from models.audit import AuditEvent, BudgetEntry
from core.budget_distribution import amounts

router = APIRouter(tags=['Budgetüberwachung'])


class PolicyPreview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    enabled: bool = True
    yellow_enabled: bool = True
    orange_enabled: bool = True
    red_enabled: bool = True
    yellow: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    orange: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    red: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    zero_limit: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    # Older clients already send the reason with the read-only preview.
    reason: str = Field(default='', max_length=1000)

    @model_validator(mode='after')
    def ordered(self):
        if not self.yellow < self.orange < self.red:
            raise ValueError('Die Prozentgrenzen müssen positiv und aufsteigend sein.')
        return self


class PolicyUpdate(PolicyPreview):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=1000)


def configuration(db, value):
    get_configuration(db, locked=True)
    rules = control.policy(db, locked=True)
    if value.revision != rules.revision:
        raise HTTPException(409, 'Die Regeln wurden inzwischen geändert. Bitte neu laden.')
    return rules


@router.get('/admin/budget-monitoring', dependencies=[Depends(require_permission('budget.monitoring.manage'))])
def read_policy(db: Session = Depends(get_db)):
    return control.policy_view(control.policy(db))


@router.post('/admin/budget-monitoring/preview', dependencies=[Depends(require_permission('budget.monitoring.manage'))])
def preview_policy(value: PolicyPreview, db: Session = Depends(get_db)):
    configuration(db, value)
    candidate = BudgetMonitoringPolicy(id=1, **value.model_dump(exclude={'reason'}))
    budgets = db.query(Budget).filter(Budget.is_archived.is_(False)).order_by(Budget.id).all()
    before, after = control.statuses(db, budgets), control.statuses(db, budgets, rules=candidate)
    # Administration may configure policy without financial read access.
    # Only aggregate counts are exposed by this configuration-only endpoint.
    return dict(affected=sum(before[b.id]['state'] != after[b.id]['state'] for b in budgets),
                locked_before=sum(v['locked'] for v in before.values()),
                locked_after=sum(v['locked'] for v in after.values()))


@router.put('/admin/budget-monitoring', dependencies=[Depends(require_permission('budget.monitoring.manage'))])
def update_policy(value: PolicyUpdate, request: Request, token: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    from core.financial_access import locked_financial_context
    _, token, actor = locked_financial_context(db, request, 'budget.monitoring.manage')
    rules = configuration(db, value)
    before = control.policy_view(rules)
    actor = User.get_internal_id_by_keycloak_id(db, token['sub'])
    for key in ('enabled', 'yellow_enabled', 'orange_enabled', 'red_enabled', 'yellow', 'orange', 'red', 'zero_limit'):
        setattr(rules, key, getattr(value, key))
    rules.revision += 1
    db.add(AuditEvent(actor_id=actor, entity_type='budget_policy', entity_id=str(rules.revision),
        action='budget.monitoring_policy_updated', data={'before': {k: str(v) for k,v in before.items()},
            'after': {k: str(v) for k,v in control.policy_view(rules).items()}, 'reason': value.reason.strip()}))
    db.flush()
    control.reconcile(db, actor_id=actor)
    result = control.policy_view(rules)
    db.commit()
    return result


@router.get('/budgets/monitoring/status', dependencies=[Depends(require_permission('budget.read'))])
def budget_statuses(token: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    budgets = db.query(Budget).filter(Budget.org_unit_id.in_(finance_org_ids(db, token))).order_by(Budget.name).all()
    views = control.statuses(db, budgets)
    return [dict(id=b.id, name=b.name, org_unit_id=b.org_unit_id, monitoring=views[b.id]) for b in budgets]


class ImpactRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    budget_id: int = Field(gt=0)
    amount: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    invoice_id: InvoiceId | None = None


@router.post('/budgets/monitoring/impact', dependencies=[Depends(require_permission('invoice.write'))])
def preview_impact(value: ImpactRequest, token: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    ids = finance_org_ids(db, token)
    budget = db.query(Budget).filter(Budget.id == value.budget_id, Budget.org_unit_id.in_(ids)).first()
    if budget is None:
        raise HTTPException(403, 'Kein Zugriff auf dieses Budget.')
    delta = value.amount
    if value.invoice_id:
        from api.invoices import validate_invoice_access
        from core.access import roles_for, FINANCE_ROLES
        actor = User.get_internal_id_by_keycloak_id(db, token['sub'])
        invoice = validate_invoice_access(db, value.invoice_id, actor, bool(roles_for(token) & FINANCE_ROLES))
        if not invoice.is_outgoing:
            delta -= amounts(invoice).get(budget.id, Decimal(0))
    foreign = control.foreign_totals(db, [budget.id])
    return control.status(budget, control.policy(db), foreign=foreign.get(budget.id, (Decimal(0), 0)), delta=delta)


@router.get('/invoices/{invoice_id}/budget-control')
def invoice_control(invoice: Invoice = Depends(get_accessible_invoice), token: dict = Depends(valid_access_token),
                    db: Session = Depends(get_db)):
    actor = User.get_internal_id_by_keycloak_id(db, token['sub'])
    rows = control.requirements(db, invoice, actor)
    step = next((s for s in sorted(invoice.workflows, key=lambda s:s.step_position) if not s.completed), None)
    ready = bool(step and step.step_id in control.PAYMENT_STEPS)
    units = finance_org_ids(db, token)
    budgets = db.query(Budget).filter(Budget.id.in_(amounts(invoice)), Budget.org_unit_id.in_(units)).all()
    visible_ids = {b.id for b in budgets}
    history_ids = visible_ids.copy()
    if invoice.payment_date:
        # A settled invoice can now point at a successor while the signed
        # decision remains on the original, separately authorized budget.
        history_ids.update(key for key, in db.query(Budget.id).join(BudgetEntry, BudgetEntry.budget_id == Budget.id)
            .filter(BudgetEntry.invoice_id == invoice.id, BudgetEntry.reason == 'invoice.year_release',
                    Budget.org_unit_id.in_(units)))
    for row in rows:
        row['can_approve'] &= ready
    views = control.statuses(db, budgets)
    from core.audit_display import actor_label
    history = []
    seen = set()
    for evidence in db.query(BudgetLimitApproval).filter(
            BudgetLimitApproval.invoice_id == invoice.id, BudgetLimitApproval.budget_id.in_(history_ids)
            ).order_by(BudgetLimitApproval.id.desc()):
        if evidence.budget_id in seen:
            continue
        seen.add(evidence.budget_id)
        history.append(dict(budget_id=evidence.budget_id, approved_by=evidence.actor_id,
            approved_by_name=actor_label(db, evidence.actor_id), approved_at=evidence.created_at,
            reason=evidence.reason))
    declined = db.query(AuditEvent).filter_by(entity_type='invoice', entity_id=str(invoice.id),
                                             action='workflow.declined').order_by(AuditEvent.id.desc()).first()
    rejection = (dict(approved_by=declined.actor_id, approved_by_name=actor_label(db, declined.actor_id),
                      approved_at=declined.created_at, reason=declined.data['budget_control']['reason'])
                 if declined and (declined.data or {}).get('budget_control', {}).get('decision') == 'rejected' else None)
    return dict(invoice_version=invoice.version, rows=[r for r in rows if r['budget_id'] in visible_ids],
                pending=any(r['required'] for r in rows),
                ready=ready, history=history, rejection=rejection,
                budgets=[dict(id=b.id, name=b.name, monitoring=views[b.id]) for b in budgets])


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_invoice_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


@router.post('/invoices/{invoice_id}/budget-control/approve')
def approve(value: ApprovalRequest, invoice: Invoice = Depends(get_accessible_invoice),
            token: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    from api.invoices import lock_budgets
    require_open(invoice)
    check_revision(invoice, str(value.expected_invoice_version))
    from processes.store import invoice_version
    from core.incoming_documents import require_intact_incoming
    invoice_version(db, invoice)
    require_intact_incoming(invoice)
    actor = User.get_internal_id_by_keycloak_id(db, token['sub'])
    lock_budgets(db, *amounts(invoice))
    # Persist a newly detected lock before binding the approval to its generation.
    control.reconcile(db, amounts(invoice), actor_id=actor)
    if not control.board_task(db, invoice, next((s for s in sorted(invoice.workflows,
        key=lambda s:s.step_position) if not s.completed), None), actor):
        raise HTTPException(403, f'Die Freigabe durch {board_name(db, invoice.budget)} ist noch nicht an der Reihe oder Ihnen fehlt die Berechtigung.')
    rows = [r for r in control.requirements(db, invoice, actor) if r['required'] and r['can_approve']]
    from core.invoice_duplicates import require_cleared
    require_cleared(db, token, invoice)
    reason = value.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, 'Bitte die Entscheidung begründen.')
    for row in rows:
        budget = db.get(Budget, row['budget_id'])
        db.add(BudgetLimitApproval(invoice_id=invoice.id, budget_id=budget.id,
            board_unit_id=control.board_unit(budget).id,
            content_revision=invoice.budget_control_revision, policy_revision=control.policy(db).revision,
            generation=budget.monitoring_generation, amount=row['amount'], actor_id=actor,
            reason=reason, created_at=utcnow()))
    from core.audit import record_invoice_change
    record_invoice_change(db, invoice, actor, 'budget.limit_approved',
        budget_control={'reason': reason, 'budget_ids':[r['budget_id'] for r in rows],
                        'policy_revision':control.policy(db).revision})
    if invoice.bank_review:
        from core.bank_review import finish
        finish(db, invoice, token)
    db.commit()
    return invoice_control(invoice, token, db)


@router.post('/invoices/{invoice_id}/budget-control/reject')
def reject(value: ApprovalRequest, invoice: Invoice = Depends(get_accessible_invoice),
           token: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    from api.invoices import lock_budgets
    from processes.store import invoice_version
    from models.invoice import InvoiceStatus
    from models.workflows import Workflows
    from core.budget_distribution import release
    from core.audit import record_invoice_change
    from workflows.escalation import Escalation
    require_open(invoice)
    check_revision(invoice, str(value.expected_invoice_version))
    invoice_version(db, invoice)
    actor = User.get_internal_id_by_keycloak_id(db, token['sub'])
    lock_budgets(db, *amounts(invoice))
    step = next((s for s in sorted(invoice.workflows, key=lambda s:s.step_position) if not s.completed), None)
    if not control.board_task(db, invoice, step, actor):
        raise HTTPException(403, f'Keine Zuständigkeit für diese Entscheidung von {board_name(db, invoice.budget)}.')
    reason = value.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, 'Bitte die Ablehnung begründen.')
    db.add(Workflows(invoice_id=invoice.id, step_id='DECLINED',
        step_position=max(s.step_position for s in invoice.workflows)+1,
        description=f'Ausgabe durch {board_name(db, invoice.budget)} abgelehnt', responsible=board_name(db, invoice.budget)[:50], action='',
        completed=True, completed_by=actor, completed_at=utcnow()))
    invoice.status, invoice.is_archived = InvoiceStatus.REJECTED, True
    release(db, invoice)
    Escalation(db, invoice, actor, 'invoice_declined').notifyAllUsersDeclined()
    record_invoice_change(db, invoice, actor, 'workflow.declined',
                          budget_control={'reason': reason, 'decision':'rejected'})
    db.commit()
    return {'message': 'Ausgabe abgelehnt. Die Budgetreservierung wurde aufgehoben.'}
