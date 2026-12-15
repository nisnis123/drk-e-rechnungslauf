"""Task receipts, twelve-hour digests and daily reminders; no historical mail replay."""
from alembic import op
import sqlalchemy as sa

revision = '0020_notifications'
down_revision = '0019_retention'
branch_labels = depends_on = None


def upgrade():
    schedule = op.create_table('notification_schedule',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('last_checked_at', sa.DateTime()),
        sa.Column('last_reminder_day', sa.String(10)))
    op.bulk_insert(schedule, [{'id': 1}])
    op.create_table('notification_windows',
        sa.Column('recipient', sa.String(254), primary_key=True),
        sa.Column('kind', sa.String(24), primary_key=True),
        sa.Column('queued_at', sa.DateTime(), nullable=False),
        sa.Column('mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='SET NULL')))
    op.create_table('task_notification_receipts',
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('recipient', sa.String(254), primary_key=True),
        sa.Column('task_key', sa.String(64), nullable=False),
        sa.Column('queued_at', sa.DateTime(), nullable=False))
    op.create_table('outgoing_completion_notices',
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('completed_at', sa.DateTime(), nullable=False),
        sa.Column('processed_at', sa.DateTime()),
        sa.Column('mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='SET NULL')))
    op.create_index('ix_outgoing_completion_notices_processed_at', 'outgoing_completion_notices', ['processed_at'])


def downgrade():
    for table in ['outgoing_completion_notices', 'task_notification_receipts', 'notification_windows', 'notification_schedule']:
        op.drop_table(table)
