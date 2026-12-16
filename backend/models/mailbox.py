"""Mailbox settings and durable incoming-document work queue."""
from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Integer, String, Text, UniqueConstraint, event
from core.db_types import DocumentBytes as LONGBLOB

from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base
from sqlalchemy.orm import deferred


class MailboxConfiguration(Base):
    __tablename__ = "mailbox_configuration"
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    active = Column(JSON, nullable=True)
    candidate = Column(JSON, nullable=True)
    tested_revision = Column(String(36), nullable=True)
    tested_at = Column(DateTime, nullable=True)


class MailboxCursor(Base):
    __tablename__ = "mailbox_cursors"
    source_key = Column(String(64), primary_key=True)
    cursor_encrypted = Column(Text, nullable=True)
    lease_id = Column(String(36), nullable=True)
    lease_until = Column(DateTime, nullable=True)
    next_poll_at = Column(DateTime, nullable=True)
    last_success_at = Column(DateTime, nullable=True)
    last_error_code = Column(String(80), nullable=True)


class InboxMessage(Base):
    __tablename__ = "inbox_messages"
    id = Column(String(36), primary_key=True)
    source_key = Column(String(64), nullable=False)
    remote_key = Column(String(64), nullable=False)
    remote_id = Column(Text, nullable=False)
    message_id = Column(String(998), nullable=True)
    subject = Column(String(500), nullable=False)
    sender = Column(String(254), nullable=True)
    preview_text = Column(Text, nullable=True)
    received_at = Column(DateTime, nullable=True)
    imported_at = Column(DateTime, nullable=False)
    raw_sha256 = Column(String(64), nullable=True, index=True)
    raw_message = Column(LONGBLOB, nullable=True)
    status = Column(String(30), nullable=False, default="new", index=True)
    error_code = Column(String(80), nullable=True)
    version = Column(Integer, nullable=False, default=1)
    disposition_reason = Column(String(500), nullable=True)
    __table_args__ = (UniqueConstraint("source_key", "remote_key", name="uq_inbox_remote_message"),)


class InboxMailboxAction(Base):
    """One durable read-and-move request per completed/discarded message."""
    __tablename__ = "inbox_mailbox_actions"
    message_id = Column(String(36), ForeignKey("inbox_messages.id", ondelete="RESTRICT"), primary_key=True)
    target = Column(String(20), nullable=False)
    state = Column(String(20), nullable=False, default="queued", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    lease_id = Column(String(36), nullable=True)
    lease_until = Column(DateTime, nullable=True)
    next_attempt_at = Column(DateTime, nullable=True)
    error_code = Column(String(80), nullable=True)
    completed_at = Column(DateTime, nullable=True)


class InboxDocument(Base):
    __tablename__ = "inbox_documents"
    id = Column(String(36), primary_key=True)
    message_id = Column(String(36), ForeignKey("inbox_messages.id", ondelete="RESTRICT"), nullable=False, index=True)
    related_to = Column(String(36), nullable=True, index=True)
    filename = Column(String(255), nullable=False)
    media_type = Column(String(100), nullable=False)
    sha256 = Column(String(64), nullable=False, index=True)
    match_number = Column(String(64), index=True)
    content = Column(LONGBLOB, nullable=False)
    check_cache = deferred(Column(JSON, nullable=True))
    status = Column(String(30), nullable=False, default="new", index=True)
    error_code = Column(String(80), nullable=True)
    extracted = Column(JSON, nullable=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=True)
    invoice_id = Column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True, index=True)
    assignment_rule_id = Column(String(36), nullable=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False)
    modified_at = Column(DateTime, nullable=False)


@event.listens_for(InboxDocument, 'before_insert')
@event.listens_for(InboxDocument, 'before_update')
def index_inbox_number(mapper, connection, row):
    from core.invoice_identity import match_number
    extracted = row.extracted or {}
    row.match_number = match_number((extracted.get('metadata') or {}).get('rechnungsnummer')
                                    or (extracted.get('pdf_hints') or {}).get('invoice_number'))


class InboxRule(Base):
    __tablename__ = "inbox_rules"
    __table_args__ = (CheckConstraint(
        "coalesce(trim(buyer_reference), '') <> '' OR coalesce(trim(order_reference), '') <> ''",
        name="ck_inbox_rule_reference"),)
    id = Column(String(36), primary_key=True)
    label = Column(String(100), nullable=False)
    sender = Column(String(254))
    buyer_reference = Column(String(100))
    order_reference = Column(String(100))
    seller_id = Column(String(100))
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False)


class InboxBuyerReference(Base):
    """Permanent allocations, including abandoned drafts. The issuing budget never changes."""
    __tablename__ = "inbox_buyer_references"
    request_id = Column(String(36), primary_key=True)
    serial = Column(Integer, nullable=False, unique=True)
    reference = Column(String(100), nullable=False, unique=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False)
    rule_id = Column(String(36), ForeignKey("inbox_rules.id", ondelete="RESTRICT"), unique=True)
    created_at = Column(DateTime, nullable=False)
