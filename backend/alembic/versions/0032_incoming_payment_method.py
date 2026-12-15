"""Record incoming direct debit and the confirmation of an external block."""
from alembic import op
import sqlalchemy as sa

revision = '0032_incoming_payment_method'
down_revision = '0031_allocation_approval_utc'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('payment_method', sa.String(16), nullable=False, server_default='transfer'))
    op.add_column('invoices', sa.Column('direct_debit_blocked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column('invoices', 'direct_debit_blocked_at')
    op.drop_column('invoices', 'payment_method')
