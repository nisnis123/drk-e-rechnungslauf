"""Link customer corrections to their separate expense approval."""
import sqlalchemy as sa
from alembic import op

revision = '0039_customer_refunds'
down_revision = '0038_self_billing'
branch_labels = depends_on = None


def upgrade():
    with op.batch_alter_table('outgoing_credits') as table:
        table.add_column(sa.Column('kind', sa.String(12), nullable=False, server_default='partial'))
        table.add_column(sa.Column('refund_invoice_id', sa.Uuid(as_uuid=False), nullable=True))
        table.create_foreign_key('fk_credit_refund_invoice', 'invoices', ['refund_invoice_id'], ['id'], ondelete='SET NULL')
        table.create_unique_constraint('uq_credit_refund_invoice', ['refund_invoice_id'])


def downgrade():
    with op.batch_alter_table('outgoing_credits') as table:
        table.drop_constraint('uq_credit_refund_invoice', type_='unique')
        table.drop_constraint('fk_credit_refund_invoice', type_='foreignkey')
        table.drop_column('refund_invoice_id')
        table.drop_column('kind')
