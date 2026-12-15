"""Scope incoming invoice numbers to suppliers and release rejected attempts."""
from alembic import op
import sqlalchemy as sa
from core.invoice_identity import IDENTITY_FIELDS, number_identity

revision = '0030_supplier_invoice_numbers'
down_revision = '0029_outgoing_dispatch'
branch_labels = depends_on = None


def upgrade():
    op.add_column('invoices', sa.Column('number_identity', sa.String(64), nullable=True))
    invoices = sa.table('invoices', sa.column('id', sa.Integer()),
                        sa.column('number_identity', sa.String(64)),
                        *(sa.column(key) for key in IDENTITY_FIELDS))
    connection = op.get_bind()
    rows = connection.execute(sa.select(invoices.c.id, *(invoices.c[key] for key in IDENTITY_FIELDS))).mappings()
    for row in rows:
        connection.execute(invoices.update().where(invoices.c.id == row['id']).values(
            number_identity=number_identity(**{key: row[key] for key in IDENTITY_FIELDS})))
    op.create_index('ix_invoices_number_identity', 'invoices', ['number_identity'], unique=True)
    op.drop_index('ix_invoices_invoice_number', table_name='invoices')
    op.create_index('ix_invoices_invoice_number', 'invoices', ['invoice_number'], unique=False)


def downgrade():
    # Refuse an unsafe downgrade before dropping any protection or data.
    connection = op.get_bind()
    duplicate = connection.execute(sa.text('SELECT invoice_number FROM invoices WHERE invoice_number IS NOT NULL '
        'GROUP BY invoice_number HAVING COUNT(*) > 1 LIMIT 1')).first()
    if duplicate:
        raise RuntimeError('Rückmigration nicht möglich: Rechnungsnummern werden bereits von mehreren Vorgängen verwendet.')
    op.drop_index('ix_invoices_invoice_number', table_name='invoices')
    op.create_index('ix_invoices_invoice_number', 'invoices', ['invoice_number'], unique=True)
    op.drop_index('ix_invoices_number_identity', table_name='invoices')
    op.drop_column('invoices', 'number_identity')
