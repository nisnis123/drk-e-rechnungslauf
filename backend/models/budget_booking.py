"""Immutable manual transactions; corrections are separate reversal records."""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Date, Numeric, ForeignKey, UniqueConstraint, CheckConstraint, event
from core.db_types import UTCDateTime
from database import Base
from models.audit import _immutable


class BudgetBooking(Base):
    __tablename__ = "budget_bookings"
    __table_args__ = (
        UniqueConstraint("actor_id", "request_id", name="uq_budget_booking_request"),
        CheckConstraint("amount > 0", name="ck_budget_booking_amount"),
        CheckConstraint("kind IN ('expense', 'income')", name="ck_budget_booking_kind"),
    )
    id = Column(Integer, primary_key=True)
    budget_id = Column(ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False, index=True)
    entry_id = Column(ForeignKey("budget_entries.id", ondelete="RESTRICT"), nullable=False, unique=True)
    reversal_of_id = Column(ForeignKey("budget_bookings.id", ondelete="RESTRICT"), unique=True)
    actor_id = Column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    actor_name = Column(String(255), nullable=False)
    request_id = Column(String(36), nullable=False)
    kind = Column(String(10), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    booking_date = Column(Date, nullable=False)
    payment_method = Column(String(20), nullable=False)
    description = Column(String(2000), nullable=False)
    counterparty = Column(String(200), nullable=False)
    reference = Column(String(200), nullable=False)
    authorization_reference = Column(String(1000), nullable=False)
    reversal_reason = Column(String(1000), nullable=True)
    created_at = Column(UTCDateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


event.listen(BudgetBooking, "before_update", _immutable)
event.listen(BudgetBooking, "before_delete", _immutable)
