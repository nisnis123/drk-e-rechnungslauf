"""SCIM 2.0 Users/Groups for Microsoft Entra provisioning."""
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import false

from core import scim_discovery
from core.browser_sessions import utcnow
from core.provisioning import security_event
from core.scim_auth import Provisioner, authenticate
from core.scim_patch import patch_group, patch_user
from core.scim_protocol import (
    GROUP_SCHEMA, LIST_SCHEMA, PATCH_SCHEMA, USER_SCHEMA, ScimError, ScimResponse, ScimRoute,
    check_version, external_key, filter_expression, name_key, page_options, project, read_payload,
)
from core.scim_resources import (
    create_group, create_user, group_resource, location, update_group, update_user, user_resource,
)
from models.identity import BrowserSession, UserIdentity
from models.provisioning import ScimGroup, ScimMembership, ScimUser

router = APIRouter(prefix="/scim/v2", tags=["SCIM"], route_class=ScimRoute)


def listing(resources, start=1, total=None):
    return {"schemas": [LIST_SCHEMA], "totalResults": len(resources) if total is None else total,
            "startIndex": start, "itemsPerPage": len(resources), "Resources": resources}


def finish(context, content, status=200, headers=None):
    context.db.commit()
    return ScimResponse(content, status_code=status, headers=headers)


@router.get("/ServiceProviderConfig")
def service_configuration(context: Provisioner = Depends(authenticate)):
    return finish(context, scim_discovery.configuration())


@router.get("/Schemas")
def schemas(context: Provisioner = Depends(authenticate)):
    return finish(context, listing([scim_discovery.schema(kind) for kind in ("Users", "Groups")]))


@router.get("/Schemas/{schema_id}")
def schema(schema_id: str, context: Provisioner = Depends(authenticate)):
    if schema_id not in {USER_SCHEMA, GROUP_SCHEMA}:
        raise ScimError(404, "Schema not found.")
    return finish(context, scim_discovery.schema("Users" if schema_id == USER_SCHEMA else "Groups"))


@router.get("/ResourceTypes")
def resource_types(context: Provisioner = Depends(authenticate)):
    return finish(context, listing([scim_discovery.resource_type(kind) for kind in ("Users", "Groups")]))


@router.get("/ResourceTypes/{resource_type}")
def resource_type(resource_type: str, context: Provisioner = Depends(authenticate)):
    if resource_type not in {"User", "Group"}:
        raise ScimError(404, "Resource type not found.")
    return finish(context, scim_discovery.resource_type(resource_type + "s"))


def model_for(kind):
    if kind not in {"Users", "Groups"}:
        raise ScimError(404, "Resource type not found.")
    return ScimUser if kind == "Users" else ScimGroup


def resource_for(context, kind, resource_id):
    result = context.db.query(model_for(kind)).filter_by(
        id=resource_id, provider_key=context.provider["key"], deleted=False).first()
    if result is None or result.id != resource_id:
        raise ScimError(404, "Resource not found.")
    return result


def includes_members(request):
    excluded = {path.strip().lower() for path in request.query_params.get("excludedAttributes", "").split(",")}
    included = {path.strip().lower() for path in request.query_params.get("attributes", "").split(",")}
    return "members" not in excluded and (included == {""} or "members" in included)


def representation(context, kind, resource, request):
    if kind == "Users":
        return user_resource(context.db, resource)
    return group_resource(context.db, resource, include_members=includes_members(request))


def result(context, kind, resource, request, status=200):
    context.db.flush()
    content = project(representation(context, kind, resource, request), request)
    return finish(context, content, status, {
        "ETag": f'W/"{resource.version}"', "Location": location(kind, resource.id)})


def record(context, action, kind, resource):
    security_event(context.db, "scim." + action, actor_type="scim", actor_id=context.credential_id,
                   target_id=resource.id, provider_key=context.provider["key"],
                   details={"resource_type": kind, "version": resource.version})


