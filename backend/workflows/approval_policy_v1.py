# Frozen policy 1 compatibility: do not change rules for already signed processes.
"""Business approval policy, shared by commands and available-action responses.

The creator is not automatically a reviewer. Only explicitly completed,
ordered workflow steps with an identified actor count as review evidence.
"""
from decimal import Decimal

from models.invoice import InvoiceStatus
from models.workflows import Workflows


INCOMING_APPROVALS = {
    "INVOICE_OK": {"SEND2CHECK"},
    "INVOICE_OK_NOTIFY": {"SEND2CHECK", "SEND2CHECK51"},
    "CHECKED_BY_BUDGET_OWNER2GL": {"ASSIGNED"},
}
OUTGOING_APPROVALS = {"SENT2CUSTOMER": {"PENDIG"}}


def needs_independent_review(invoice):
    # No implicit currency conversion: non-EUR outgoing invoices require a
    # second reviewer until a separately approved conversion policy exists.
    return (not invoice.is_outgoing or invoice.currency != "EUR"
            or invoice.amount >= Decimal("500.00"))


def completed_steps(db, invoice, *, steps=None):
    if steps is not None:
        return sorted((s for s in steps if s.completed), key=lambda s: s.step_position)
    return db.query(Workflows).filter_by(
        invoice_id=invoice.id, completed=True
    ).order_by(Workflows.step_position).all()


def has_actor(step):
    return step.completed and step.completed_by is not None and step.completed_at is not None


def independent_review_permission(db, invoice, step, user_id, *, steps=None):
    if not needs_independent_review(invoice):
        return True, ""
    approvals = OUTGOING_APPROVALS if invoice.is_outgoing else INCOMING_APPROVALS
    first_ids = approvals.get(step.step_id)
    if first_ids is None:
        return True, ""
    first = [s for s in completed_steps(db, invoice, steps=steps)
             if s.step_id in first_ids and s.step_position < step.step_position and has_actor(s)]
    if len(first) != 1:
        return False, "Zuerst muss eine Person die sachliche Erstprüfung bestätigen."
    if first[0].completed_by == user_id:
        return False, "Vier-Augen-Prinzip: Die Freigabe muss eine andere Person als die Erstprüfung übernehmen."
    return True, ""


def approval_evidence(db, invoice, *, steps=None):
    """Fail closed for incomplete, ambiguous or old single-person approvals."""
    if not needs_independent_review(invoice):
        return True, ""
    steps = completed_steps(db, invoice, steps=steps)
    approvals = OUTGOING_APPROVALS if invoice.is_outgoing else INCOMING_APPROVALS
    approved = [s for s in steps if s.step_id in approvals and has_actor(s)]
    if len(approved) == 1:
        approval = approved[0]
        first = [s for s in steps if s.step_id in approvals[approval.step_id]
                 and s.step_position < approval.step_position and has_actor(s)]
        if len(first) == 1 and first[0].completed_by != approval.completed_by:
            return True, ""
    return False, "Die nachgewiesene Freigabe durch zwei verschiedene Personen fehlt."


def payment_permission(db, invoice, *, allow_queued_reminders=False):
    from fastapi import HTTPException
    from core.invoice_balance import has_pending_delivery
    from processes.store import invoice_version
    try:
        invoice_version(db, invoice)
    except HTTPException as exc:
        return False, exc.detail
    if not invoice.budget_id:
        return False, "Bitte die Rechnung zuerst einem Budget zuordnen."
    if not invoice.is_outgoing:
        from core.incoming_documents import require_intact_incoming
        try:
            require_intact_incoming(invoice)
        except ValueError as exc:
            return False, str(exc)
    if invoice.is_archived or invoice.status in {
        InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
        InvoiceStatus.OUT_PROCESS_CLOSED,
    }:
        return False, "Rechnung ist bereits abgeschlossen."
    if has_pending_delivery(db, invoice, allow_queued_reminders=allow_queued_reminders):
        return False, "Der Versand ist noch nicht bestätigt. Bitte den Postausgang prüfen."
    steps = db.query(Workflows).filter_by(invoice_id=invoice.id).all()
    if not steps:
        return False, "Für die Rechnung fehlt ein Freigabeverlauf."
    if invoice.is_outgoing:
        if any(s.step_id.startswith('REVIEW_') and not has_actor(s) for s in steps):
            return False, 'Vor der Zahlung müssen die zusätzlichen Prüfungen abgeschlossen sein.'
        sent = [s for s in steps if s.step_id == "SENT2CUSTOMER" and has_actor(s)]
        if len(sent) != 1:
            return False, "Die Ausgangsrechnung muss zunächst freigegeben und versandt werden."
    elif any(not s.completed and s.step_id != "MARK_AS_PAID" for s in steps):
        return False, "Vor der Zahlung müssen alle Freigaben abgeschlossen sein."
    return approval_evidence(db, invoice)
