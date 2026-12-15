"""Discoverable schema for the attributes actually implemented by this service."""
from core.config import settings
from core.scim_protocol import GROUP_SCHEMA, USER_SCHEMA

SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Schema"
RESOURCE = "urn:ietf:params:scim:schemas:core:2.0:ResourceType"


def attribute(name, kind="string", *, required=False, multi=False, mutable="readWrite",
              exact=False, unique="none", sub=None, description=None):
    result = {"name": name, "type": kind, "multiValued": multi, "required": required,
              "mutability": mutable, "returned": "default", "uniqueness": unique,
              "description": description or name}
    if kind in {"string", "reference"}:
        result["caseExact"] = exact
    if sub:
        result["subAttributes"] = sub
    if kind == "reference":
        result["referenceTypes"] = ["User"]
    return result


def schema(kind):
    user = kind == "Users"
    attrs = [
        attribute("externalId", required=user, mutable="immutable", unique="server",
                  description="Microsoft Entra objectId (UUID); configure the attribute mapping explicitly."),
    ]
    if user:
        attrs += [attribute("userName", required=True, unique="server"), attribute("displayName"),
                  attribute("active", "boolean"),
                  attribute("name", "complex", sub=[attribute("givenName"), attribute("familyName"), attribute("formatted")]),
                  attribute("emails", "complex", multi=True, sub=[
                      attribute("value", required=True), attribute("type"),
                      attribute("primary", "boolean"), attribute("display")])]
    else:
        attrs += [attribute("displayName", required=True, unique="server"),
                  attribute("members", "complex", multi=True, sub=[
                      attribute("value", required=True, exact=True, mutable="immutable"),
                      attribute("$ref", "reference", mutable="readOnly"),
                      attribute("type", mutable="immutable")])]
    identifier = USER_SCHEMA if user else GROUP_SCHEMA
    return {"schemas": [SCHEMA], "id": identifier, "name": "User" if user else "Group",
            "description": "Invoice application provisioning schema", "attributes": attrs,
            "meta": {"resourceType": "Schema", "location": base() + "/Schemas/" + identifier}}


def base():
    return settings.APP_PUBLIC_URL.rstrip("/") + "/api/v1/scim/v2"


def resource_type(kind):
    name = "User" if kind == "Users" else "Group"
    return {"schemas": [RESOURCE], "id": name, "name": name, "endpoint": "/" + kind,
            "schema": USER_SCHEMA if kind == "Users" else GROUP_SCHEMA,
            "schemaExtensions": [], "meta": {"resourceType": "ResourceType",
                                            "location": base() + "/ResourceTypes/" + name}}


def configuration():
    return {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
            "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
            "filter": {"supported": True, "maxResults": 200},
            "changePassword": {"supported": False}, "sort": {"supported": False}, "etag": {"supported": True},
            "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Provisioning bearer credential",
                "description": "Expiring, provider-bound credential issued by an application administrator.",
                "primary": True}], "meta": {"resourceType": "ServiceProviderConfig",
                                           "location": base() + "/ServiceProviderConfig"}}
