"""Portable persisted values: document metadata, original bytes and naive UTC.

MySQL historically stored DATETIME without offsets. Preserve that contract on
PostgreSQL, normalizing aware inputs instead of relying on the session timezone.
Original PDF/XML/MIME bytes are never converted into JSON.
"""
from datetime import timezone

from sqlalchemy import DateTime, JSON, LargeBinary
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator

DocumentJSON = JSON().with_variant(JSONB(), "postgresql")
DocumentBytes = LargeBinary().with_variant(LONGBLOB(), "mysql")


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def __init__(self, timezone=False):
        # Retain compatibility with the old model declarations, but never emit
        # timestamptz: the API and session/lease logic use naive UTC consistently.
        super().__init__(timezone=False)

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
