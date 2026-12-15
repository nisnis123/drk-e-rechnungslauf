"""Independent, versioned budget controls; signed invoice plans stay immutable."""
from sqlalchemy import Column, Integer, String, Numeric, ForeignKey, Text, Boolean, event, true
from core.db_types import UTCDateTime
from database import Base
from models.audit import _immutable


class BudgetMonitoringPolicy(Base):
    __tablename__ = 'budget_monitoring_policy'
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=1, server_default='1')
    enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    yellow_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    orange_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    red_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    yellow = Column(Numeric(12, 2), nullable=False, default=80, server_default='80')
    orange = Column(Numeric(12, 2), nullable=False, default=100, server_default='100')
    red = Column(Numeric(12, 2), nullable=False, default=110, server_default='110')
    zero_limit = Column(Numeric(18, 2), nullable=False, default=100, server_default='100')


@event.listens_for(BudgetMonitoringPolicy.__table__, 'after_create')
def seed_policy(target, connection, **kw):
    connection.execute(target.insert(), {'id': 1})


class BudgetLimitApproval(Base):
    __tablename__ = 'budget_limit_approvals'
    id = Column(Integer, primary_key=True)
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'), nullable=False, index=True)
    budget_id = Column(Integer, ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False, index=True)
    board_unit_id = Column(Integer, ForeignKey('organizational_units.id', ondelete='RESTRICT'), nullable=False)
    content_revision = Column(Integer, nullable=False)
    policy_revision = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    actor_id = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    reason = Column(Text, nullable=False)
    created_at = Column(UTCDateTime, nullable=False)


event.listen(BudgetLimitApproval, 'before_update', _immutable)
event.listen(BudgetLimitApproval, 'before_delete', _immutable)
