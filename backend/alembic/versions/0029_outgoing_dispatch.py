"""Server-owned payment periods, finalization and delivery evidence."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = '0029_outgoing_dispatch'
down_revision = '0028_invoice_budget_distribution'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('dispatch_data', DocumentJSON, nullable=True))


def downgrade():
    op.drop_column('invoices', 'dispatch_data')
