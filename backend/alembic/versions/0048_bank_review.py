"""Observed cash while the approval process is still open."""
import sqlalchemy as sa
from alembic import op
from core.db_types import DocumentJSON

revision = '0048_bank_review'
down_revision = '0047_bank_import'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('bank_review', DocumentJSON))


def downgrade():
    raise RuntimeError('Offene Nachprüfungen dürfen nicht verloren gehen.')
