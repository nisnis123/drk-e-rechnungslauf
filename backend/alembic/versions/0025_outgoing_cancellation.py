"""Separate cancellation artifacts; preserve original invoices and payments."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime

revision = '0025_outgoing_cancellation'
down_revision = '0024_review_and_audit'
branch_labels = depends_on = None


def upgrade():
    op.create_table('outgoing_cancellations',
        sa.Column('invoice_id', sa.Integer(), sa.ForeignKey('invoices.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('original_version', sa.Integer(), nullable=False),
        sa.Column('number_key', sa.String(36), sa.ForeignKey('outgoing_numbers.key', ondelete='RESTRICT'), unique=True),
        sa.Column('invoice_number', sa.String(100), unique=True),
        sa.Column('created_at', UTCDateTime(), nullable=False),
        sa.Column('completed_at', UTCDateTime()),
        sa.Column('completed_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT')),
        sa.Column('mode', sa.String(16)), sa.Column('document_format', sa.String(16)),
        sa.Column('document_data', DocumentJSON), sa.Column('validation_report', DocumentJSON),
        sa.Column('file_blob', DocumentBytes), sa.Column('xml_blob', DocumentBytes),
        sa.Column('file_name', sa.String(255)), sa.Column('xml_name', sa.String(255)),
        sa.Column('mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='SET NULL')))


def downgrade():
    raise RuntimeError('Ausgestellte Stornobelege dürfen nicht durch ein Schema-Downgrade entfernt werden.')
