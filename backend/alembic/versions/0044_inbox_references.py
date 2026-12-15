"""Use BT-10 and BT-13 independently and retain issued buyer references."""
from alembic import op
import sqlalchemy as sa

revision = '0044_inbox_references'
down_revision = '0043_supplier_credit'
branch_labels = depends_on = None


def upgrade():
    # Existing rows keep both of their original conditions, including BT-10.
    op.alter_column('inbox_rules', 'sender', existing_type=sa.String(254), nullable=True)
    op.alter_column('inbox_rules', 'buyer_reference', existing_type=sa.String(100), nullable=True)
    op.add_column('inbox_rules', sa.Column('order_reference', sa.String(100)))
    op.add_column('inbox_rules', sa.Column('seller_id', sa.String(100)))
    op.create_check_constraint('ck_inbox_rule_reference', 'inbox_rules',
        "coalesce(trim(buyer_reference), '') <> '' OR coalesce(trim(order_reference), '') <> ''")
    op.create_table('inbox_buyer_references',
        sa.Column('request_id', sa.String(36), primary_key=True),
        sa.Column('serial', sa.Integer(), unique=True, nullable=False),
        sa.Column('reference', sa.String(100), unique=True, nullable=False),
        sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('rule_id', sa.String(36), sa.ForeignKey('inbox_rules.id', ondelete='RESTRICT'), unique=True),
        sa.Column('created_at', sa.DateTime(), nullable=False))


def downgrade():
    raise RuntimeError('Vergebene Käuferreferenzen und Zuordnungsregeln müssen erhalten bleiben.')
