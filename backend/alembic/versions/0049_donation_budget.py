"""One donation budget for the association, independent of general rollover."""
from alembic import op
import sqlalchemy as sa

revision = '0049_donation_budget'
down_revision = '0048_bank_review'
branch_labels = depends_on = None


def upgrade():
    op.add_column('budget_year_policy', sa.Column('donation_budget_id', sa.Integer()))
    op.create_foreign_key('fk_year_donation_budget', 'budget_year_policy', 'budgets',
                          ['donation_budget_id'], ['id'], ondelete='RESTRICT')


def downgrade():
    op.drop_constraint('fk_year_donation_budget', 'budget_year_policy', type_='foreignkey')
    op.drop_column('budget_year_policy', 'donation_budget_id')
