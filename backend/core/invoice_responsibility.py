"""Presentation of direct ownership versus inherited oversight, never an ACL."""
from core.org_memberships import assignments_for
from core.access import responsible_org_ids


def context(db, user_id):
    direct = {a.org_unit_id for a in assignments_for(db, user_id) if a.responsible}
    return direct, set(responsible_org_ids(db, user_id)) - direct


def describe(invoice, scope):
    direct, inherited = scope
    budget = invoice.budget
    unit = budget.org_unit if budget else None
    return {'view': 'direct' if unit and unit.id in direct else 'leadership' if unit and unit.id in inherited else 'other',
            'unit_name': unit.name if unit else 'Sekretariat', 'unit_id': unit.id if unit else None}
