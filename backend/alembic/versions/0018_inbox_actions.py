"""Durable mailbox moves and message disposition; existing mail is not moved."""
from alembic import op
import sqlalchemy as sa

revision = "0018_inbox_actions"
down_revision = "0017_group_org_units"
branch_labels = depends_on = None


def upgrade():
    op.add_column("inbox_messages", sa.Column("disposition_reason", sa.String(500), nullable=True))
    op.create_table("inbox_mailbox_actions",
        sa.Column("message_id", sa.String(36), sa.ForeignKey("inbox_messages.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("target", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_id", sa.String(36), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True))
    op.create_index("ix_inbox_mailbox_actions_state", "inbox_mailbox_actions", ["state"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM inbox_mailbox_actions")).scalar():
        raise RuntimeError("Postfachaktionen müssen vor einem Downgrade gesichert und geklärt werden.")
    op.drop_table("inbox_mailbox_actions")
    op.drop_column("inbox_messages", "disposition_reason")
