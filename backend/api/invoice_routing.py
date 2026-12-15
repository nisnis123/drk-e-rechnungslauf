"""Budget handoffs reset approvals and move reservations in one transaction."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.invoices import (validate_invoice_access, lock_budgets,
                          update_budget_remaining_amount, notify_budget_overrun)
from core.invoice_ids import InvoiceId
from core.access import roles_for
from core.audit import record_invoice_change, serializable
from core.browser_sessions import utcnow
from core.financial_access import locked_financial_context
from core.invoice_integrity import check_revision, require_open
from core.invoice_routing import can_route, require_route, targets, target
from core.provisioning import security_event
from core.security import require_permission, valid_access_token
from core.invoice_balance import has_partial_credit
from core.self_billing import requires_delivery
from database import get_db
from models.invoice import InvoiceStatus
from models.mailbox import InboxDocument
from models.user import User
from models.workflows import Workflows
from workflows.workflows import Workflow

router = APIRouter(prefix='/invoices', tags=['Rechnungszuordnung'],
                   dependencies=[Depends(require_permission('invoice.read'))])


class Assignment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    budget_id: int | None = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


def accessible(db, claims, invoice_id, locked=False):
    return validate_invoice_access(db, invoice_id, User.get_internal_id_by_keycloak_id(db, claims['sub']),
        bool(roles_for(claims) & {'secretary', 'treasurer'}), for_update=locked)


@router.get('/{invoice_id}/assignment')
def read(invoice_id: InvoiceId, db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    invoice = accessible(db, claims, invoice_id)
    allowed = not invoice.is_outgoing and not invoice.budget_distribution and can_route(db, claims, invoice.budget_id)
    if allowed and (requires_delivery(invoice) or invoice.cash_paid_amount is not None or has_partial_credit(db, invoice)):
        allowed = False
    try:
        require_open(invoice)
    except HTTPException:
        allowed = False
    return {'can_reassign': allowed, 'items': targets(db) if allowed else []}


@router.put('/{invoice_id}/assignment')
def assign(invoice_id: InvoiceId, value: Assignment, request: Request, db: Session = Depends(get_db),
           claims=Depends(valid_access_token)):
    _, claims, actor = locked_financial_context(db, request, 'invoice.write')
    invoice = accessible(db, claims, invoice_id, locked=True)
    require_route(db, claims, invoice.budget_id)
    require_open(invoice)
    check_revision(invoice, request.headers.get('if-match'))
    if requires_delivery(invoice):
        raise HTTPException(409, 'Das Budget einer eingereichten Gutschrift ist fest zugeordnet.')
    if invoice.cash_paid_amount is not None or has_partial_credit(db, invoice):
        raise HTTPException(409, 'Nach erfassten Zahlungen oder Korrekturbelegen bleibt die Budgetzuordnung erhalten.')
    if invoice.budget_distribution:
        raise HTTPException(409, 'Bitte die Budgetverteilung über „Rechnung bearbeiten“ ändern. Bereits freigegebene Anteile sind unveränderlich.')
    if invoice.is_outgoing:
        raise HTTPException(409, 'Dieser Korrekturweg gilt nur für Eingangsrechnungen.')
    if len(value.reason.strip()) < 5:
        raise HTTPException(422, 'Bitte die Korrektur begründen.')
    if invoice.budget_id == value.budget_id:
        raise HTTPException(422, 'Bitte ein anderes Budget oder das Sekretariat auswählen.')
    lock_budgets(db, invoice.budget_id, value.budget_id)
    target(db, value.budget_id)
    previous = [{'step_id': s.step_id, 'position': s.step_position, 'description': s.description,
                 'completed': s.completed, 'completed_by': s.completed_by,
                 'completed_at': serializable(s.completed_at)}
                for s in db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position)]
    change = {'from_budget_id': invoice.budget_id, 'to_budget_id': value.budget_id,
              'reason': value.reason.strip(), 'previous_workflow': previous}
    if not invoice.is_supplier_credit:
        update_budget_remaining_amount(db, invoice.budget_id, -invoice.amount, invoice.id)
        update_budget_remaining_amount(db, value.budget_id, invoice.amount, invoice.id)
    invoice.budget_id = value.budget_id
    from core.budget_year import record_provisional
    from models.budget import Budget
    record_provisional(invoice, [db.get(Budget, value.budget_id)] if value.budget_id else [])
    invoice.status = InvoiceStatus.ASSIGNED if value.budget_id else InvoiceStatus.PENDING
    db.query(Workflows).filter_by(invoice_id=invoice.id).delete(synchronize_session='fetch')
    db.flush()
    if invoice.budget_id:
        Workflow(invoice, db).init()
    notify_budget_overrun(db, invoice, actor,
                          previous_budget_id=change['from_budget_id'], previous_amount=invoice.amount)
    # Original bytes/parsed financial fields are untouched. Old approvals are
    # retained as evidence, but never count toward approval in the new budget.
    record_invoice_change(db, invoice, actor, 'invoice.reassigned', routing=change)
    for doc in db.query(InboxDocument).filter_by(invoice_id=invoice.id).with_for_update():
        doc.budget_id, doc.assignment_rule_id = value.budget_id, None
        doc.version, doc.modified_at = doc.version + 1, utcnow()
        doc.extracted = {**(doc.extracted or {}), 'last_assignment': {
            **{k: v for k, v in change.items() if k != 'previous_workflow'},
            'actor_id': actor, 'at': utcnow().isoformat()}}
    security_event(db, 'invoice.reassigned', actor_id=actor, target_id=str(invoice.id),
                   details={k: v for k, v in change.items() if k != 'previous_workflow'})
    db.commit()
    return {'id': invoice.id, 'version': invoice.version}
