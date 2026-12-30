"""Versioned approval controls; immutable old signatures retain their old rules."""
from core.board import board_name
from models.invoice import InvoiceStatus
from models.process import ProcessVersion
from models.workflows import Workflows
from workflows import approval_policy_v1 as legacy

completed_steps = legacy.completed_steps
has_actor = legacy.has_actor


def modern(db, invoice):
    version = db.get(ProcessVersion, invoice.process_version_id) if invoice.process_version_id else None
    return bool(version and version.document.get('policy_version') in {2, 3, 4})


def needs_independent_review(invoice):
    return not invoice.is_outgoing or invoice.currency != 'EUR'


def evidence_step(db, invoice, id, *, steps=None):
    found = [s for s in completed_steps(db, invoice, steps=steps) if s.step_id == id and has_actor(s)]
    return found[0] if len(found) == 1 else None


def independent_review_permission(db, invoice, step, user_id, *, steps=None):
    from core.budget_distribution import distributed
    if step.step_id.startswith('REVIEW_'):
        from processes.rules import exclusions
        if user_id in exclusions(invoice, step, steps if steps is not None else invoice.workflows):
            return False, 'Für diese Zusatzprüfung ist eine andere Person erforderlich.'
    if distributed(invoice):
        actors = {a.approved_by for a in invoice.budget_allocations if a.approved_by is not None}
        if step.step_id == 'LEAD_APPROVAL' and user_id in actors:
            return False, 'Die zusätzliche Leitungsfreigabe muss eine andere Person als die Budgetfreigabe übernehmen.'
        if step.step_id in {'MARK_AS_PAID', 'PAID'} and user_id in actors:
            independent_leads = all(a.lead_approved_by is not None and a.lead_approved_by != user_id for a in invoice.budget_allocations)
            if not invoice.treasury_review_required or not independent_leads:
                return False, 'Vier-Augen-Prinzip: Budgetfreigabe und Zahlung müssen verschiedene Personen übernehmen.'
        if invoice.is_outgoing and step.step_id == 'SENT2CUSTOMER' and any(s.step_id == 'LEAD_APPROVAL' for s in (steps if steps is not None else invoice.workflows)):
            # The lead must be independent of creation and budget approval.
            # Sending the approved EUR invoice is not another approval.
            excluded = actors | {None, invoice.creator_id}
            if invoice.process_branch != 'OUTGOING_HIGH':
                excluded.add(user_id)  # Keep the legacy process restrictions.
            if any(a.lead_approved_by in excluded or a.lead_approved_at is None for a in invoice.budget_allocations):
                return False, 'Vor dem Versand fehlen unabhängige Leitungsfreigaben für die betroffenen Budgets.'
    if not modern(db, invoice):
        return legacy.independent_review_permission(db, invoice, step, user_id, steps=steps)
    # Explicitly disabling statement closure also covers the sole-treasurer
    # exception for manual payments. Historic signed versions keep their policy.
    if not invoice.is_outgoing and step.step_id in {'MARK_AS_PAID', 'PAID'}:
        doc = invoice.process_version.document
        separate = doc.get('manual_separation')
        if separate is None:
            separate = doc.get('bank_statement_closure') is False
        if separate and approved_by(invoice, steps if steps is not None else invoice.workflows, user_id):
            return False, 'Vier-Augen-Prinzip: Eine andere Person aus der Kasse muss die Zahlung bestätigen.'
    if step.step_id == 'LEAD_APPROVAL':
        budget = evidence_step(db, invoice, 'BUDGET_APPROVAL', steps=steps)
        # Recording an incoming invoice is not an approval. Its lead must be
        # independent of the documented budget approver and all partial approvers.
        if not invoice.is_outgoing and (not budget or budget.step_position >= step.step_position):
            return False, 'Die dokumentierte Budgetfreigabe vor der Leitungsfreigabe fehlt.'
        if budget and budget.completed_by == user_id:
            return False, 'Die zusätzliche Leitungsfreigabe muss eine andere Person als die Budgetfreigabe übernehmen.'
        if invoice.is_outgoing and user_id == invoice.creator_id:
            return False, 'Wer die Ausgangsrechnung erstellt hat, darf die Leitungsfreigabe nicht selbst erteilen.'
    first_id = ('BUDGET_APPROVAL' if not invoice.is_outgoing and step.step_id in {'MARK_AS_PAID', 'PAID'}
                else 'FOREIGN_REVIEW' if invoice.is_outgoing and invoice.currency != 'EUR' and step.step_id == 'SENT2CUSTOMER'
                else None)
    if first_id:
        first = evidence_step(db, invoice, first_id, steps=steps)
        if not first or first.step_position >= step.step_position:
            return False, 'Die dokumentierte Budgetfreigabe bzw. Erstprüfung fehlt.'
        if first.completed_by == user_id:
            if first_id == 'BUDGET_APPROVAL' and invoice.treasury_review_required:
                lead = evidence_step(db, invoice, 'LEAD_APPROVAL', steps=steps)
                if (lead and first.step_position < lead.step_position < step.step_position
                        and lead.completed_by != user_id):
                    return True, ''
            return False, 'Vier-Augen-Prinzip: Budgetfreigabe und Zahlung bzw. Erstprüfung und Versand müssen verschiedene Personen übernehmen.'
    if invoice.is_outgoing and step.step_id == 'SENT2CUSTOMER' and (invoice.process_branch == 'OUTGOING_HIGH'
            or any(s.step_id == 'LEAD_APPROVAL' for s in (steps if steps is not None else invoice.workflows))):
        lead = evidence_step(db, invoice, 'LEAD_APPROVAL', steps=steps)
        if not lead or lead.step_position >= step.step_position or lead.completed_by == invoice.creator_id:
            return False, 'Vor dem Versand muss eine andere Person als der Rechnungsersteller die Leitungsfreigabe erteilen.'
    return True, ''


