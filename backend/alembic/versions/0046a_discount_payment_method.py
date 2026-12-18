"""Restore the payment task for open discounted incoming direct debits."""
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from alembic import op
import sqlalchemy as sa

from core.payment_detection import has_discount

revision = '0046a_discount_payment_method'
down_revision = '0046_waiver_request'
branch_labels = depends_on = None


def _snapshot(row):
    # Match the invoice change history without depending on future ORM columns
    # or running the application mail/budget hooks inside a schema migration.
    result = {}
    for key, value in row.items():
        if key in {'match_file', 'match_xml', 'match_number', 'duplicate_review'}:
            continue
        if key in {'file_blob', 'xml_blob'}:
            result[key + '_sha256'] = sha256(value).hexdigest() if value else None
        elif isinstance(value, date):
            result[key] = value.isoformat()
        elif isinstance(value, (Decimal, UUID)):
            result[key] = str(value)
        else:
            result[key] = value
    return result


def repair(bind):
    schema = sa.MetaData()

    def table(name):
        return sa.Table(name, schema, autoload_with=bind, resolve_fks=False)

    invoices, events = table('invoices'), table('audit_events')
    settlements, cancellations = table('invoice_settlements'), table('incoming_cancellations')
    items, allocations = table('invoice_items'), table('invoice_budget_allocations')
    c = invoices.c
    # This repair can also run after the parallel bank import migrations.
    reviews = [c[name] for name in ('bank_review', 'return_review') if name in c]
    candidates = sa.select(c.id, c.document_data, c.discount_percentage, c.payment_terms, *reviews).where(
        c.payment_method == 'direct_debit', c.is_outgoing.is_(False), c.is_archived.is_(False),
        c.is_self_billed.is_(False), c.is_supplier_credit.is_(False),
        c.status.not_in(('PAID', 'ARCHIVED', 'REJECTED', 'OUT_PAYMENT_RECEIVED_BOOKED', 'OUT_PROCESS_CLOSED')),
        c.direct_debit_blocked_at.is_(None), c.payment_date.is_(None), c.cash_paid_amount.is_(None),
        sa.func.coalesce(c.payment_amount, c.amount) > 0,
        ~sa.exists().where(sa.or_(settlements.c.invoice_id == c.id, settlements.c.offset_invoice_id == c.id)),
        ~sa.exists().where(cancellations.c.original_invoice_id == c.id),
    ).order_by(c.id).with_for_update()
    for row in bind.execute(candidates):
        doc = row.document_data or {}
        if not isinstance(doc, dict) or doc.get('_customer_refund') or any(row._mapping[key] for key in reviews):
            continue
        if not has_discount(doc.get('metadata'), doc.get('manual_discount'), row.discount_percentage, row.payment_terms):
            continue
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        changed = bind.execute(invoices.update().where(c.id == row.id, c.payment_method == 'direct_debit')
            .values(payment_method='transfer', version=c.version + 1, updated_at=now)
            .returning(*invoices.c)).mappings().one()
        data = _snapshot(changed)
        data['id'] = str(UUID(str(row.id)))
        if data['status'] in {'APPROVED', 'PENDING'}:
            data['status'] = data['status'].lower()
        for key, related in [('items', items), ('budget_approvals', allocations)]:
            data[key] = [dict(_snapshot(item), invoice_id=data['id']) for item in
                         bind.execute(related.select().where(related.c.invoice_id == row.id)).mappings()]
        data.update(previous_payment_method='direct_debit',
                    action_comment='Wegen Skonto automatisch von Lastschrift auf Überweisung umgestellt.')
        bind.execute(events.insert().values(actor_id=None, entity_type='invoice', entity_id=data['id'],
            action='payment.method_migrated', created_at=now, data=data))


def upgrade():
    repair(op.get_bind())


def downgrade():
    raise RuntimeError('Korrigierte Zahlungsaufträge und ihr Änderungsverlauf müssen erhalten bleiben.')
