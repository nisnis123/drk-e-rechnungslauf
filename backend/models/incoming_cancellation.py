"""Supplier cancellations and independently confirmed expense refunds."""
from uuid import uuid4

from sqlalchemy import Uuid, Column, Date, ForeignKey, Index, Integer, Numeric, String, Text, text
from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime
from database import Base


class IncomingCancellation(Base):
    __tablename__ = 'incoming_cancellations'
    __table_args__ = (Index('uq_incoming_full_cancellation', 'original_invoice_id', unique=True,
                            postgresql_where=text("kind = 'storno'"), sqlite_where=text("kind = 'storno'")),)
    id = Column(Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    version = Column(Integer, nullable=False, default=1)
    fingerprint = Column(String(64), nullable=False, unique=True)
    identity_key = Column(String(64), nullable=False, index=True)
    semantic_hash = Column(String(64), nullable=False)
    reference_number = Column(String(100), index=True)
    source_document_id = Column(String(36), ForeignKey('inbox_documents.id', ondelete='SET NULL'), unique=True)
    duplicate_of_id = Column(ForeignKey('incoming_cancellations.id', ondelete='RESTRICT'))
    original_invoice_id = Column(ForeignKey('invoices.id', ondelete='RESTRICT'), index=True)
    budget_id = Column(Integer, ForeignKey('budgets.id', ondelete='RESTRICT'))
    state = Column(String(20), nullable=False, default='review')
    kind = Column(String(16), nullable=False, default='storno', server_default='storno')
    budget_credit = Column(DocumentJSON)
    budget_released = Column(DocumentJSON)
    invoice_number = Column(String(100))
    amount = Column(Numeric(18,2))
    currency = Column(String(3))
    reason = Column(Text, nullable=False, default='')
    document_data = Column(DocumentJSON, nullable=False)
    validation_report = Column(DocumentJSON, nullable=False)
    file_blob = Column(DocumentBytes)
    xml_blob = Column(DocumentBytes)
    file_name = Column(String(255))
    xml_name = Column(String(255))
    created_at = Column(UTCDateTime, nullable=False)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'))
    applied_at = Column(UTCDateTime)
    confirmed_at = Column(UTCDateTime)
    confirmed_by = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'))
    booking_date = Column(Date)
    journal_entry_id = Column(Integer, ForeignKey('budget_entries.id', ondelete='SET NULL'), unique=True)
    notified_version = Column(Integer, nullable=False, default=0)
