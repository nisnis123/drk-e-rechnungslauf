from datetime import datetime, timezone

from sqlalchemy import Column, ForeignKey, Integer, Numeric, String, Index, event

from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True)
    actor_id = Column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    actor_name = Column(String(255), nullable=True)
    entity_type = Column(String(50), nullable=False, index=True)
    entity_id = Column(String(100), nullable=False, index=True)
    action = Column(String(100), nullable=False)
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (Index('ix_audit_entity_history', 'entity_type', 'entity_id', 'id'),
                      Index('ix_audit_created_at', 'created_at', 'id'))


class BudgetEntry(Base):
    __tablename__ = "budget_entries"
    id = Column(Integer, primary_key=True)
    budget_id = Column(ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id = Column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True, index=True)
    incoming_delta = Column(Numeric(18, 2), nullable=False, default=0)
    outgoing_delta = Column(Numeric(18, 2), nullable=False, default=0)
    reason = Column(String(100), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


def _immutable(mapper, connection, target):
    raise ValueError("Protokoll- und Buchungseinträge sind unveränderlich.")


for model in [AuditEvent, BudgetEntry]:
    event.listen(model, "before_update", _immutable)
    event.listen(model, "before_delete", _immutable)


def snapshot_actor(mapper, connection, target):
    from models.user import User
    if target.actor_id is not None and getattr(target, 'actor_type', 'user') == 'user':
        value = str(target.actor_id)
        if value.isdecimal():
            row = connection.execute(User.__table__.select().where(User.id == int(value))).mappings().first()
            if row:
                target.actor_name = ' '.join(p for p in (row['first_name'], row['last_name']) if p) or row['username']


event.listen(AuditEvent, 'before_insert', snapshot_actor)
