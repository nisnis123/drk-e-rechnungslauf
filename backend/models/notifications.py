"""Durable, transactional notification receipts and per-recipient delivery windows."""
from sqlalchemy import Column, ForeignKey, Integer, String, Text, event
from core.db_types import UTCDateTime, DocumentJSON
from database import Base


class NotificationSchedule(Base):
    __tablename__ = 'notification_schedule'
    id = Column(Integer, primary_key=True, autoincrement=False)
    last_checked_at = Column(UTCDateTime)
    last_reminder_day = Column(String(10))


@event.listens_for(NotificationSchedule.__table__, 'after_create')
def seed_schedule(target, connection, **kw):
    connection.execute(target.insert(), {'id': 1})


class NotificationWindow(Base):
    __tablename__ = 'notification_windows'
    recipient = Column(String(254), primary_key=True)
    kind = Column(String(24), primary_key=True)
    content_key = Column(String(64))
    queued_at = Column(UTCDateTime, nullable=False)
    mail_id = Column(String(36), ForeignKey('mail_outbox.id', ondelete='SET NULL'))


class TaskNotificationReceipt(Base):
    __tablename__ = 'task_notification_receipts'
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True)
    recipient = Column(String(254), primary_key=True)
    task_key = Column(String(64), nullable=False)
    queued_at = Column(UTCDateTime, nullable=False)


class OutgoingCompletionNotice(Base):
    __tablename__ = 'outgoing_completion_notices'
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    completed_at = Column(UTCDateTime, nullable=False)
    processed_at = Column(UTCDateTime, index=True)
    mail_id = Column(String(36), ForeignKey('mail_outbox.id', ondelete='SET NULL'))


class NotificationPreference(Base):
    __tablename__ = 'notification_preferences'
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    revision = Column(Integer, nullable=False, default=1)
    intervals = Column(DocumentJSON, nullable=False, default=dict)


class NotificationEvent(Base):
    __tablename__ = 'notification_events'
    id = Column(Integer, primary_key=True, autoincrement=True)
    request_id = Column(String(36), index=True)
    recipient = Column(String(254), nullable=False)
    kind = Column(String(24), nullable=False)
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'))
    budget_id = Column(Integer, ForeignKey('budgets.id', ondelete='CASCADE'))
    detail = Column(Text, nullable=False)
    created_at = Column(UTCDateTime, nullable=False)
    processed_at = Column(UTCDateTime, index=True)
    mail_id = Column(String(36), ForeignKey('mail_outbox.id', ondelete='SET NULL'))
    source_mail_id = Column(String(36), ForeignKey('mail_outbox.id', ondelete='CASCADE'))
