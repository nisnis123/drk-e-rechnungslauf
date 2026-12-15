"""One immutable cancellation document and terminal decision per original invoice."""
from sqlalchemy import Column, ForeignKey, Integer, String
from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime
from database import Base


class OutgoingCancellation(Base):
    __tablename__ = "outgoing_cancellations"

    invoice_id = Column(ForeignKey("invoices.id", ondelete="RESTRICT"), primary_key=True)
    original_version = Column(Integer, nullable=False)
    number_key = Column(String(36), ForeignKey("outgoing_numbers.key", ondelete="RESTRICT"), unique=True)
    invoice_number = Column(String(100), unique=True)
    created_at = Column(UTCDateTime, nullable=False)
    completed_at = Column(UTCDateTime)
    delivered_at = Column(UTCDateTime)
    completed_by = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"))
    mode = Column(String(16))
    document_format = Column(String(16))
    document_data = Column(DocumentJSON)
    validation_report = Column(DocumentJSON)
    file_blob = Column(DocumentBytes)
    xml_blob = Column(DocumentBytes)
    file_name = Column(String(255))
    xml_name = Column(String(255))
    mail_id = Column(String(36), ForeignKey("mail_outbox.id", ondelete="SET NULL"))
