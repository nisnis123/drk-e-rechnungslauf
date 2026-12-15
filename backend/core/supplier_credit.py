"""An incoming original can represent money received for our own services."""
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, func, literal, select, union_all

from core import budget_distribution, budget_year
from core.invoice_balance import proportional
from models.audit import BudgetEntry
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice, InvoiceStatus, PAID_INVOICE_STATUSES
from models.invoice_correction import InvoiceSettlement, SupplierCreditShare


def check_original(db, fingerprint, *, standalone):
    """Do not reuse one credit as both an independent receipt and a correction."""
    if not fingerprint:
        return
    if standalone and db.query(IncomingCancellation.id).filter_by(fingerprint=fingerprint).first():
        raise HTTPException(409, 'Dieses Original wurde bereits als Korrekturbeleg erfasst.')
    if db.query(Invoice.id).filter(Invoice.is_supplier_credit, Invoice.status != InvoiceStatus.REJECTED,
            Invoice.validation_report['input_sha256'].as_string() == fingerprint).first():
        raise HTTPException(409, 'Dieses Original wurde bereits als Lieferantengutschrift erfasst.')


def book(db, invoice, event, actor):
    """Allocate against unpaid cents, then map only this receipt to its cash year."""
    from api.invoices import lock_budgets
    from core.budget_monitoring import schedule

    remaining = budget_distribution.amounts(invoice)
    for source, paid in db.query(SupplierCreditShare.source_id, func.sum(SupplierCreditShare.amount)).join(
            InvoiceSettlement, InvoiceSettlement.id == SupplierCreditShare.settlement_id).filter(
            InvoiceSettlement.invoice_id == invoice.id).group_by(SupplierCreditShare.source_id):
        remaining[source] -= paid
    shares = proportional(event.amount, remaining)
    if sum(shares.values()) != event.amount:
        raise HTTPException(409, 'Die offenen Budgetanteile reichen für den Ausgleich nicht aus.')
    budgets = {b.id: b for b in lock_budgets(db, *remaining)}
    for key, part in sorted(shares.items()):
        if not part:
            continue
        budget = budgets[key]
        if budget.start_date and event.booking_date.year < budget.start_date.year:
            raise HTTPException(409, 'Das Buchungsdatum liegt vor dem Budgetjahr.')
        if budget.start_date:
            for year in range(budget.start_date.year + 1, event.booking_date.year + 1):
                budget, _ = budget_year.successor(db, budget, year, 'carried')
        if budget.retention_purged_at:
            raise HTTPException(409, 'Das Budgetjournal ist nicht mehr verfügbar.')
        db.add(SupplierCreditShare(settlement_id=event.id, source_id=key, budget_id=budget.id, amount=part))
        # As in the income projection, never treat foreign amounts as EUR.
        if invoice.currency not in ('EUR', '', None):
            continue
        if invoice.expense_reduction:
            budget.remaining_amount += part
            schedule(db, budget.id, actor_id=actor)
        else:
            budget.outgoing_amount = (budget.outgoing_amount or Decimal(0)) + part
        db.add(BudgetEntry(budget_id=budget.id, invoice_id=invoice.id,
                           incoming_delta=-part if invoice.expense_reduction else 0,
                           outgoing_delta=0 if invoice.expense_reduction else part,
                           reason='invoice.expense_reduction' if invoice.expense_reduction else 'invoice.credit_income'))
    db.flush()


def projection(budget_ids):
    """One row per invoice and actual budget, including unpaid portions on the approval budget."""
    share, event = SupplierCreditShare, InvoiceSettlement
    received = select(event.invoice_id, share.source_id, share.budget_id, share.amount, event.booking_date).join(
        event, event.id == share.settlement_id).cte()
    prior = select(received.c.invoice_id, received.c.source_id, func.sum(received.c.amount).label('paid')).group_by(
        received.c.invoice_id, received.c.source_id).subquery()
    rows = budget_distribution.accounting_rows()
    unpaid = rows.c.amount - func.coalesce(prior.c.paid, 0)
    active = ~Invoice.status.in_(PAID_INVOICE_STATUSES | {InvoiceStatus.ARCHIVED, InvoiceStatus.REJECTED})
    outstanding = select(rows.c.invoice_id, rows.c.budget_id, literal(0, type_=share.amount.type).label('paid'),
        case((active, unpaid), else_=0).label('outstanding'),
        literal(None, type_=event.booking_date.type).label('paid_on')).select_from(rows).join(
        Invoice, Invoice.id == rows.c.invoice_id).outerjoin(prior,
        (prior.c.invoice_id == rows.c.invoice_id) & (prior.c.source_id == rows.c.budget_id)).where(
            Invoice.is_supplier_credit, rows.c.budget_id.in_(budget_ids), ~Invoice.status.in_(PAID_INVOICE_STATUSES), unpaid > 0)
    combined = union_all(outstanding, select(received.c.invoice_id, received.c.budget_id, received.c.amount,
        literal(0), received.c.booking_date).where(received.c.budget_id.in_(budget_ids))).subquery()
    return select(combined.c.invoice_id, combined.c.budget_id, func.sum(combined.c.paid).label('paid'),
        func.sum(combined.c.outstanding).label('outstanding'), func.max(combined.c.paid_on).label('paid_on')
        ).group_by(combined.c.invoice_id, combined.c.budget_id).subquery()


def incomes(db, budget_ids):
    amounts = projection(budget_ids)
    return db.query(amounts.c.invoice_id, amounts.c.budget_id, Invoice.currency, amounts.c.paid,
                    amounts.c.outstanding).join(Invoice, Invoice.id == amounts.c.invoice_id).filter(
                        ~Invoice.expense_reduction, (amounts.c.paid > 0) | (amounts.c.outstanding > 0))
