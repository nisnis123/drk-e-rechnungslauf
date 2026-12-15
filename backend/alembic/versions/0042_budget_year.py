"""Budget planning, calendar rollover and payment dates, independent of signed workflows."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = '0042_budget_year'
down_revision = '0041_mail_diagnostics'
branch_labels = depends_on = None


def upgrade():
    op.add_column('budgets', sa.Column('plan_status', sa.String(16), nullable=False, server_default='released'))
    op.add_column('budgets', sa.Column('previous_budget_id', sa.Integer()))
    op.add_column('budgets', sa.Column('target_year', sa.Integer()))
    op.create_foreign_key('fk_budget_predecessor', 'budgets', 'budgets', ['previous_budget_id'], ['id'], ondelete='RESTRICT')
    op.create_unique_constraint('uq_budget_predecessor_year', 'budgets', ['previous_budget_id', 'target_year'])
    op.create_check_constraint('ck_budget_plan_status', 'budgets', "plan_status IN ('released','carried','provisional')")
    op.add_column('invoices', sa.Column('provisional_budget_ids', DocumentJSON))
    op.add_column('invoices', sa.Column('payment_date', sa.Date()))
    op.create_table('invoice_year_shares',
        sa.Column('invoice_id', sa.Uuid(), sa.ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('target_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('booking_date', sa.Date(), nullable=False))
    op.create_index('ix_invoice_year_shares_budget_id', 'invoice_year_shares', ['budget_id'])
    op.create_table('budget_year_policy',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('last_year', sa.Integer()))
    op.execute('INSERT INTO budget_year_policy (id) VALUES (1)')
    op.create_table('budget_plans',
        sa.Column('year', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('draft', DocumentJSON),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('updated_at', sa.DateTime()))


def downgrade():
    raise RuntimeError('Zahlungsdaten und Jahreszuordnungen dürfen nicht verloren gehen.')
