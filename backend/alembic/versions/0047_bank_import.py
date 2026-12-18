"""Prevent duplicate bank movements across files and cashiers."""
import sqlalchemy as sa
from alembic import op
from core.db_types import DocumentJSON, UTCDateTime

revision = '0047_bank_import'
down_revision = '0046_waiver_request'
branch_labels = depends_on = None


def upgrade():
    op.create_table('imported_movements',
        sa.Column('source', sa.String(64), primary_key=True),
        sa.Column('bank_key', sa.String(64), unique=True),
        sa.Column('scope', sa.String(64), nullable=False, index=True),
        sa.Column('signature', sa.String(64), nullable=False),
        sa.Column('decision', sa.String(64), nullable=False),
        sa.Column('actor_id', sa.Integer, sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('targets', DocumentJSON, nullable=False),
        sa.Column('created_at', UTCDateTime, nullable=False))


def downgrade():
    raise RuntimeError('Der Schutz vor doppelten Bankbuchungen muss erhalten bleiben.')
