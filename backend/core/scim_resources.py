"""SCIM resource validation and representations; privileges are never writable here."""
from uuid import uuid4

from email_validator import EmailNotValidError, validate_email

from core.browser_sessions import find_identity, new_identity, new_user, utcnow
from core.config import settings
from core.scim_protocol import (
    GROUP_SCHEMA, USER_SCHEMA, ScimError, boolean, external_key, lower_keys, name_key, object_id, string,
)
from models.identity import BrowserSession, UserIdentity
from models.provisioning import ScimGroup, ScimMembership, ScimUser
from models.user import User


def location(kind, resource_id):
    return settings.APP_PUBLIC_URL.rstrip("/") + f"/api/v1/scim/v2/{kind}/{resource_id}"


def metadata(kind, resource):
    return {"resourceType": "User" if kind == "Users" else "Group",
            "created": resource.created_at.isoformat(timespec="milliseconds") + "Z",
            "lastModified": resource.modified_at.isoformat(timespec="milliseconds") + "Z",
            "version": f'W/"{resource.version}"', "location": location(kind, resource.id)}


def user_resource(db, resource):
    identity = db.get(UserIdentity, resource.identity_id)
    result = {"schemas": [USER_SCHEMA], "id": resource.id, "externalId": resource.external_id,
              "userName": resource.user_name, "active": identity.active,
              "name": resource.name, "emails": resource.emails, "meta": metadata("Users", resource)}
    if resource.display_name is not None:
        result["displayName"] = resource.display_name
    return result


def group_resource(db, resource, *, include_members=True):
    result = {"schemas": [GROUP_SCHEMA], "id": resource.id, "displayName": resource.display_name,
              "meta": metadata("Groups", resource)}
    if resource.external_id is not None:
        result["externalId"] = resource.external_id
    if not include_members:
        return result
    ids = (db.query(ScimMembership.user_id).join(ScimUser, ScimUser.id == ScimMembership.user_id)
           .filter(ScimMembership.group_id == resource.id, ScimUser.deleted.is_(False))
           .order_by(ScimMembership.user_id).all())
    result["members"] = [{"value": row[0], "$ref": location("Users", row[0]), "type": "User"} for row in ids]
    return result


def validate_name(value):
    value = lower_keys({} if value is None else value)
    result = {}
    mapping = {"givenname": "givenName", "familyname": "familyName", "formatted": "formatted"}
    for key, item in value.items():
        if key not in mapping:
            raise ScimError(400, "Unsupported name sub-attribute.", "invalidValue")
        if item is not None:
            result[mapping[key]] = string(item, "name." + key, maximum=255 if key == "formatted" else 100)
    return result


