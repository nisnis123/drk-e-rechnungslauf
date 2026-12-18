"""Successful movements only. No raw statements, IBANs or unmatched rows."""
from sqlalchemy import Column, ForeignKey, Integer, String, event

from core.db_types import DocumentJSON, UTCDateTime
from core.browser_sessions import utcnow
from database import Base
from models.audit import _immutable


class ImportedMovement(Base):
    __tablename__ = 'imported_movements'
    source = Column(String(64), primary_key=True)
    bank_key = Column(String(64), unique=True)
    scope = Column(String(64), nullable=False, index=True)
    signature = Column(String(64), nullable=False)
    decision = Column(String(64), nullable=False)
    actor_id = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    targets = Column(DocumentJSON, nullable=False)
    created_at = Column(UTCDateTime, nullable=False, default=utcnow)


event.listen(ImportedMovement, 'before_update', _immutable)
event.listen(ImportedMovement, 'before_delete', _immutable)
