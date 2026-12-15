"""Resolve treasury notification recipients from current role assignments, never sessions."""
from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException

from core.browser_sessions import get_configuration
from core.provisioning import group_roles
from models.identity import UserIdentity
from models.user import User


def keycloak_treasurers(db, provider):
    # Token/session caches cannot enumerate all role holders (including users
    # who have never logged in), and would retain revoked roles until refresh.
    from keycloak_service import get_keycloak_admin_client, get_all_keycloak_users
    client = get_keycloak_admin_client(db)
    try:
        client_id = client.get_client_id(provider['client_id'])
        if not client_id:
            raise ValueError('Client not found')
        result = []
        for user in get_all_keycloak_users(client):
            if not user.get('enabled') or user.get('serviceAccountClientId'):
                continue
            roles = client.get_composite_client_roles_of_user(user['id'], client_id)
            if any(role['name'] == 'treasurer' for role in roles):
                result.append(user)
        return result
    except Exception as exc:
        if getattr(exc, 'response_code', None) == 403:
            raise HTTPException(503, 'Der Keycloak-Synchronisationsdienst benötigt die Leserechte view-users, query-users und view-clients für den internen Kassier-Versandinformationen.') from exc
        raise HTTPException(503, 'Die Kassierrollen konnten nicht vollständig aus Keycloak ermittelt werden. Der Rechnungsversand wurde nicht vorgemerkt.') from exc


def treasury_bcc(db):
    provider = get_configuration(db).active_provider
    if not provider:
        raise HTTPException(422, 'Für den internen Kassier-Versandinformationen fehlt ein aktiver Anmeldedienst.')
    identities = db.query(UserIdentity, User).join(User, User.id == UserIdentity.user_id).filter(
        UserIdentity.provider_key == provider.get('key')).all()
    addresses = []
    for identity, user in identities:
        if identity.active and user.is_active and 'treasurer' in (set(identity.local_roles) | group_roles(db, identity)):
            addresses.append(user.email)
    if provider['kind'] == 'keycloak':
        local = {identity.subject: (identity, user) for identity, user in identities}
        for remote in keycloak_treasurers(db, provider):
            binding = local.get(remote['id'])
            if binding:
                identity, user = binding
                if not identity.active or not user.is_active:
                    continue
                addresses.append(user.email)
            else:
                addresses.append(remote.get('email'))
    if not addresses:
        raise HTTPException(422, 'Für den internen Versandinformationen ist kein aktiver Kassier zugeordnet. Bitte die Rolle Kassier und die E-Mail-Adresse hinterlegen.')
    result = {}
    for address in addresses:
        try:
            normalized = validate_email(address or '', check_deliverability=False, allow_smtputf8=False).normalized
        except EmailNotValidError as exc:
            raise HTTPException(422, 'Für mindestens einen aktiven Kassier fehlt eine gültige E-Mail-Adresse. Bitte vor dem Versand das Benutzerprofil korrigieren.') from exc
        result.setdefault(normalized.casefold(), normalized)
    return list(result.values())
