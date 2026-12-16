"""Indexed incoming comparisons including pre-existing originals."""
import sqlalchemy as sa
from alembic import op
from core.db_types import DocumentJSON
from core.invoice_identity import digest, match_number

revision = '0045_invoice_duplicates'
down_revision = '0044_inbox_references'
branch_labels = depends_on = None


def upgrade():
    keys = ('match_number', 'match_file', 'match_xml')
    for key in keys:
        op.add_column('invoices', sa.Column(key, sa.String(64)))
    op.add_column('invoices', sa.Column('duplicate_review', DocumentJSON))
    db = op.get_bind()
    # Keyset pagination, bounded even when all originals reach the upload limit.
    table = sa.table('invoices', sa.column('id', sa.Uuid(as_uuid=False)), sa.column('invoice_number'),
                     sa.column('is_outgoing'), sa.column('file_blob'), sa.column('xml_blob'),
                     *(sa.column(key) for key in keys))
    query = sa.select(table.c.id, table.c.invoice_number, table.c.file_blob, table.c.xml_blob).where(
        table.c.is_outgoing.is_(False)).order_by(table.c.id).limit(4)
    last = None
    while rows := db.execute(query.where(table.c.id > last) if last else query).all():
        for row in rows:
            db.execute(table.update().where(table.c.id == row.id).values(
                match_number=match_number(row.invoice_number), match_file=digest(row.file_blob),
                match_xml=digest(row.xml_blob)))
        last = rows[-1].id
    for key in keys:
        op.create_index('ix_invoices_' + key, 'invoices', [key])
    op.add_column('inbox_documents', sa.Column('match_number', sa.String(64)))
    docs = sa.table('inbox_documents', sa.column('id'), sa.column('extracted', DocumentJSON), sa.column('match_number'))
    query = sa.select(docs.c.id, docs.c.extracted).order_by(docs.c.id).limit(50)
    last = None
    while rows := db.execute(query.where(docs.c.id > last) if last else query).all():
        for row in rows:
            number = match_number(((row.extracted or {}).get('metadata') or {}).get('rechnungsnummer'))
            if number:
                db.execute(docs.update().where(docs.c.id == row.id).values(match_number=number))
        last = rows[-1].id
    op.create_index('ix_inbox_documents_match_number', 'inbox_documents', ['match_number'])
    op.create_index('ix_invoices_invoice_date', 'invoices', ['invoice_date'])


def downgrade():
    raise RuntimeError('Dokumentierte Dublettenprüfungen müssen erhalten bleiben.')