@router.get("/{kind}")
def list_resources(kind: str, request: Request, context: Provisioner = Depends(authenticate)):
    model = model_for(kind)
    start, count = page_options(request)
    if kind == "Groups" and includes_members(request):
        count = min(count, 10)  # Bound expanded responses for large groups.
    query = context.db.query(model).filter_by(provider_key=context.provider["key"], deleted=False)

    def string_compare(column, value, transform=lambda text: text):
        if not isinstance(value, str):
            raise ScimError(400, "This filter attribute requires a string.", "invalidFilter")
        return column == transform(value)

    def external_compare(value):
        if not isinstance(value, str):
            raise ScimError(400, "externalId filter requires a string.", "invalidFilter")
        try:
            return model.external_key == external_key(value)
        except ScimError:
            return false()

    fields = {"id": lambda value: string_compare(model.id, value) if isinstance(value, str) and value == value.lower() else false(),
              "externalid": external_compare}
    if kind == "Users":
        query = query.join(UserIdentity, UserIdentity.id == ScimUser.identity_id)
        fields["username"] = lambda value: string_compare(model.name_key, value, name_key)

        def active_compare(value):
            if type(value) is not bool:
                raise ScimError(400, "active filter requires a boolean.", "invalidFilter")
            return UserIdentity.active.is_(value)
        fields["active"] = active_compare
    else:
        fields["displayname"] = lambda value: string_compare(model.name_key, value, name_key)
    expression = filter_expression(request.query_params.get("filter"), fields)
    if expression is not None:
        query = query.filter(expression)
    total = query.count()
    resources = query.order_by(model.id).offset(start - 1).limit(count).all() if count else []
    content = [project(representation(context, kind, item, request), request) for item in resources]
    # Validate projection even for an empty list.
    project({}, request)
    return finish(context, listing(content, start, total))


@router.get("/{kind}/{resource_id}")
def get_resource(kind: str, resource_id: str, request: Request, context: Provisioner = Depends(authenticate)):
    return result(context, kind, resource_for(context, kind, resource_id), request)


@router.post("/{kind}")
async def post_resource(kind: str, request: Request, context: Provisioner = Depends(authenticate)):
    model_for(kind)
    payload = await read_payload(request, USER_SCHEMA if kind == "Users" else GROUP_SCHEMA)
    resource = (create_user if kind == "Users" else create_group)(context.db, context.provider, payload)
    record(context, "created", kind, resource)
    return result(context, kind, resource, request, 201)


@router.put("/{kind}/{resource_id}")
async def put_resource(kind: str, resource_id: str, request: Request, context: Provisioner = Depends(authenticate)):
    resource = resource_for(context, kind, resource_id)
    check_version(request, resource.version)
    payload = await read_payload(request, USER_SCHEMA if kind == "Users" else GROUP_SCHEMA)
    (update_user if kind == "Users" else update_group)(context.db, context.provider, resource, payload, replace=True)
    record(context, "replaced", kind, resource)
    return result(context, kind, resource, request)


@router.patch("/{kind}/{resource_id}")
async def patch_resource(kind: str, resource_id: str, request: Request, context: Provisioner = Depends(authenticate)):
    resource = resource_for(context, kind, resource_id)
    check_version(request, resource.version)
    payload = await read_payload(request, PATCH_SCHEMA)
    (patch_user if kind == "Users" else patch_group)(context.db, context.provider, resource, payload)
    record(context, "patched", kind, resource)
    return result(context, kind, resource, request)


@router.delete("/{kind}/{resource_id}")
def delete_resource(kind: str, resource_id: str, request: Request, context: Provisioner = Depends(authenticate)):
    resource = resource_for(context, kind, resource_id)
    check_version(request, resource.version)
    resource.deleted = True
    resource.name_key = resource.external_key = None
    resource.modified_at = utcnow()
    resource.version += 1
    if kind == "Users":
        identity = context.db.get(UserIdentity, resource.identity_id)
        identity.active = False
        context.db.query(BrowserSession).filter_by(identity_id=identity.id).delete()
        affected_groups = context.db.query(ScimMembership.group_id).filter_by(user_id=resource.id)
        context.db.query(ScimGroup).filter(ScimGroup.id.in_(affected_groups)).update(
            {ScimGroup.version: ScimGroup.version + 1, ScimGroup.modified_at: utcnow()},
            synchronize_session=False)
        context.db.query(ScimMembership).filter_by(user_id=resource.id).delete()
    else:
        resource.mapped_roles = []
        context.db.query(ScimMembership).filter_by(group_id=resource.id).delete()
    record(context, "deleted", kind, resource)
    context.db.commit()
    return Response(status_code=204)
