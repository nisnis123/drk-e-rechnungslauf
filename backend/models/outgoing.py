"""Outgoing number ledger, scoped recipient snapshots and reusable templates."""
from sqlalchemy import Column, Integer, String, ForeignKey, Date, UniqueConstraint
from core.db_types import DocumentJSON, UTCDateTime
from database import Base


class NumberSequence(Base):
    __tablename__ = "outgoing_number_sequence"
    id = Column(Integer, primary_key=True, autoincrement=False)
    next_value = Column(Integer, nullable=False)


class OutgoingNumber(Base):
    __tablename__ = "outgoing_numbers"
    key = Column(String(36), primary_key=True)
    number = Column(String(100), nullable=False, unique=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False)
    invoice_date = Column(Date, nullable=False)
    invoice_id = Column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True, unique=True)
    created_at = Column(UTCDateTime, nullable=False)


class Recipient(Base):
    __tablename__ = "outgoing_recipients"
    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    name = Column(String(200), nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    data = Column(DocumentJSON, nullable=False)
    __table_args__ = (UniqueConstraint("budget_id", "fingerprint", name="uq_recipient_budget_snapshot"),)


class InvoiceTemplate(Base):
    __tablename__ = "invoice_templates"
    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=True)
    name = Column(String(100), nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    data = Column(DocumentJSON, nullable=False)
    editor_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
