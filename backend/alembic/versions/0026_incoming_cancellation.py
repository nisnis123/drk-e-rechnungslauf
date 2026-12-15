"""Preserved supplier cancellations and treasury refund cases."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime

revision = '0026_incoming_cancellation'
down_revision = '0025_outgoing_cancellation'
branch_labels = depends_on = None


def upgrade():
    op.create_table('incoming_cancellations',
        sa.Column('id',sa.Integer(),primary_key=True), sa.Column('version',sa.Integer(),nullable=False),
        sa.Column('fingerprint',sa.String(64),nullable=False,unique=True),
        sa.Column('identity_key',sa.String(64),nullable=False), sa.Column('semantic_hash',sa.String(64),nullable=False),
        sa.Column('reference_number',sa.String(100)),
        sa.Column('source_document_id',sa.String(36),sa.ForeignKey('inbox_documents.id',ondelete='SET NULL'),unique=True),
        sa.Column('duplicate_of_id',sa.Integer(),sa.ForeignKey('incoming_cancellations.id',ondelete='RESTRICT')),
        sa.Column('original_invoice_id',sa.Integer(),sa.ForeignKey('invoices.id',ondelete='RESTRICT'),unique=True),
        sa.Column('budget_id',sa.Integer(),sa.ForeignKey('budgets.id',ondelete='RESTRICT')),
        sa.Column('state',sa.String(20),nullable=False), sa.Column('invoice_number',sa.String(100)),
        sa.Column('amount',sa.Numeric(18,2)),sa.Column('currency',sa.String(3)),sa.Column('reason',sa.Text(),nullable=False),
        sa.Column('document_data',DocumentJSON,nullable=False),sa.Column('validation_report',DocumentJSON,nullable=False),
        sa.Column('file_blob',DocumentBytes),sa.Column('xml_blob',DocumentBytes),
        sa.Column('file_name',sa.String(255)),sa.Column('xml_name',sa.String(255)),
        sa.Column('created_at',UTCDateTime(),nullable=False),sa.Column('created_by',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT')),
        sa.Column('applied_at',UTCDateTime()),sa.Column('confirmed_at',UTCDateTime()),
        sa.Column('confirmed_by',sa.Integer(),sa.ForeignKey('users.id',ondelete='RESTRICT')),
        sa.Column('booking_date',sa.Date()),
        sa.Column('journal_entry_id',sa.Integer(),sa.ForeignKey('budget_entries.id',ondelete='SET NULL'),unique=True),
        sa.Column('notified_version',sa.Integer(),nullable=False))
    op.create_index('ix_incoming_cancellations_identity_key','incoming_cancellations',['identity_key'])
    op.create_index('ix_incoming_cancellations_reference_number','incoming_cancellations',['reference_number'])


def downgrade():
    raise RuntimeError('Stornobelege und bestätigte Rückzahlungen dürfen nicht durch ein Schema-Downgrade entfernt werden.')
