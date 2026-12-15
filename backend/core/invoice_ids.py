"""Canonical UUID strings keep invoice IDs compatible with JSON and audit payloads."""
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, WithJsonSchema


UUID_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def canonical_uuid(value: str) -> str:
    return str(UUID(value))


def migrated_record_uuid(scope: str, value: int) -> str:
    """Cross-check the stored UUID for legacy data during restore verification."""
    digest = sha256(f"drk-invoice-uuid/v1/{scope}/{value}".encode()).hexdigest()
    return str(UUID(hex=digest[:12] + "8" + digest[13:16] + "8" + digest[17:32]))


InvoiceId = Annotated[str, AfterValidator(canonical_uuid), WithJsonSchema({"type": "string", "format": "uuid"})]
