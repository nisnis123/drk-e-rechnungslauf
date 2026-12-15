"""Snapshot the absence of an authority above the elected budget unit."""
from alembic import op
import sqlalchemy as sa

revision = '0033_top_level_approval'
down_revision = '0032_incoming_payment_method'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('top_level_approval', sa.Boolean(), nullable=False, server_default=sa.false()))
    # 0032 used timestamptz, while the persisted UTC contract is offset-free.
    # Keep the represented instant when bringing PostgreSQL into alignment.
    if op.get_bind().dialect.name == 'postgresql':
        op.alter_column('invoices', 'direct_debit_blocked_at',
            existing_type=sa.DateTime(timezone=True), type_=sa.DateTime(timezone=False),
            postgresql_using="direct_debit_blocked_at AT TIME ZONE 'UTC'")


def downgrade():
    raise RuntimeError('Gespeicherte Freigaberegeln dürfen nicht durch ein Schema-Downgrade verloren gehen.')
