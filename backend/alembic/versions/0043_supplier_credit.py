"""Incoming supplier credits and their payment-based budget allocations."""
from alembic import op
import sqlalchemy as sa

revision = '0043_supplier_credit'
down_revision = '0042_budget_year'
branch_labels = depends_on = None


def upgrade():
    for field in ('is_supplier_credit', 'expense_reduction'):
        op.add_column('invoices', sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_check_constraint('ck_supplier_credit', 'invoices',
        "NOT is_supplier_credit OR (is_outgoing IS FALSE AND NOT is_self_billed AND payment_method = 'transfer' AND amount > 0)")
    op.create_check_constraint('ck_credit_reduction', 'invoices', 'NOT expense_reduction OR is_supplier_credit')
    op.create_table('supplier_credit_shares',
        sa.Column('settlement_id', sa.Uuid(), sa.ForeignKey('invoice_settlements.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('source_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_supplier_share_positive'))
    op.create_index('ix_supplier_credit_shares_budget_id', 'supplier_credit_shares', ['budget_id'])


def downgrade():
    raise RuntimeError('Gebuchte Lieferantengutschriften dürfen nicht verloren gehen.')
