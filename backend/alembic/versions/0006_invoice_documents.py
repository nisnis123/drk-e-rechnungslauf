"""Preserve canonical outgoing data and validation evidence with original files."""

from alembic import op
import sqlalchemy as sa

revision = "0006_invoice_documents"
down_revision = "0005_mailbox"
branch_labels = None
depends_on = None


def upgrade():
    for column in [
        sa.Column("document_data", sa.JSON(), nullable=True),
        sa.Column("document_format", sa.String(16), nullable=True),
        sa.Column("validation_report", sa.JSON(), nullable=True),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("file_media_type", sa.String(100), nullable=True),
        sa.Column("xml_name", sa.String(255), nullable=True),
    ]:
        op.add_column("invoices", column)


def downgrade():
    raise RuntimeError(
        "Ein Downgrade würde gespeicherte Rechnungsdaten und Prüfberichte verlieren. Sicherung gezielt wiederherstellen."
    )
