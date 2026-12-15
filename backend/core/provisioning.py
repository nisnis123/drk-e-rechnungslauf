"""Provisioned group roles and append-only security event recording."""
from sqlalchemy import event

from core.access import ROLE_PERMISSIONS
from core.browser_sessions import utcnow
from models.identity import UserIdentity
from models.provisioning import ScimGroup, ScimMembership, ScimUser, SecurityEvent
from models.process import AppRole, ScimGroupRole
from models.user import User
from models.audit import snapshot_actor

event.listen(SecurityEvent, 'before_insert', snapshot_actor)


def group_members(db, group_ids, provider_key):
    """Load member summaries for the visible groups in one provider-scoped query."""
    result = {group_id: [] for group_id in group_ids}
    if not result:
        return result
    rows = (db.query(ScimMembership.group_id, ScimUser.id, ScimUser.user_name,
                     ScimUser.display_name, User.id.label('user_id'), User.first_name,
                     User.last_name, UserIdentity.active, User.is_active)
            .join(ScimGroup, ScimGroup.id == ScimMembership.group_id)
            .join(ScimUser, ScimUser.id == ScimMembership.user_id)
            .join(UserIdentity, UserIdentity.id == ScimUser.identity_id)
            .join(User, User.id == UserIdentity.user_id)
            .filter(ScimMembership.group_id.in_(result), ScimGroup.provider_key == provider_key,
                    ScimGroup.deleted.is_(False), ScimUser.provider_key == provider_key,
                    ScimUser.deleted.is_(False), UserIdentity.provider_key == provider_key).all())
    for row in rows:
        name = ' '.join(part.strip() for part in (row.first_name, row.last_name) if part and part.strip())
        result[row.group_id].append({
            'id': row.id, 'user_id': row.user_id,
            'name': name or (row.display_name or '').strip() or row.user_name,
            'username': row.user_name, 'active': bool(row.active and row.is_active),
        })
    for members in result.values():
        members.sort(key=lambda member: (member['name'].casefold(), member['username'].casefold(), member['id']))
    return result


def group_roles(db, identity):
    rows = (db.query(AppRole.code)
            .join(ScimGroupRole, ScimGroupRole.role_id == AppRole.id)
            .join(ScimGroup, ScimGroup.id == ScimGroupRole.group_id)
            .join(ScimMembership, ScimMembership.group_id == ScimGroup.id)
            .join(ScimUser, ScimUser.id == ScimMembership.user_id)
            .filter(ScimUser.identity_id == identity.id, ScimUser.deleted.is_(False),
                    ScimGroup.provider_key == identity.provider_key, ScimGroup.deleted.is_(False)).all())
    return {row[0] for row in rows} & ROLE_PERMISSIONS.keys()


def security_event(db, action, *, actor_type="user", actor_id=None, target_id=None, provider_key=None, details=None):
    db.add(SecurityEvent(
        occurred_at=utcnow(), actor_type=actor_type,
        actor_id=str(actor_id) if actor_id is not None else None,
        action=action, target_id=str(target_id) if target_id is not None else None,
        provider_key=provider_key, details=details or {},
    ))


@event.listens_for(SecurityEvent, "before_update")
@event.listens_for(SecurityEvent, "before_delete")
def append_only(mapper, connection, target):
    raise ValueError("Sicherheitsereignisse dürfen nicht verändert oder gelöscht werden.")
