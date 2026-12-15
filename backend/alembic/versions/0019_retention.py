"""Configurable retention with explicit holds; no deletion during migration."""
from alembic import op
import sqlalchemy as sa
from core.db_types import DocumentJSON

revision = "0019_retention"
down_revision = "0018_inbox_actions"
branch_labels = depends_on = None


def upgrade():
    configuration = op.create_table("retention_configuration",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("years", DocumentJSON, nullable=False),
        sa.Column("scan_kind", sa.Integer(), nullable=False),
        sa.Column("scan_after", sa.String(100)),
        sa.Column("next_run_at", sa.DateTime()),
        sa.Column("last_run_at", sa.DateTime()),
        sa.Column("last_error", sa.String(80)))
    op.bulk_insert(configuration, [{"id": 1, "revision": 1, "enabled": False,
        "years": {"invoices": 8, "ledger": 10, "correspondence": 6}, "scan_kind": 0}])
    op.create_table("retention_holds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("target_id", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("released_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("released_at", sa.DateTime()),
        sa.Column("release_reason", sa.String(500)))
    op.create_index("ix_retention_holds_released_at", "retention_holds", ["released_at"])
    op.create_table("retention_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("policy_revision", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("examined", sa.Integer(), nullable=False),
        sa.Column("deleted", sa.Integer(), nullable=False),
        sa.Column("blocked", sa.Integer(), nullable=False),
        sa.Column("objects", DocumentJSON, nullable=False))
    op.add_column("budgets", sa.Column("retention_purged_at", sa.DateTime()))
    op.create_table("deleted_mailbox_messages",
        sa.Column("source_key", sa.String(64), primary_key=True),
        sa.Column("remote_key", sa.String(64), primary_key=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=False))
    if op.get_bind().dialect.name == "postgresql":
        # UPDATE remains forbidden. DELETE is restricted to the exact archived
        # budget authorized by the retention transaction (SET LOCAL).
        op.execute("""CREATE OR REPLACE FUNCTION reject_budget_booking_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'DELETE'
                   AND current_setting('app.retention_budget', true) = OLD.budget_id::text
                   AND EXISTS (SELECT 1 FROM budgets WHERE id = OLD.budget_id
                               AND is_archived AND retention_purged_at IS NOT NULL) THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'Budgetbuchungen sind unveränderlich; bitte stornieren.';
            END; $$""")


def downgrade():
    raise RuntimeError("Löschprotokolle und Sperren erhalten; Wiederherstellung nur aus geprüftem Backup.")
