"""Auditable invoice numbering, recipient book and invoice templates."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON, UTCDateTime
import hashlib
import json

revision = "0009_outgoing_workspace"
down_revision = "0008_signed_processes"
branch_labels = None
depends_on = None


def upgrade():
    sequence = op.create_table("outgoing_number_sequence",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("next_value", sa.Integer(), nullable=False))
    op.bulk_insert(sequence, [{"id": 1, "next_value": 1}])
    op.create_table("outgoing_numbers",
        sa.Column("key", sa.String(36), primary_key=True),
        sa.Column("number", sa.String(100), nullable=False, unique=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True, unique=True),
        sa.Column("created_at", UTCDateTime(), nullable=False))
    recipients = op.create_table("outgoing_recipients",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("data", DocumentJSON, nullable=False),
        sa.UniqueConstraint("budget_id", "fingerprint", name="uq_recipient_budget_snapshot"))
    # Existing canonical outgoing documents already hold recipient snapshots.
    # Do not infer missing postal data from legacy free-text invoice fields.
    invoices = sa.table("invoices", sa.column("is_outgoing", sa.Boolean),
        sa.column("budget_id", sa.Integer), sa.column("document_data", DocumentJSON))
    connection = op.get_bind()
    keys = ("kunde_name", "kunde_adresse", "kunde_plz", "kunde_ort", "kunde_land", "kunde_email",
            "kunde_ust_idnr", "kunde_endpoint", "kunde_endpoint_scheme", "kundennummer")
    seen = set()
    for row in connection.execute(sa.select(invoices).where(invoices.c.is_outgoing.is_(True))):
        source = row.document_data or {}
        if not row.budget_id or not isinstance(source, dict) or not all(source.get(k) for k in keys[:6]):
            continue
        data = {k: source.get(k) for k in keys}
        digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if (row.budget_id, digest) in seen:
            continue
        seen.add((row.budget_id, digest))
        connection.execute(recipients.insert().values(budget_id=row.budget_id, fingerprint=digest, name=data["kunde_name"], data=data))
    op.create_table("invoice_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("data", DocumentJSON, nullable=False),
        sa.Column("editor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False))


def downgrade():
    raise RuntimeError("Vergebene Rechnungsnummern erhalten; geprüfte Sicherung wiederherstellen.")
