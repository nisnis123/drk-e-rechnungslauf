"""Resolve direct and SCIM-derived assignments at use time, including revocations."""
from sqlalchemy import select, union
from models.group_org_unit import GroupOrgUnit
from models.identity import AppConfiguration, UserIdentity
from models.provisioning import ScimGroup, ScimMembership, ScimUser
from models.user import User
from models.user_org_unit import UserOrgUnit


def active_provider_key(db):
    config = db.get(AppConfiguration, 1)
    return (config.active_provider or {}).get('key') if config else None


def effective_assignments(db):
    from core.budget_year import today
    day = today()
    direct = select(UserOrgUnit.user_id, UserOrgUnit.org_unit_id, UserOrgUnit.responsible).where(
        (UserOrgUnit.valid_from.is_(None) & UserOrgUnit.valid_until.is_(None)) |
        ((UserOrgUnit.valid_from <= day) & (UserOrgUnit.valid_until >= day)))
    groups = (select(UserIdentity.user_id, GroupOrgUnit.org_unit_id, GroupOrgUnit.responsible)
        .select_from(GroupOrgUnit)
        .join(ScimGroup, ScimGroup.id == GroupOrgUnit.group_id)
        .join(ScimMembership, ScimMembership.group_id == ScimGroup.id)
        .join(ScimUser, ScimUser.id == ScimMembership.user_id)
        .join(UserIdentity, UserIdentity.id == ScimUser.identity_id)
        .join(User, User.id == UserIdentity.user_id)
        .where(ScimGroup.provider_key == active_provider_key(db),
               ScimUser.provider_key == ScimGroup.provider_key,
               UserIdentity.provider_key == ScimGroup.provider_key,
               ScimGroup.deleted.is_(False), ScimUser.deleted.is_(False),
               UserIdentity.active.is_(True), User.is_active.is_(True)))
    return union(direct, groups).subquery('effective_org_assignments')


def assignments_for(db, user_id):
    rows = effective_assignments(db)
    return db.execute(select(rows.c.org_unit_id, rows.c.responsible).where(rows.c.user_id == user_id)).all()


def responsible_in(db, user_id, org_ids):
    rows = effective_assignments(db)
    return db.execute(select(rows.c.user_id).where(rows.c.user_id == user_id,
        rows.c.org_unit_id.in_(org_ids), rows.c.responsible.is_(True)).limit(1)).first() is not None


def responsible_users(db, org_id):
    rows = effective_assignments(db)
    return db.query(User).join(rows, rows.c.user_id == User.id).filter(
        rows.c.org_unit_id == org_id, rows.c.responsible.is_(True), User.is_active.is_(True)).distinct().all()


def staffed_org_ids(db):
    """Request-local staffing snapshot, including live SCIM revocations."""
    rows = effective_assignments(db)
    inactive = select(UserIdentity.user_id).where(UserIdentity.provider_key == active_provider_key(db),
                                                UserIdentity.active.is_(False))
    return set(db.scalars(select(rows.c.org_unit_id).join(User, User.id == rows.c.user_id).where(
        rows.c.responsible.is_(True), User.is_active.is_(True), User.id.notin_(inactive)).distinct()))


def responsibility_unit(db, unit, *, elected_only=False, staffed=None):
    """Nearest staffed unit; vacancies never change the invoice's budget."""
    staffed = staffed_org_ids(db) if staffed is None else staffed
    seen = set()
    while unit and unit.id not in seen:
        seen.add(unit.id)
        if not unit.is_archived and (not elected_only or unit.voted) and unit.id in staffed:
            return unit
        unit = unit.parent
    return None


def elected_units(unit):
    """Active elected bodies on this branch, starting at the specified unit."""
    seen = set()
    while unit and unit.id not in seen:
        seen.add(unit.id)
        if unit.voted and not unit.is_archived:
            yield unit
        unit = unit.parent


def effective_responsible_users(db, unit, *, elected_only=False):
    target = responsibility_unit(db, unit, elected_only=elected_only)
    return responsible_users(db, target.id) if target else []
