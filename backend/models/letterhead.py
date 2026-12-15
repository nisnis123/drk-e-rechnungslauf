"""Separate draft and published letterhead; generated invoice files stay immutable."""
from sqlalchemy import Column, Integer, LargeBinary, String
from sqlalchemy.orm import deferred
from core.db_types import DocumentJSON
from database import Base

class InvoiceLetterhead(Base):
    __tablename__ = 'invoice_letterhead'
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=1)
    name = Column(String(100), nullable=False, default='DRK-Briefpapier')
    layout = Column(DocumentJSON, nullable=False)
    first_image = deferred(Column(LargeBinary))
    following_image = deferred(Column(LargeBinary))
    source_hash = Column(String(64))
    preview_revision = Column(Integer)
    active = Column(DocumentJSON)
    active_first_image = deferred(Column(LargeBinary))
    active_following_image = deferred(Column(LargeBinary))
