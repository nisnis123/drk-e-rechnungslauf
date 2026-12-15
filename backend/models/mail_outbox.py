from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Column, ForeignKey, Integer, String
from core.db_types import DocumentBytes as LONGBLOB

from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base


class MailOutbox(Base):
    __tablename__ = "mail_outbox"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    request_id = Column(String(36), index=True)
    invoice_id = Column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True)
    purpose = Column(String(50), nullable=True)
    # Immutable kind -> content key metadata retains cadence across sent digests.
    notification_kinds = Column(JSON, nullable=True)
    sender = Column(String(254), nullable=False)
    recipients = Column(JSON, nullable=False)
    message = Column(LONGBLOB, nullable=False)
    # SMTP has no exactly-once contract after a lost acknowledgement.
    state = Column(String(20), nullable=False, default="queued", index=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    attempted_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    error_code = Column(String(50), nullable=True)
    transport_key = Column(String(64), nullable=True)
    attempt_id = Column(String(36), nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    provider_reference = Column(JSON, nullable=True)


class MailDiagnostic(Base):
    """Short-lived technical data, separate from the permanent audit of access."""
    __tablename__ = "mail_diagnostics"
    mail_id = Column(String(36), ForeignKey("mail_outbox.id", ondelete="CASCADE"), primary_key=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    entries = Column(JSON, nullable=False, default=list)