def validate_emails(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 10:
        raise ScimError(400, "emails must be a list with at most 10 entries.", "invalidValue")
    result = []
    for entry in value:
        entry = lower_keys(entry)
        address = string(entry.get("value"), "emails.value", maximum=254, required=True)
        try:
            validate_email(address, check_deliverability=False)
        except EmailNotValidError:
            raise ScimError(400, "Invalid email address.", "invalidValue")
        item = {"value": address}
        if "type" in entry:
            item["type"] = string(entry["type"], "emails.type", maximum=30, required=True)
        if "primary" in entry:
            if type(entry["primary"]) is not bool:
                raise ScimError(400, "emails.primary must be a boolean.", "invalidValue")
            item["primary"] = entry["primary"]
        if "display" in entry and entry["display"] is not None:
            item["display"] = string(entry["display"], "emails.display")
        result.append(item)
    if sum(item.get("primary", False) for item in result) > 1:
        raise ScimError(400, "At most one email may be primary.", "invalidValue")
    return result


def check_fields(payload, allowed):
    # RFC readOnly common attributes are ignored. Empty unsupported fields may
    # be emitted by the default Entra template; nonempty fields need a mapping fix.
    for key, value in payload.items():
        if key in {"schemas", "meta", "id"}:
            continue
        if key not in allowed and value not in (None, [], {}):
            kind = "mutability" if key in {"roles", "groups", "password", "mapped_roles", "local_roles"} else "invalidValue"
            raise ScimError(400, f"Attribute '{key}' is not writable. Remove it from the SCIM mapping.", kind)


def update_user(db, provider, resource, payload, *, replace=False):
    check_fields(payload, {"externalid", "username", "active", "displayname", "name", "emails"})
    if "externalid" in payload and object_id(payload["externalid"]) != object_id(resource.external_id):
        raise ScimError(400, "externalId is an immutable Microsoft objectId.", "mutability")
    if "username" in payload or replace:
        resource.user_name = string(payload.get("username"), "userName", required=True)
        resource.name_key = name_key(resource.user_name)
    if "displayname" in payload or replace:
        resource.display_name = string(payload.get("displayname"), "displayName")
    if "name" in payload or replace:
        resource.name = validate_name(payload.get("name"))
    if "emails" in payload or replace:
        resource.emails = validate_emails(payload.get("emails"))
    identity = db.get(UserIdentity, resource.identity_id)
    if "active" in payload or replace:
        identity.active = boolean(payload.get("active", True))
        if not identity.active:
            db.query(BrowserSession).filter_by(identity_id=identity.id).delete()
    user = db.get(User, identity.user_id)
    # Synchronization cannot override a local administrative suspension.
    user.first_name = resource.name.get("givenName")
    user.last_name = resource.name.get("familyName")
    addresses = resource.emails
    preferred = next((item for item in addresses if item.get("primary")),
                     next((item for item in addresses if item.get("type", "").lower() == "work"),
                          addresses[0] if addresses else None))
    user.email = preferred["value"] if preferred else None
    resource.version += 1
    resource.modified_at = utcnow()


def create_user(db, provider, payload):
    subject = object_id(payload.get("externalid"))
    if db.query(ScimUser).filter_by(provider_key=provider["key"], external_key=external_key(subject)).first():
        raise ScimError(409, "A user with this externalId already exists.", "uniqueness")
    username = string(payload.get("username"), "userName", required=True)
    identity = find_identity(db, provider, subject)
    if identity is None:
        user = new_user(db, {"username": username})
        identity = new_identity(db, provider, subject, user)
    now = utcnow()
    resource = ScimUser(id=str(uuid4()), identity_id=identity.id, provider_key=provider["key"],
                        external_id=payload["externalid"], external_key=external_key(subject),
                        user_name=username, name_key=name_key(username), name={}, emails=[],
                        version=0, created_at=now, modified_at=now, deleted=False)
    db.add(resource)
    update_user(db, provider, resource, payload, replace=True)
    db.flush()
    return resource


def member_ids(db, provider, values):
    if not isinstance(values, list) or len(values) > 1000:
        raise ScimError(400, "members must contain at most 1000 user references per operation.", "invalidValue")
    ids = set()
    for entry in values:
        entry = lower_keys(entry)
        value = string(entry.get("value"), "members.value", maximum=36, required=True)
        if not isinstance(entry.get("type", "User"), str) or entry.get("type", "User").lower() != "user":
            raise ScimError(400, "Nested groups are not supported.", "invalidValue")
        ids.add(value)
    if ids:
        actual = {row[0] for row in db.query(ScimUser.id).filter(
            ScimUser.id.in_(ids), ScimUser.provider_key == provider["key"], ScimUser.deleted.is_(False)).all()}
        if actual != ids:
            raise ScimError(400, "Every member must reference an existing user from this provider.", "invalidValue")
    return ids


def change_members(db, resource, ids, operation):
    existing = {row[0] for row in db.query(ScimMembership.user_id).filter_by(group_id=resource.id).all()}
    target = ids if operation == "replace" else existing | ids if operation == "add" else existing - ids
    if len(target) > 10000:
        raise ScimError(400, "A group may contain at most 10000 users.", "tooMany")
    removed = existing - target
    if removed:
        db.query(ScimMembership).filter(ScimMembership.group_id == resource.id,
                                       ScimMembership.user_id.in_(removed)).delete(synchronize_session=False)
    db.add_all(ScimMembership(group_id=resource.id, user_id=user_id) for user_id in target - existing)
    db.flush()


def update_group(db, provider, resource, payload, *, replace=False):
    check_fields(payload, {"externalid", "displayname", "members"})
    if "externalid" in payload:
        if resource.external_id and object_id(payload["externalid"]) != object_id(resource.external_id):
            raise ScimError(400, "externalId is immutable.", "mutability")
        resource.external_id = payload["externalid"]
        resource.external_key = external_key(resource.external_id)
    if "displayname" in payload or replace:
        resource.display_name = string(payload.get("displayname"), "displayName", required=True)
        resource.name_key = name_key(resource.display_name)
    if "members" in payload or replace:
        change_members(db, resource, member_ids(db, provider, payload.get("members", [])), "replace")
    resource.version += 1
    resource.modified_at = utcnow()


def create_group(db, provider, payload):
    now = utcnow()
    name = string(payload.get("displayname"), "displayName", required=True)
    resource = ScimGroup(id=str(uuid4()), provider_key=provider["key"], display_name=name,
                         name_key=name_key(name), mapped_roles=[], version=0, deleted=False,
                         created_at=now, modified_at=now)
    db.add(resource)
    db.flush()
    update_group(db, provider, resource, payload, replace=True)
    return resource
