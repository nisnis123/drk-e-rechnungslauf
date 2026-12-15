"""Identify separately issued self-billed invoices."""
import sqlalchemy as sa
from alembic import op

revision = '0038_self_billing'
down_revision = '0037_invoice_corrections'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('is_self_billed', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('invoices', 'is_self_billed')
