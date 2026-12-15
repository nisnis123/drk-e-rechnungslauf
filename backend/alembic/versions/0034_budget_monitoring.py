"""Budget traffic lights, configurable limits and independent board evidence."""
from alembic import op
import sqlalchemy as sa
from core.db_types import UTCDateTime

revision = '0034_budget_monitoring'
down_revision = '0033_top_level_approval'
branch_labels = depends_on = None


def upgrade():
    op.add_column('budgets', sa.Column('monitoring_enabled', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column('budgets', sa.Column('monitoring_reason', sa.Text(), nullable=True))
    op.add_column('budgets', sa.Column('monitoring_reference', sa.String(250), nullable=True))
    op.add_column('budgets', sa.Column('monitoring_state', sa.String(16), nullable=True))
    op.add_column('budgets', sa.Column('monitoring_generation', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('invoices', sa.Column('budget_control_revision', sa.Integer(), nullable=False, server_default='1'))
    op.create_table('budget_monitoring_policy',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('yellow', sa.Numeric(12, 2), nullable=False, server_default='80'),
        sa.Column('orange', sa.Numeric(12, 2), nullable=False, server_default='100'),
        sa.Column('red', sa.Numeric(12, 2), nullable=False, server_default='110'),
        sa.Column('zero_limit', sa.Numeric(18, 2), nullable=False, server_default='100'))
    op.execute(sa.text('INSERT INTO budget_monitoring_policy (id) VALUES (1)'))
    op.create_table('budget_limit_approvals',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='CASCADE'), nullable=False),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('board_unit_id', sa.Integer(), sa.ForeignKey('organizational_units.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('content_revision', sa.Integer(), nullable=False),
        sa.Column('policy_revision', sa.Integer(), nullable=False),
        sa.Column('generation', sa.Integer(), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('actor_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('created_at', UTCDateTime(), nullable=False))
    op.create_index('ix_budget_limit_approvals_invoice_id', 'budget_limit_approvals', ['invoice_id'])
    op.create_index('ix_budget_limit_approvals_budget_id', 'budget_limit_approvals', ['budget_id'])


def downgrade():
    raise RuntimeError('Budgetfreigaben und Regelhistorie dürfen nicht gelöscht werden.')
