"""Link compensating entries to individual payments and track follow-up tasks."""
import sqlalchemy as sa
from alembic import op
from core.db_types import DocumentJSON

revision = '0050_payment_returns'
down_revision = '0049_donation_budget'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('return_review', DocumentJSON))
    op.add_column('invoice_settlements', sa.Column('reverses_id', sa.Uuid()))
    op.add_column('invoice_settlements', sa.Column('return_details', DocumentJSON))
    op.create_unique_constraint('uq_settlement_return', 'invoice_settlements', ['reverses_id'])
    op.create_foreign_key('fk_settlement_return', 'invoice_settlements', 'invoice_settlements',
                          ['reverses_id'], ['id'], ondelete='SET NULL')


def downgrade():
    raise RuntimeError('Zahlungsrückgaben und Zahlungsnachweise müssen erhalten bleiben.')
