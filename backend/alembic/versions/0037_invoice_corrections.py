"""Track credit notes and their financial settlement without rewriting originals."""
from alembic import op
import sqlalchemy as sa

from core.db_types import DocumentBytes, DocumentJSON, UTCDateTime

revision = '0037_invoice_corrections'
down_revision = '0036_invoice_uuids'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('cash_paid_amount', sa.Numeric(18, 2)))
    op.add_column('outgoing_cancellations', sa.Column('delivered_at', UTCDateTime()))
    op.execute('''UPDATE outgoing_cancellations AS c SET delivered_at = COALESCE(m.sent_at, c.completed_at)
                  FROM mail_outbox AS m WHERE c.mail_id = m.id AND m.state = 'sent' ''')
    op.add_column('incoming_cancellations', sa.Column('kind', sa.String(16), nullable=False, server_default='storno'))
    op.add_column('incoming_cancellations', sa.Column('budget_credit', DocumentJSON))
    op.add_column('incoming_cancellations', sa.Column('budget_released', DocumentJSON))
    op.drop_constraint('incoming_cancellations_original_invoice_id_key', 'incoming_cancellations', type_='unique')
    op.create_index('uq_incoming_full_cancellation', 'incoming_cancellations', ['original_invoice_id'],
                    unique=True, postgresql_where=sa.text("kind = 'storno'"))
    op.create_index('ix_incoming_cancellations_original_invoice_id', 'incoming_cancellations', ['original_invoice_id'])

    op.create_table('outgoing_credits',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('invoice_id', sa.Uuid(), sa.ForeignKey('invoices.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('original_version', sa.Integer(), nullable=False),
        sa.Column('number_key', sa.String(36), sa.ForeignKey('outgoing_numbers.key', ondelete='RESTRICT'), nullable=False, unique=True),
        sa.Column('invoice_number', sa.String(100), nullable=False, unique=True),
        sa.Column('state', sa.String(12), nullable=False),
        sa.Column('inputs', DocumentJSON, nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('document_format', sa.String(16), nullable=False),
        sa.Column('document_data', DocumentJSON, nullable=False),
        sa.Column('validation_report', DocumentJSON, nullable=False),
        sa.Column('file_blob', DocumentBytes, nullable=False),
        sa.Column('xml_blob', DocumentBytes, nullable=False),
        sa.Column('file_name', sa.String(255), nullable=False),
        sa.Column('xml_name', sa.String(255), nullable=False),
        sa.Column('created_at', UTCDateTime(), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('issued_at', UTCDateTime()),
        sa.Column('mail_id', sa.String(36), sa.ForeignKey('mail_outbox.id', ondelete='SET NULL'), unique=True))
    op.create_index('ix_outgoing_credits_invoice_id', 'outgoing_credits', ['invoice_id'])
    op.create_table('invoice_settlements',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('invoice_id', sa.Uuid(), sa.ForeignKey('invoices.id', ondelete='SET NULL')),
        sa.Column('invoice_number', sa.String(100), nullable=False),
        sa.Column('offset_invoice_id', sa.Uuid(), sa.ForeignKey('invoices.id', ondelete='SET NULL')),
        sa.Column('offset_number', sa.String(100)),
        sa.Column('kind', sa.String(12), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('booking_date', sa.Date(), nullable=False),
        sa.Column('evidence', sa.Text(), nullable=False),
        sa.Column('created_at', UTCDateTime(), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_invoice_settlement_positive'),
        sa.CheckConstraint("(kind = 'offset') = (offset_number IS NOT NULL)", name='ck_invoice_settlement_offset'),
        sa.CheckConstraint('invoice_id <> offset_invoice_id', name='ck_invoice_settlement_distinct'))
    op.create_index('ix_invoice_settlements_invoice_id', 'invoice_settlements', ['invoice_id'])
    op.create_index('ix_invoice_settlements_offset_invoice_id', 'invoice_settlements', ['offset_invoice_id'])


def downgrade():
    raise RuntimeError('Korrekturbelege und Ausgleichsbuchungen müssen erhalten bleiben.')
