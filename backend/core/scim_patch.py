"""Atomic SCIM PATCH interpretation with a deliberately small supported schema."""
import copy
import re

from core.browser_sessions import utcnow
from core.scim_protocol import GROUP_SCHEMA, USER_SCHEMA, ScimError, lower_keys, string
from core.scim_resources import (
    change_members, member_ids, update_group, update_user, validate_emails, validate_name,
)
from models.identity import UserIdentity
from models.provisioning import ScimMembership


def operations(payload):
    values = payload.get("operations")
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise ScimError(400, "Operations must contain between 1 and 100 entries.", "invalidValue")
    return [lower_keys(value) for value in values]


def patch_path(value, schema):
    value = string(value, "path", maximum=512, required=True)
    if value.lower().startswith(schema.lower() + ":"):
        value = value[len(schema) + 1:]
    return value.lower()


def patch_user(db, provider, resource, payload):
    identity = db.get(UserIdentity, resource.identity_id)
    document = {"username": resource.user_name, "externalid": resource.external_id,
                "displayname": resource.display_name, "name": copy.deepcopy(resource.name),
                "emails": copy.deepcopy(resource.emails), "active": identity.active}

    def apply(operation, path, value):
        path = patch_path(path, USER_SCHEMA)
        if path in {"username", "externalid", "active", "displayname", "name", "emails"}:
            if operation == "remove":
                if path in {"username", "externalid", "active"}:
                    raise ScimError(400, "A required or immutable attribute cannot be removed.", "mutability")
                document[path] = [] if path == "emails" else {} if path == "name" else None
            elif operation == "add" and path == "emails":
                incoming = validate_emails(value)
                existing = document["emails"]
                for entry in incoming:
                    if entry.get("primary"):
                        existing = [{**old, "primary": False} if old.get("primary") else old for old in existing]
                    if entry not in existing:
                        existing.append(entry)
                document["emails"] = existing
            elif operation == "add" and path == "name":
                document["name"] = {**document["name"], **validate_name(value)}
            else:
                document[path] = (validate_name(value) if path == "name" else
                                  validate_emails(value) if path == "emails" else value)
            return
        if path in {"name.givenname", "name.familyname", "name.formatted"}:
            canonical = {"name.givenname": "givenName", "name.familyname": "familyName", "name.formatted": "formatted"}[path]
            if operation == "remove":
                document["name"].pop(canonical, None)
            else:
                document["name"][canonical] = value
            return
        match = re.fullmatch(r'emails\[\s*type\s+eq\s+"([a-z0-9_-]{1,30})"\s*\](?:\.(value|primary|type|display))?', path)
        if match:
            mail_type, attribute = match.groups()
            selected = [index for index, item in enumerate(document["emails"])
                        if item.get("type", "").lower() == mail_type]
            if not selected and operation == "remove":
                raise ScimError(400, "No email matches the selected type.", "noTarget")
            if not selected and operation != "remove":
                # Entra commonly sets the first work email through a value path.
                if attribute != "value":
                    raise ScimError(400, "The email does not exist.", "noTarget")
                document["emails"].append({"type": mail_type, "value": value})
                return
            if operation == "remove" and attribute is None:
                document["emails"] = [item for index, item in enumerate(document["emails"]) if index not in selected]
            elif attribute:
                for index in selected:
                    if operation == "remove":
                        document["emails"][index].pop(attribute, None)
                    else:
                        document["emails"][index][attribute] = value
            else:
                if not isinstance(value, dict):
                    raise ScimError(400, "An email object is required.", "invalidValue")
                for index in selected:
                    document["emails"][index] = value
            document["emails"] = validate_emails(document["emails"])
            return
        raise ScimError(400, "Unsupported or read-only user path.", "invalidPath")

    for entry in operations(payload):
        operation = entry.get("op", "")
        if not isinstance(operation, str) or operation.lower() not in {"add", "replace", "remove"}:
            raise ScimError(400, "Unsupported PATCH operation.", "invalidSyntax")
        operation = operation.lower()
        path = entry.get("path")
        if path is None:
            if operation == "remove" or not isinstance(entry.get("value"), dict):
                raise ScimError(400, "This operation requires a path.", "invalidPath")
            for attribute, value in entry["value"].items():
                apply(operation, attribute, value)
        else:
            if operation != "remove" and "value" not in entry:
                raise ScimError(400, "PATCH value is required.", "invalidValue")
            apply(operation, path, entry.get("value"))
    update_user(db, provider, resource, document)


def patch_group(db, provider, resource, payload):
    total_members = 0

    def apply(operation, path, value, has_value):
        nonlocal total_members
        normalized = patch_path(path, GROUP_SCHEMA)
        if normalized in {"displayname", "externalid"}:
            if operation == "remove":
                raise ScimError(400, "Required or immutable group attribute.", "mutability")
            update_group(db, provider, resource, {normalized: value})
            return
        if normalized == "members":
            if operation == "remove" and not has_value:
                db.query(ScimMembership).filter_by(group_id=resource.id).delete()
                return
            # Also accepts Entra's documented legacy remove-with-value format.
            ids = member_ids(db, provider, value)
            total_members += len(ids)
            if total_members > 5000:
                raise ScimError(400, "Too many member operations in one request.", "tooMany")
            change_members(db, resource, ids, operation)
            return
        # Preserve the case of the resource identifier; attribute names/operators
        # are case-insensitive but SCIM resource IDs are exact strings.
        unqualified = path[len(GROUP_SCHEMA) + 1:] if path.lower().startswith(GROUP_SCHEMA.lower() + ":") else path
        match = re.fullmatch(r'members\[\s*value\s+eq\s+"([A-Za-z0-9_-]{1,36})"\s*\]', unqualified, re.IGNORECASE)
        if match and operation == "remove":
            db.query(ScimMembership).filter_by(group_id=resource.id, user_id=match[1]).delete()
            return
        raise ScimError(400, "Unsupported or read-only group path.", "invalidPath")

    initial_version = resource.version
    for entry in operations(payload):
        operation = entry.get("op", "")
        if not isinstance(operation, str) or operation.lower() not in {"add", "replace", "remove"}:
            raise ScimError(400, "Unsupported PATCH operation.", "invalidSyntax")
        operation = operation.lower()
        if entry.get("path") is None:
            if operation == "remove" or not isinstance(entry.get("value"), dict):
                raise ScimError(400, "This operation requires a path.", "invalidPath")
            for path, value in entry["value"].items():
                apply(operation, path, value, True)
        else:
            if operation != "remove" and "value" not in entry:
                raise ScimError(400, "PATCH value is required.", "invalidValue")
            apply(operation, entry["path"], entry.get("value"), "value" in entry)
    resource.version = initial_version + 1
    resource.modified_at = utcnow()
