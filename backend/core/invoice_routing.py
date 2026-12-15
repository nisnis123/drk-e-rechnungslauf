"""Human corrections of incoming routing, separate from immutable invoice data."""
from fastapi import HTTPException
from core.access import responsible_org_ids, roles_for
from core.local_ai import candidate_budgets
from models.budget import Budget
from models.user import User


def can_route(db, claims, budget_id):
    if roles_for(claims) & {'secretary', 'treasurer'}:
        return True
    user_id = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    budget = db.get(Budget, budget_id) if budget_id else None
    return bool(budget and budget.org_unit_id in responsible_org_ids(db, user_id))


def require_route(db, claims, budget_id):
    if not can_route(db, claims, budget_id):
        raise HTTPException(403, 'Nur Budgetverantwortliche, Sekretariat oder Kasse dürfen die Zuordnung korrigieren.')


def targets(db, *, org_ids=None):
    # Purpose-limited directory for handoffs, never financial balances or notes.
    query = candidate_budgets(db)
    if org_ids is not None:
        query = query.filter(Budget.org_unit_id.in_(org_ids))
    return [{'id': b.id, 'name': b.name, 'organization': b.org_unit.name}
            for b in query.all()]


def target(db, budget_id):
    if budget_id is not None and not candidate_budgets(db).filter(Budget.id == budget_id).with_for_update().first():
        raise HTTPException(422, 'Bitte ein aktives Budget mit aktiver Organisation auswählen.')
