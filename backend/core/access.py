"""One authorization vocabulary for the API, navigation and dashboard."""
from sqlalchemy import select

from core.config import settings
from models.organizational_unit import OrganizationalUnit
from models.user import User
from core.org_memberships import assignments_for, effective_assignments


ROLE_PERMISSIONS = {
    "admin": {"budget.monitoring.manage", "audit.read", "system.manage", "process.thresholds.manage", "users.manage", "organization.read",
              "organization.manage", "organization.members.manage", "issuer.manage", "templates.manage", "contacts.manage", "retention.manage"},
    "treasurer": {"bank.import", "budget.monitoring.manage", "process.thresholds.manage", "organization.read", "budget.read", "budget.manage", "budget.book",
                  "invoice.read", "invoice.write", "invoice.review_all", "mail.manage", "issuer.manage", "templates.manage", "contacts.manage", "retention.manage"},
    "secretary": {"organization.read", "budget.read", "invoice.read",
                  "invoice.write", "inbox.manage", "contacts.manage"},
    "org_reader": {"organization.read"},
    "org_editor": {"organization.read", "organization.manage"},
    "auditor": {"audit.read"},
}
FINANCE_ROLES = {"treasurer", "secretary"}


def roles_for(token):
    roles = token.get("resource_access", {}).get(settings.KEYCLOAK_CLIENT_ID, {}).get("roles", [])
    return set(roles) & ROLE_PERMISSIONS.keys()


def assigned_org_ids(db, user_id):
    assignments = assignments_for(db, user_id)
    accessible = {a.org_unit_id for a in assignments}
    descendants = {a.org_unit_id for a in assignments if a.responsible}
    # Iterative traversal also terminates for malformed legacy cycles.
    pending = set(descendants)
    while pending:
        children = set(db.scalars(select(OrganizationalUnit.id).where(
            OrganizationalUnit.parent_id.in_(pending))))
        pending = children - descendants
        descendants |= children
    return sorted(accessible | descendants)


def all_org_ids(db):
    return list(db.scalars(select(OrganizationalUnit.id)))


def finance_org_ids(db, token):
    if roles_for(token) & FINANCE_ROLES:
        return all_org_ids(db)
    user_id = User.get_internal_id_by_keycloak_id(db, token["sub"])
    return assigned_org_ids(db, user_id) if user_id else []


def readable_org_ids(db, token):
    if any("organization.read" in ROLE_PERMISSIONS[role] for role in roles_for(token)):
        return all_org_ids(db)
    return finance_org_ids(db, token)


def access_summary(db, token):
    from core.board import board_name
    roles = roles_for(token)
    permissions = set().union(*(ROLE_PERMISSIONS[r] for r in roles))
    finance_ids = finance_org_ids(db, token)
    if finance_ids:
        permissions |= {"invoice.read", "invoice.write", "budget.read", "organization.read"}
    user_id = User.get_internal_id_by_keycloak_id(db, token["sub"])
    responsible_ids = responsible_org_ids(db, user_id)
    if responsible_ids:
        permissions |= {"templates.manage", "budget.book"}
    if responsible_ids or roles & FINANCE_ROLES:
        permissions.add("inbox.rules.manage")
    assignments = effective_assignments(db)
    if user_id and db.query(assignments.c.user_id).join(OrganizationalUnit,
        OrganizationalUnit.id == assignments.c.org_unit_id).filter(
        assignments.c.user_id == user_id, OrganizationalUnit.voted.is_(True),
        OrganizationalUnit.is_archived.is_(False)).first():
        permissions.add("contacts.manage")
    return {
        "board_name": board_name(db),
        "roles": sorted(roles), "permissions": sorted(permissions),
        "finance_org_ids": finance_ids,
        "responsible_org_ids": sorted(responsible_ids),
        "organization_ids": readable_org_ids(db, token),
    }


def responsible_org_ids(db, user_id):
    result = {row.org_unit_id for row in assignments_for(db, user_id) if row.responsible} if user_id else set()
    pending = set(result)
    while pending:
        children = set(db.scalars(select(OrganizationalUnit.id).where(OrganizationalUnit.parent_id.in_(pending))))
        pending = children - result
        result |= children
    return result
