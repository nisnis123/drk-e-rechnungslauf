"""Bounded SCIM protocol parsing; no dynamic SQL or path evaluation."""
import copy
import json
import logging
import re
from uuid import UUID

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from core.secrets import secret_hash

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
MAX_BODY = 1024 * 1024


class ScimError(Exception):
    def __init__(self, status, detail, scim_type=None):
        self.status, self.detail, self.scim_type = status, detail, scim_type


class ScimResponse(JSONResponse):
    media_type = "application/scim+json"


class ScimRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handle(request):
            try:
                return await original(request)
            except (ScimError, HTTPException, RequestValidationError, IntegrityError) as error:
                if isinstance(error, ScimError):
                    status, detail, kind = error.status, error.detail, error.scim_type
                elif isinstance(error, HTTPException):
                    status, detail, kind = error.status_code, str(error.detail), None
                elif isinstance(error, IntegrityError):
                    status, detail, kind = 409, "Resource conflicts with an existing identity.", "uniqueness"
                else:
                    status, detail, kind = 400, "Invalid request parameters.", "invalidValue"
                content = {"schemas": [ERROR_SCHEMA], "status": str(status), "detail": detail}
                if kind:
                    content["scimType"] = kind
                return ScimResponse(content, status_code=status,
                                    headers={"WWW-Authenticate": "Bearer"} if status == 401 else None)
            except Exception:
                # Do not include body, headers or exception values: provisioning
                # requests contain personal data and bearer credentials.
                logging.error("Unexpected SCIM request failure")
                return ScimResponse({"schemas": [ERROR_SCHEMA], "status": "500",
                                     "detail": "Internal provisioning error."}, status_code=500)
        return handle


def lower_keys(value):
    if not isinstance(value, dict):
        raise ScimError(400, "A JSON object is required.", "invalidValue")
    lowered = {key.lower(): item for key, item in value.items()}
    if len(lowered) != len(value):
        raise ScimError(400, "Duplicate case-insensitive attribute names.", "invalidSyntax")
    return lowered


def unique_object(pairs):
    result, seen = {}, set()
    for key, value in pairs:
        if key.lower() in seen:
            raise ValueError("Duplicate attribute")
        result[key] = value
        seen.add(key.lower())
    return result


