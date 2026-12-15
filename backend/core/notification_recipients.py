"""Fresh local, SCIM and Keycloak recipients, independent of browser sessions."""
from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email
from core.access import FINANCE_ROLES, ROLE_PERMISSIONS, assigned_org_ids
from core.browser_sessions import get_configuration
from core.provisioning import group_roles
from models.identity import UserIdentity
from models.user import User


@dataclass
class Recipient:
    user_id: int | None
    email: str
    roles: set
    org_ids: set

    @property
    def key(self):
        return self.email.casefold()

    def can_read(self, invoice):
        allocations = getattr(invoice, 'budget_allocations', [])
        return bool(self.roles & FINANCE_ROLES) or (any(a.budget.org_unit_id in self.org_ids for a in allocations)
            if allocations else bool(invoice.budget and invoice.budget.org_unit_id in self.org_ids))


def keycloak_directory(db, provider):
    from keycloak_service import get_keycloak_admin_client, get_all_keycloak_users
    client = get_keycloak_admin_client(db)
    client_id = client.get_client_id(provider['client_id'])
    if not client_id:
        raise RuntimeError('NOTIFICATION_DIRECTORY_UNAVAILABLE')
    result = []
    for user in get_all_keycloak_users(client):
        if user.get('enabled') and not user.get('serviceAccountClientId'):
            roles = {r['name'] for r in client.get_composite_client_roles_of_user(user['id'], client_id)}
            result.append((user, roles & ROLE_PERMISSIONS.keys()))
    # A failure must propagate, never return a partial list or cached session roles.
    return result


def recipients(db):
    provider = get_configuration(db).active_provider
    if not provider:
        return []
    identities = db.query(UserIdentity).filter_by(provider_key=provider.get('key')).all()
    users = {u.id: u for u in db.query(User)}
    local = {i.subject: i for i in identities}
    candidates = []
    if provider['kind'] == 'keycloak':
        legacy = {u.keycloak_id: u for u in users.values()}
        for remote, roles in keycloak_directory(db, provider):
            identity = local.get(remote['id'])
            user = users.get(identity.user_id) if identity else legacy.get(remote['id'])
            if (identity and not identity.active) or (user and not user.is_active):
                continue
            if identity:
                roles = roles | set(identity.local_roles or []) | group_roles(db, identity)
            candidates.append((user, user.email if user else remote.get('email'), roles))
    else:
        for identity in identities:
            user = users.get(identity.user_id)
            if identity.active and user and user.is_active:
                candidates.append((user, user.email, set(identity.local_roles or []) | group_roles(db, identity)))
    result = []
    for user, email, roles in candidates:
        try:
            email = validate_email(email or '', check_deliverability=False, allow_smtputf8=False).normalized
        except EmailNotValidError:
            continue
        result.append(Recipient(user.id if user else None, email, set(roles),
                                set(assigned_org_ids(db, user.id)) if user else set()))
    return result
