"""Internal position allocations and independently recorded budget approvals."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = '0028_invoice_budget_distribution'
down_revision = '0027_notification_digests'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('budget_distribution', DocumentJSON, nullable=True))
    op.create_table('invoice_budget_allocations',
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('approved_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT')),
        sa.Column('approved_at', sa.DateTime(timezone=True)),
        sa.Column('lead_approved_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT')),
        sa.Column('lead_approved_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint('amount > 0', name='ck_invoice_allocation_positive'),
        sa.CheckConstraint('(approved_by IS NULL) = (approved_at IS NULL)', name='ck_invoice_allocation_approval'),
        sa.CheckConstraint('(lead_approved_by IS NULL) = (lead_approved_at IS NULL)', name='ck_invoice_allocation_lead'))
    op.create_index('ix_invoice_budget_allocations_budget_id', 'invoice_budget_allocations', ['budget_id'])


def downgrade():
    op.drop_table('invoice_budget_allocations')
    op.drop_column('invoices', 'budget_distribution')