def approval_evidence(db, invoice, *, steps=None):
    from core.budget_distribution import distributed
    if distributed(invoice) and any(a.approved_by is None or a.approved_at is None for a in invoice.budget_allocations):
        return False, 'Die Zustimmung aller betroffenen Budgetverantwortlichen fehlt.'
    if not modern(db, invoice):
        return legacy.approval_evidence(db, invoice, steps=steps)
    if invoice.is_outgoing:
        sent = evidence_step(db, invoice, 'SENT2CUSTOMER', steps=steps)
        if not sent:
            return False, 'Die Rechnung wurde noch nicht freigegeben und versandt.'
        return independent_review_permission(db, invoice, sent, sent.completed_by, steps=steps)
    budget = evidence_step(db, invoice, 'BUDGET_APPROVAL', steps=steps)
    paid = evidence_step(db, invoice, 'MARK_AS_PAID', steps=steps) or evidence_step(db, invoice, 'PAID', steps=steps)
    if not budget or not paid:
        return False, 'Budgetfreigabe und Zahlungsbestätigung durch verschiedene Personen fehlen.'
    return independent_review_permission(db, invoice, paid, paid.completed_by, steps=steps)


def payment_permission(db, invoice, user_id=None, *, before_self_billing_delivery=False, allow_queued_reminders=False,
                       bank_statement=False):
    from core.budget_monitoring import pending
    from core.invoice_balance import has_pending_delivery
    if getattr(invoice, 'bank_review', None) and not bank_statement:
        return False, 'Kontoauszug liegt vor. Die Zahlung ist bereits erfasst und wird nachgeprüft.'
    if pending(db, invoice):
        return False, f'Budget gesperrt · Die zusätzliche Freigabe durch {board_name(db, invoice.budget)} fehlt.'
    from core.self_billing import delivery, requires_delivery
    if not before_self_billing_delivery and requires_delivery(invoice):
        if not delivery(invoice).get('at'):
            return False, ('Bitte zuerst die Zustellung der Gutschrift an den Leistungserbringer dokumentieren.'
                if invoice.is_self_billed else 'Bitte zuerst die Zustellung des Korrekturbelegs dokumentieren.')
    if not modern(db, invoice):
        return legacy.payment_permission(db, invoice, allow_queued_reminders=allow_queued_reminders)
    from fastapi import HTTPException
    from processes.store import invoice_version
    try:
        invoice_version(db, invoice)
        if not invoice.is_outgoing:
            from core.incoming_documents import require_intact_incoming
            require_intact_incoming(invoice)
    except (HTTPException, ValueError) as exc:
        return False, exc.detail if isinstance(exc, HTTPException) else str(exc)
    if not invoice.budget_id:
        return False, 'Bitte zuerst ein Budget zuordnen.'
    if invoice.is_archived or invoice.status in {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED, InvoiceStatus.OUT_PROCESS_CLOSED}:
        return False, 'Rechnung ist bereits abgeschlossen.'
    if has_pending_delivery(db, invoice, allow_queued_reminders=allow_queued_reminders):
        return False, 'Der Versand ist noch nicht bestätigt. Bitte den Postausgang prüfen.'
    steps = db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position).all()
    if invoice.is_outgoing:
        if any(s.step_id.startswith('REVIEW_') and not has_actor(s) for s in steps):
            return False, 'Zuerst alle zusätzlich konfigurierten Prüfungen abschließen.'
        return approval_evidence(db, invoice)
    if any(s.step_id != 'MARK_AS_PAID' and not has_actor(s) for s in steps):
        return False, 'Vor der Zahlung müssen Budgetfreigabe und alle zusätzlichen Freigaben abgeschlossen sein.'
    payment = next((s for s in steps if s.step_id=='MARK_AS_PAID'), None)
    if not payment or user_id is None:
        return False, 'Die Zahlungsbestätigung benötigt eine identifizierte Person aus der Kasse.'
    # Sending an approved correction is not a payment confirmation. The budget
    # approver may send it, but the normal separation rules still apply to payment.
    from core.customer_refunds import reference
    sending_refund = before_self_billing_delivery and reference(invoice)
    if bank_statement or sending_refund:
        first = evidence_step(db, invoice, 'BUDGET_APPROVAL', steps=steps)
        if not first or first.step_position >= payment.step_position:
            return False, 'Die dokumentierte Budgetfreigabe fehlt.'
        if any(a.approved_by is None or a.approved_at is None for a in invoice.budget_allocations):
            return False, 'Budgetanteile sind noch nicht vollständig freigegeben.'
        if bank_statement and statement_conflict(invoice, steps, user_id, recorded=bool(invoice.bank_review)):
            return False, 'Kontoauszug muss durch eine andere Person aus der Kasse bestätigt werden.'
        return True, ''
    return independent_review_permission(db, invoice, payment, user_id)


def statement_conflict(invoice, steps, user_id, *, recorded=False):
    """Call only after verifying the signed process and its workflow."""
    setting = invoice.process_version.document.get('bank_statement_closure')
    # Versions predating the switch may finish an already posted early debit.
    # A new import after approval and an explicit opt-out still require independence.
    if setting is True or (recorded and setting is None):
        return False
    return approved_by(invoice, steps, user_id)


def approved_by(invoice, steps, user_id):
    return (any(s.completed_by == user_id for s in steps if s.completed and s.step_id in
                {'BUDGET_APPROVAL', 'LEAD_APPROVAL', 'BUDGET_ALLOCATION_APPROVAL'})
            or any(user_id in (a.approved_by, a.lead_approved_by) for a in invoice.budget_allocations))
