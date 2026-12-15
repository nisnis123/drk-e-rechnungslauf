"""Retention policy, explicit legal holds and content-free deletion receipts."""
from sqlalchemy import Boolean, Column, Integer, String, ForeignKey, event
from core.db_types import UTCDateTime, DocumentJSON
from database import Base
from models.audit import _immutable


class RetentionConfiguration(Base):
    __tablename__ = "retention_configuration"
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    enabled = Column(Boolean, nullable=False, default=False)
    years = Column(DocumentJSON, nullable=False)
    scan_kind = Column(Integer, nullable=False, default=0)
    scan_after = Column(String(100), nullable=True)
    next_run_at = Column(UTCDateTime, nullable=True)
    last_run_at = Column(UTCDateTime, nullable=True)
    last_error = Column(String(80), nullable=True)


class RetentionHold(Base):
    __tablename__ = "retention_holds"
    id = Column(String(36), primary_key=True)
    scope = Column(String(20), nullable=False)
    target_id = Column(String(100), nullable=False)
    kind = Column(String(20), nullable=False)
    reason = Column(String(500), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    released_by = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    released_at = Column(UTCDateTime, nullable=True, index=True)
    release_reason = Column(String(500), nullable=True)


class RetentionRun(Base):
    __tablename__ = "retention_runs"
    id = Column(String(36), primary_key=True)
    created_at = Column(UTCDateTime, nullable=False)
    policy_revision = Column(Integer, nullable=False)
    kind = Column(String(20), nullable=False)
    examined = Column(Integer, nullable=False)
    deleted = Column(Integer, nullable=False)
    blocked = Column(Integer, nullable=False)
    # IDs/counts only: never preserve a second copy of deleted content.
    objects = Column(DocumentJSON, nullable=False)


class DeletedMailboxMessage(Base):
    """Opaque deduplication keys prevent a mailbox replay restoring deleted mail."""
    __tablename__ = "deleted_mailbox_messages"
    source_key = Column(String(64), primary_key=True)
    remote_key = Column(String(64), primary_key=True)
    deleted_at = Column(UTCDateTime, nullable=False)


event.listen(RetentionRun, "before_update", _immutable)
event.listen(RetentionRun, "before_delete", _immutable)
