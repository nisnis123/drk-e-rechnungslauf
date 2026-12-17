"""Pending decisions on the remaining balance of an outgoing invoice."""
import sqlalchemy as sa
from alembic import op
from core.db_types import DocumentJSON

revision = '0046_waiver_request'
down_revision = '0045_invoice_duplicates'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('waiver_request', DocumentJSON))


def downgrade():
    raise RuntimeError('Dokumentierte Verzichtsanträge müssen erhalten bleiben.')
