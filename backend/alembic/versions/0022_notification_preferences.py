"""Central internal-mail policies, personal preferences and durable digest events."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0022_notification_preferences'
down_revision = '0021_neutral_branding'
branch_labels = depends_on = None


def upgrade():
    op.add_column('notification_windows', sa.Column('content_key', sa.String(64)))
    op.create_table('notification_preferences',
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('intervals', sa.JSON().with_variant(JSONB(), 'postgresql'), nullable=False))
    op.create_table('notification_events',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('recipient', sa.String(254), nullable=False),
        sa.Column('kind', sa.String(24), nullable=False),
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='CASCADE')),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='CASCADE')),
        sa.Column('detail', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('processed_at', sa.DateTime()),
        sa.Column('mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='SET NULL')),
        sa.Column('source_mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='CASCADE')))
    op.create_index('ix_notification_events_processed_at', 'notification_events', ['processed_at'])


def downgrade():
    op.drop_column('notification_windows', 'content_key')
    op.drop_table('notification_events')
    op.drop_table('notification_preferences')
