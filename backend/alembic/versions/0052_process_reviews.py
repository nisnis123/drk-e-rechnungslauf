"""Preserve routing inputs and evidence for signed, conditional reviews."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = '0052_process_reviews'
down_revision = '0051_discount_payment_method'
branch_labels = depends_on = None


def upgrade():
    op.add_column('user_org_units', sa.Column('valid_from', sa.Date()))
    op.add_column('user_org_units', sa.Column('valid_until', sa.Date()))
    op.add_column('invoices', sa.Column('process_context', DocumentJSON))
    op.add_column('workflows', sa.Column('review_evidence', DocumentJSON))


def downgrade():
    raise RuntimeError('Prüfnachweise und signierte Verfahrensregeln müssen erhalten bleiben.')
