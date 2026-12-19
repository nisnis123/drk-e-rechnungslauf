"""Highest elected bodies approve their own EUR budgets without a parent body.

Snapshot the exception when materializing a process. Organizational edits must
not silently alter an existing approval plan. Payment and sole-treasurer checks
still require a second person.
"""
from sqlalchemy.orm import defer
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows


def applies(invoice, version):
    from core.budget_distribution import distributed
    from workflows.notifications import leadership_unit
    own = invoice.budget.org_unit if invoice.budget else None
    return bool(version.document.get('policy_version') in {2, 3, 4} and not invoice.is_outgoing
                and invoice.currency == 'EUR' and not distributed(invoice)
                and own and own.voted and not own.is_archived and leadership_unit(invoice) is None)


def reconcile(db):
    """Repair untouched open cases, preserving signed documents and all evidence."""
    from processes.store import invoice_version
    from core.audit import record_invoice_change
    closed = {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED, InvoiceStatus.OUT_PROCESS_CLOSED}
    candidates = db.query(Invoice).filter(Invoice.is_outgoing.is_(False), Invoice.is_archived.is_(False),
        Invoice.status.notin_(closed), Invoice.top_level_approval.is_(False), Invoice.currency == 'EUR').options(
            defer(Invoice.file_blob), defer(Invoice.xml_blob)).all()
    count = 0
    for invoice in candidates:
        db.refresh(invoice, with_for_update=True)
        if invoice.top_level_approval or invoice.is_archived or invoice.status in closed:
            continue
        steps = db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position).all()
        if any(s.completed for s in steps) or not invoice.process_version or not applies(invoice, invoice.process_version):
            continue
        # Verify the old plan before changing it; never repair damaged signatures.
        invoice_version(db, invoice)
        invoice.top_level_approval = True
        if not invoice.treasury_review_required:
            for step in steps:
                if step.step_id == 'LEAD_APPROVAL':
                    db.delete(step)
            db.flush()
            remaining = [s for s in steps if s.step_id != 'LEAD_APPROVAL']
            for position, step in enumerate(remaining, 1):
                step.step_position = position
        db.flush()
        db.expire(invoice, ['workflows'])
        invoice_version(db, invoice)
        record_invoice_change(db, invoice, None, 'process.top_level_approval')
        count += 1
    return count