async def read_payload(request, schema):
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in {"application/json", "application/scim+json"}:
        raise ScimError(415, "Content-Type must be application/scim+json.")
    length = request.headers.get("content-length")
    if length and (len(length) > 10 or not length.isdigit() or int(length) > MAX_BODY):
        raise ScimError(413, "SCIM request exceeds the size limit.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY:
            raise ScimError(413, "SCIM request exceeds the size limit.")
    try:
        def reject_constant(value):
            raise ValueError("Non-finite number")
        value = lower_keys(json.loads(body, object_pairs_hook=unique_object, parse_constant=reject_constant))
    except (ValueError, UnicodeError, RecursionError):
        raise ScimError(400, "Invalid JSON document.", "invalidSyntax")
    schemas = value.get("schemas")
    if not isinstance(schemas, list) or schema not in schemas:
        raise ScimError(400, "The required SCIM schema is missing.", "invalidValue")
    return value


def string(value, name, *, maximum=255, required=False):
    if value is None and not required:
        return None
    if (not isinstance(value, str) or len(value) > maximum or (required and not value.strip())
            or any(ord(character) < 32 for character in value)):
        raise ScimError(400, f"Invalid {name}; maximum length is {maximum}.", "invalidValue")
    return value


def object_id(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ScimError(400, "externalId must be the Microsoft objectId (UUID). Configure the attribute mapping.", "invalidValue")
    try:
        return str(UUID(value))
    except ValueError:
        raise ScimError(400, "externalId must be the Microsoft objectId (UUID).", "invalidValue")


def boolean(value):
    if isinstance(value, bool):
        return value
    # Entra on-demand/legacy PATCH still emits these exact textual booleans.
    if isinstance(value, str) and value.lower() in {"true", "false"}:
        return value.lower() == "true"
    raise ScimError(400, "active must be a boolean.", "invalidValue")


def name_key(value):
    return secret_hash(value.casefold())


def external_key(value):
    return secret_hash(object_id(value))


def check_version(request, version):
    supplied = request.headers.get("if-match")
    if supplied is not None and supplied not in {f'W/"{version}"', f'"{version}"', "*"}:
        raise ScimError(412, "The resource was modified. Retrieve its current version.")


def page_options(request):
    for name in ("startIndex", "count", "filter", "attributes", "excludedAttributes"):
        if len(request.query_params.getlist(name)) > 1:
            raise ScimError(400, "Duplicate query parameter.", "invalidSyntax")
    if request.query_params.get("sortBy") or request.query_params.get("sortOrder"):
        raise ScimError(400, "Sorting is not supported.", "invalidValue")
    try:
        start = max(1, int(request.query_params.get("startIndex", "1")))
        count = min(200, max(0, int(request.query_params.get("count", "100"))))
    except (ValueError, OverflowError):
        raise ScimError(400, "Invalid pagination parameters.", "invalidValue")
    if start > 1_000_000_000:
        raise ScimError(400, "startIndex exceeds the supported range.", "invalidValue")
    return start, count


def project(resource, request):
    includes = request.query_params.get("attributes", "")
    excludes = request.query_params.get("excludedAttributes", "")
    if includes and excludes:
        raise ScimError(400, "Use attributes or excludedAttributes, not both.", "invalidValue")
    if len(includes) + len(excludes) > 1024:
        raise ScimError(400, "Attribute selection is too long.", "invalidValue")
    original = copy.deepcopy(resource)
    if includes:
        result = {key: original[key] for key in ("id", "schemas") if key in original}
        for path in includes.split(","):
            names = path.strip().lower().split(".")
            key = next((key for key in original if key.lower() == names[0]), None)
            if key is None:
                continue
            if len(names) == 1:
                result[key] = original[key]
            elif len(names) == 2 and isinstance(original[key], dict):
                subkey = next((sub for sub in original[key] if sub.lower() == names[1]), None)
                if subkey:
                    result.setdefault(key, {})[subkey] = original[key][subkey]
        return result
    for path in excludes.split(","):
        names = path.strip().lower().split(".")
        key = next((key for key in original if key.lower() == names[0]), None)
        if key is None or key in {"id", "schemas"}:
            continue
        if len(names) == 1:
            original.pop(key)
        elif len(names) == 2 and isinstance(original[key], dict):
            subkey = next((sub for sub in original[key] if sub.lower() == names[1]), None)
            if subkey:
                original[key].pop(subkey)
    return original


def filter_expression(source, fields):
    """Equality, parenthesis and bounded AND/OR expressions used by Entra.

    Unsupported operators are rejected explicitly; never fall back to a broad
    unfiltered query when a matching expression cannot be understood.
    """
    if not source:
        return None
    if len(source) > 2048:
        raise ScimError(400, "Filter is too long.", "invalidFilter")
    pattern = re.compile(r'\s*(\(|\)|"(?:[^"\\]|\\.)*"|[A-Za-z][A-Za-z0-9_.:-]*)')
    tokens, position = [], 0
    while position < len(source):
        if not source[position:].strip():
            break
        match = pattern.match(source, position)
        if not match or len(tokens) >= 100:
            raise ScimError(400, "Unsupported filter syntax.", "invalidFilter")
        tokens.append(match[1])
        position = match.end()
    cursor = 0

    def take():
        nonlocal cursor
        if cursor >= len(tokens):
            raise ScimError(400, "Incomplete filter.", "invalidFilter")
        value = tokens[cursor]
        cursor += 1
        return value

    def atom(depth):
        value = take()
        if value == "(":
            if depth >= 8:
                raise ScimError(400, "Filter nesting exceeds the limit.", "invalidFilter")
            expression = disjunction(depth + 1)
            if take() != ")":
                raise ScimError(400, "Unbalanced filter.", "invalidFilter")
            return expression
        field = value.lower()
        if field not in fields or take().lower() != "eq":
            raise ScimError(400, "Only equality on supported attributes is available.", "invalidFilter")
        raw = take()
        try:
            operand = json.loads(raw)
        except ValueError:
            raise ScimError(400, "Filter values must be JSON strings or booleans.", "invalidFilter")
        if not isinstance(operand, (str, bool)):
            raise ScimError(400, "Unsupported filter value.", "invalidFilter")
        return fields[field](operand)

    def conjunction(depth):
        nonlocal cursor
        terms = [atom(depth)]
        while cursor < len(tokens) and tokens[cursor].lower() == "and":
            cursor += 1
            terms.append(atom(depth))
        return and_(*terms)

    def disjunction(depth):
        nonlocal cursor
        terms = [conjunction(depth)]
        while cursor < len(tokens) and tokens[cursor].lower() == "or":
            cursor += 1
            terms.append(conjunction(depth))
        return or_(*terms)

    expression = disjunction(0)
    if cursor != len(tokens):
        raise ScimError(400, "Unsupported trailing filter content.", "invalidFilter")
    return expression
