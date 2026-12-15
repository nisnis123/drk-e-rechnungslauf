"""Retain the notification kinds contained in each recipient's mail."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = '0027_notification_digests'
down_revision = '0026_incoming_cancellation'
branch_labels = depends_on = None


def upgrade():
    op.add_column('mail_outbox', sa.Column('notification_kinds', DocumentJSON))


def downgrade():
    op.drop_column('mail_outbox', 'notification_kinds')
