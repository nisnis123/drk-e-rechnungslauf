"""Correlate delivery without copying message content into logs."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0041_mail_diagnostics"
down_revision = "0040_refunds_reduce_income"
branch_labels = depends_on = None


def upgrade():
    for table in ("notification_events", "mail_outbox"):
        op.add_column(table, sa.Column("request_id", sa.String(36)))
        op.create_index(f"ix_{table}_request_id", table, ["request_id"])
    op.create_table("mail_diagnostics",
        sa.Column("mail_id", sa.String(36), sa.ForeignKey("mail_outbox.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("entries", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))
    op.create_index("ix_mail_diagnostics_expires_at", "mail_diagnostics", ["expires_at"])


def downgrade():
    op.drop_table("mail_diagnostics")
    for table in ("notification_events", "mail_outbox"):
        op.drop_index(f"ix_{table}_request_id", table)
        op.drop_column(table, "request_id")
