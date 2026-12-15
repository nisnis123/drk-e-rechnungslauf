"""Mailbox configuration, import cursors and incoming document work queue."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import LONGBLOB

revision = "0005_mailbox"
down_revision = "0004_provisioning"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("mailbox_configuration",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("active", sa.JSON(), nullable=True),
        sa.Column("candidate", sa.JSON(), nullable=True),
        sa.Column("tested_revision", sa.String(36), nullable=True),
        sa.Column("tested_at", sa.DateTime(), nullable=True))
    op.execute("INSERT INTO mailbox_configuration (id, revision) VALUES (1, 1)")
    op.create_table("mailbox_cursors",
        sa.Column("source_key", sa.String(64), primary_key=True),
        sa.Column("cursor_encrypted", sa.Text(), nullable=True),
        sa.Column("lease_id", sa.String(36), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.Column("next_poll_at", sa.DateTime(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(), nullable=True),
        sa.Column("last_error_code", sa.String(80), nullable=True))
    op.create_table("inbox_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_key", sa.String(64), nullable=False),
        sa.Column("remote_key", sa.String(64), nullable=False),
        sa.Column("remote_id", sa.Text(), nullable=False),
        sa.Column("message_id", sa.String(998), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("sender", sa.String(254), nullable=True),
        sa.Column("preview_text", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=True),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.Column("raw_sha256", sa.String(64), nullable=True),
        sa.Column("raw_message", sa.LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("source_key", "remote_key", name="uq_inbox_remote_message"))
    op.create_index("ix_inbox_messages_raw_sha256", "inbox_messages", ["raw_sha256"])
    op.create_index("ix_inbox_messages_status", "inbox_messages", ["status"])
    op.create_table("inbox_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("message_id", sa.String(36), sa.ForeignKey("inbox_messages.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("extracted", sa.JSON(), nullable=True),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("assignment_rule_id", sa.String(36), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified_at", sa.DateTime(), nullable=False))
    for field in ("message_id", "sha256", "status", "invoice_id"):
        op.create_index("ix_inbox_documents_" + field, "inbox_documents", [field])
    op.create_table("inbox_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("sender", sa.String(254), nullable=False),
        sa.Column("buyer_reference", sa.String(100), nullable=False),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False))
    op.add_column("mail_outbox", sa.Column("transport_key", sa.String(64), nullable=True))
    op.add_column("mail_outbox", sa.Column("attempt_id", sa.String(36), nullable=True))
    op.add_column("mail_outbox", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("mail_outbox", "attempt_count", existing_type=sa.Integer(), server_default=None)
    op.add_column("mail_outbox", sa.Column("provider_reference", sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError("Postfachnachweise erhalten; geprüftes Backup wiederherstellen.")
