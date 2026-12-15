"""Append-only manual budget transactions and linked reversals."""
from alembic import op
import sqlalchemy as sa

revision = "0015_budget_bookings"
down_revision = "0014_invoice_letterhead"
branch_labels = depends_on = None


def upgrade():
    op.create_table("budget_bookings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("budget_id", sa.Integer(), sa.ForeignKey("budgets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("budget_entries.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("reversal_of_id", sa.Integer(), sa.ForeignKey("budget_bookings.id", ondelete="RESTRICT"), unique=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_name", sa.String(255), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("booking_date", sa.Date(), nullable=False),
        sa.Column("payment_method", sa.String(20), nullable=False),
        sa.Column("description", sa.String(2000), nullable=False),
        sa.Column("counterparty", sa.String(200), nullable=False),
        sa.Column("reference", sa.String(200), nullable=False),
        sa.Column("authorization_reference", sa.String(1000), nullable=False),
        sa.Column("reversal_reason", sa.String(1000)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("actor_id", "request_id", name="uq_budget_booking_request"),
        sa.CheckConstraint("amount > 0", name="ck_budget_booking_amount"),
        sa.CheckConstraint("kind IN ('expense', 'income')", name="ck_budget_booking_kind"))
    op.create_index("ix_budget_bookings_budget_id", "budget_bookings", ["budget_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION reject_budget_booking_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Budgetbuchungen sind unveränderlich; bitte stornieren.'; END; $$""")
        op.execute("""CREATE TRIGGER budget_bookings_immutable BEFORE UPDATE OR DELETE ON budget_bookings
            FOR EACH ROW EXECUTE FUNCTION reject_budget_booking_mutation()""")


def downgrade():
    op.drop_table("budget_bookings")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION reject_budget_booking_mutation()")
