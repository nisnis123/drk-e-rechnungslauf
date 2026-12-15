"""Release expense funds previously reserved by customer refund workflows."""
from alembic import op
import sqlalchemy as sa

revision = '0040_refunds_reduce_income'
down_revision = '0039_customer_refunds'
branch_labels = depends_on = None


def upgrade():
    db = op.get_bind()
    entries = sa.table('budget_entries', sa.column('invoice_id'), sa.column('budget_id'),
        sa.column('incoming_delta', sa.Numeric(18, 2)), sa.column('outgoing_delta'),
        sa.column('reason'), sa.column('created_at'))
    budgets = sa.table('budgets', sa.column('id'), sa.column('remaining_amount'), sa.column('retention_purged_at'))
    credits = sa.table('outgoing_credits', sa.column('refund_invoice_id'))
    reserved = sa.func.sum(entries.c.incoming_delta)
    mistaken_reservations = db.execute(sa.select(entries.c.invoice_id, entries.c.budget_id, reserved.label('amount'))
        .join(credits, credits.c.refund_invoice_id == entries.c.invoice_id)
        .join(budgets, budgets.c.id == entries.c.budget_id)
        .where(budgets.c.retention_purged_at.is_(None))
        .group_by(entries.c.invoice_id, entries.c.budget_id).having(reserved > 0)
        .order_by(entries.c.budget_id, entries.c.invoice_id)).all()
    for row in mistaken_reservations:
        db.execute(budgets.update().where(budgets.c.id == row.budget_id)
            .values(remaining_amount=budgets.c.remaining_amount + row.amount))
        db.execute(entries.insert().values(budget_id=row.budget_id, invoice_id=row.invoice_id,
            incoming_delta=-row.amount, outgoing_delta=0, reason='invoice.customer_refund_release',
            created_at=sa.func.now()))


def downgrade():
    # Keep the compensating entries and the corrected balances.
    pass
