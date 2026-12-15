"""Optional budget monitoring and individual traffic-light stages."""
from alembic import op
import sqlalchemy as sa

revision = '0035_budget_stage_switches'
down_revision = '0034_budget_monitoring'
branch_labels = depends_on = None


def upgrade():
    for name in ('enabled', 'yellow_enabled', 'orange_enabled', 'red_enabled'):
        op.add_column('budget_monitoring_policy', sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    raise RuntimeError('Budgetregeln und ihre Historie dürfen nicht entfernt werden.')
