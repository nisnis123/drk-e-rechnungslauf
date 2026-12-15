"""Keep alternative originals and supporting attachments in one invoice case."""
from alembic import op
import sqlalchemy as sa

revision = '0023_inbox_bundles'
down_revision = '0022_notification_preferences'
branch_labels = depends_on = None


def upgrade():
    # Message-local link, deliberately no self-FK: retention deletes whole messages.
    # Existing documents are reconciled on their next explicit intake review.
    op.add_column('inbox_documents', sa.Column('related_to', sa.String(36), nullable=True))
    op.create_index('ix_inbox_documents_related_to', 'inbox_documents', ['related_to'])


def downgrade():
    op.drop_index('ix_inbox_documents_related_to', table_name='inbox_documents')
    op.drop_column('inbox_documents', 'related_to')
