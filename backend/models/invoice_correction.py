"""Issued customer credit notes and evidence for payments and offsets."""
from uuid import uuid4

from sqlalchemy import CheckConstraint, Column, Date, ForeignKey, Integer, Numeric, String, Text, Uuid

from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime
from database import Base


class OutgoingCredit(Base):
    __tablename__ = 'outgoing_credits'

    id = Column(Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    invoice_id = Column(ForeignKey('invoices.id', ondelete='RESTRICT'), nullable=False, index=True)
    original_version = Column(Integer, nullable=False)
    number_key = Column(ForeignKey('outgoing_numbers.key', ondelete='RESTRICT'), nullable=False, unique=True)
    invoice_number = Column(String(100), nullable=False, unique=True)
    state = Column(String(12), nullable=False, default='draft')
    kind = Column(String(12), nullable=False, default='partial', server_default='partial')
    inputs = Column(DocumentJSON, nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    document_format = Column(String(16), nullable=False)
    document_data = Column(DocumentJSON, nullable=False)
    validation_report = Column(DocumentJSON, nullable=False)
    file_blob = Column(DocumentBytes, nullable=False)
    xml_blob = Column(DocumentBytes, nullable=False)
    file_name = Column(String(255), nullable=False)
    xml_name = Column(String(255), nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    created_by = Column(ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    issued_at = Column(UTCDateTime)
    mail_id = Column(ForeignKey('mail_outbox.id', ondelete='SET NULL'), unique=True)
    refund_invoice_id = Column(ForeignKey('invoices.id', ondelete='SET NULL'), unique=True)


class SupplierCreditShare(Base):
    """Approval budget and actual cash-year budget of each received portion."""
    __tablename__ = 'supplier_credit_shares'
    __table_args__ = (CheckConstraint('amount > 0', name='ck_supplier_share_positive'),)
    settlement_id = Column(ForeignKey('invoice_settlements.id', ondelete='CASCADE'), primary_key=True)
    source_id = Column(ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True)
    budget_id = Column(ForeignKey('budgets.id', ondelete='RESTRICT'), index=True, nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)


class InvoiceSettlement(Base):
    __tablename__ = 'invoice_settlements'
    __table_args__ = (
        CheckConstraint('amount > 0', name='ck_invoice_settlement_positive'),
        CheckConstraint("(kind = 'offset') = (offset_number IS NOT NULL)", name='ck_invoice_settlement_offset'),
        CheckConstraint('invoice_id <> offset_invoice_id', name='ck_invoice_settlement_distinct'),
    )

    id = Column(Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    reverses_id = Column(Uuid(as_uuid=False), ForeignKey('invoice_settlements.id', ondelete='SET NULL'), unique=True)
    return_details = Column(DocumentJSON)
    invoice_id = Column(ForeignKey('invoices.id', ondelete='SET NULL'), index=True)
    invoice_number = Column(String(100), nullable=False)
    offset_invoice_id = Column(ForeignKey('invoices.id', ondelete='SET NULL'), index=True)
    # Keep the business reference even if the offset invoice eventually expires.
    offset_number = Column(String(100))
    kind = Column(String(12), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    booking_date = Column(Date, nullable=False)
    evidence = Column(Text, nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    created_by = Column(ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
