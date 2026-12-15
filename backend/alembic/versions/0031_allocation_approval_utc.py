"""Align allocation approval timestamps with the application's UTC contract."""
from alembic import op
import sqlalchemy as sa

revision = '0031_allocation_approval_utc'
down_revision = '0030_supplier_invoice_numbers'
branch_labels = depends_on = None


def upgrade():
    if op.get_bind().dialect.name == 'postgresql':
        for column in ('approved_at', 'lead_approved_at'):
            op.alter_column('invoice_budget_allocations', column,
                existing_type=sa.DateTime(timezone=True), type_=sa.DateTime(timezone=False),
                postgresql_using=f"{column} AT TIME ZONE 'UTC'")


def downgrade():
    if op.get_bind().dialect.name == 'postgresql':
        for column in ('approved_at', 'lead_approved_at'):
            op.alter_column('invoice_budget_allocations', column,
                existing_type=sa.DateTime(timezone=False), type_=sa.DateTime(timezone=True),
                postgresql_using=f"{column} AT TIME ZONE 'UTC'")
