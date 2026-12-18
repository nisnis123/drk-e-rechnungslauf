"""Payment-based income for the dashboard, independent of invoice reservations."""
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import case, func, or_
from sqlalchemy.orm import load_only, selectinload

from core.invoice_balance import PAID, ZERO, balance, has_balance_changes, outgoing_credits, proportional, refund_cases
from models.budget_booking import BudgetBooking
from models.invoice import Invoice, InvoiceStatus, InvoiceYearShare
from models.invoice_correction import InvoiceSettlement, OutgoingCredit
from models.workflows import Workflows


@dataclass
class BudgetIncome:
    paid: Decimal = Decimal(0)
    outstanding: Decimal = Decimal(0)
    outstanding_count: int = 0
    unconverted_count: int = 0


@dataclass(frozen=True)
class IncomeShare:
    gross: Decimal
    paid: Decimal
    outstanding: Decimal
    refunded: Decimal


def invoice_paid_condition():
    return Invoice.status.in_([
        InvoiceStatus.PAID, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED,
        InvoiceStatus.OUT_PROCESS_CLOSED,
    ])


def outgoing_sent_condition():
    return or_(
        Invoice.status.in_([
            InvoiceStatus.OUT_SENT_AWAITING_PAYMENT,
            InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT,
            InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT,
            InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE,
        ]),
        # The current workflow can retain OUT_APPROVED_READY_TO_SEND after mail.
        Invoice.workflows.any((Workflows.step_id == 'SENT2CUSTOMER') & (Workflows.completed == True)),
    )


def income_invoice_counts(db, budget_ids):
    """Count receipts once in a summary spanning several allocated budgets."""
    from core.budget_distribution import scope
    paid = invoice_paid_condition()
    outstanding = ~paid & outgoing_sent_condition() & ~Invoice.status.in_([InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED])
    euro = or_(Invoice.currency == 'EUR', Invoice.currency.is_(None), Invoice.currency == '')
    open_count, foreign_count = db.query(func.count(case((outstanding & euro, Invoice.id))),
                    func.count(case(((paid | outstanding) & ~euro, Invoice.id)))).filter(
        Invoice.is_outgoing.is_(True), scope(budget_ids), ~has_balance_changes()).one()
    for invoice, shares in adjusted_incomes(db, budget_ids):
        opened = any(row.outstanding for row in shares.values())
        if invoice.currency in (None, '', 'EUR'):
            open_count += opened
        else:
            foreign_count += opened or any(row.paid for row in shares.values())
    from core.supplier_credit import incomes
    open_credits, foreign_credits = set(), set()
    for invoice_id, _, currency, _, outstanding in incomes(db, budget_ids):
        if currency not in (None, '', 'EUR'):
            foreign_credits.add(invoice_id)
        elif outstanding:
            open_credits.add(invoice_id)
    return open_count + len(open_credits), foreign_count + len(foreign_credits)


def corrected_income_shares(db, invoice, *, open_invoice):
    from core.budget_distribution import accounting_rows, amounts
    from core.payment_discount import reduced_income_shares

    value = balance(db, invoice)
    allocated = amounts(invoice)
    corrected = {key: ZERO for key in allocated} if value.cancelled else reduced_income_shares(invoice, value.reduction)
    if value.credit and not value.cancelled:
        for inputs, in outgoing_credits(db, invoice).filter_by(state='issued').with_entities(OutgoingCredit.inputs):
            for key, amount in inputs['budget_shares'].items():
                corrected[int(key)] -= Decimal(amount)
    if value.return_fee and not value.cancelled:
        # Fee reimbursement follows the primary revenue budget, separate from the bank expense.
        primary = invoice.budget_id if invoice.budget_id in allocated else min(allocated)
        allocated[primary] += value.return_fee
        corrected[primary] += value.return_fee
    outstanding = proportional(value.outstanding, corrected) if open_invoice and value.outstanding else {}

    # Unlinked cash adjustments retain their prior proportional allocation.
    manual = db.query(func.coalesce(func.sum(InvoiceSettlement.amount), 0)).filter_by(
        invoice_id=invoice.id, kind='refund').scalar()
    received = proportional(value.paid, allocated)
    # Refunding cash above the invoice's allocations does not undo budget income.
    unallocated_cash = value.paid - sum(received.values(), ZERO)
    manual = max(ZERO, manual - unallocated_cash)
    manual_refunds = proportional(manual, received) if manual else {}
    linked = {}
    if value.credit and value.settled:
        rows = accounting_rows()
        refunds, refund = refund_cases(db, invoice)
        linked = dict(refunds.join(rows, rows.c.invoice_id == refund.id).filter(
            OutgoingCredit.state == 'issued', refund.status.in_(PAID))
            .group_by(rows.c.budget_id).with_entities(rows.c.budget_id, func.sum(rows.c.amount)).all())

    result = {}
    for key in allocated:
        refunded = manual_refunds.get(key, ZERO) + linked.get(key, ZERO)
        result[key] = IncomeShare(corrected[key], received.get(key, ZERO) - refunded, outstanding.get(key, ZERO), refunded)
    if invoice.payment_date:
        for prior in db.query(InvoiceYearShare).filter_by(invoice_id=invoice.id).order_by(InvoiceYearShare.booking_date):
            current = result[prior.target_id]
            paid = min(current.paid, prior.amount)
            result[prior.budget_id] = IncomeShare(prior.amount, paid, ZERO, ZERO)
            result[prior.target_id] = IncomeShare(current.gross - prior.amount, current.paid - paid,
                                                 current.outstanding, current.refunded)
    return result


def adjusted_incomes(db, budget_ids):
    from core.budget_distribution import scope
    outgoing = outgoing_sent_condition()
    closed = Invoice.status.in_(PAID | {InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED})
    for invoice, is_open in db.query(Invoice, outgoing & ~closed).options(load_only(
            Invoice.id, Invoice.amount, Invoice.budget_id, Invoice.currency, Invoice.is_outgoing,
            Invoice.status, Invoice.payment_amount, Invoice.cash_paid_amount, Invoice.payment_date, Invoice.return_review), selectinload(Invoice.budget_allocations)).filter(
            Invoice.is_outgoing.is_(True), or_(scope(budget_ids), Invoice.id.in_(db.query(InvoiceYearShare.invoice_id)
                .filter(InvoiceYearShare.budget_id.in_(budget_ids)))), has_balance_changes()):
        yield invoice, corrected_income_shares(db, invoice, open_invoice=is_open)


def budget_income_totals(db, budget_ids):
    """Only query authorized budgets supplied by the caller; retain paid archives.

    PROCESS_CLOSED is the outgoing workflow's payment confirmation. Archiving
    alone is not evidence of payment. Manual income is already confirmed cash;
    reversal records subtract it again. No exchange rate is recorded for foreign
    invoices, so they cannot be added to a EUR total.
    """
    totals = {budget_id: BudgetIncome() for budget_id in budget_ids}
    if not totals:
        return totals
    paid = invoice_paid_condition()
    sent = outgoing_sent_condition()
    outstanding = ~paid & sent & ~Invoice.status.in_([InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED])
    euro = or_(Invoice.currency == 'EUR', Invoice.currency.is_(None), Invoice.currency == '')
    from core.budget_distribution import accounting_rows
    allocations = accounting_rows()
    rows = db.query(
        allocations.c.budget_id,
        func.sum(case((paid & euro, allocations.c.amount), else_=0)),
        func.sum(case((outstanding & euro, allocations.c.amount), else_=0)),
        func.sum(case((outstanding & euro, 1), else_=0)),
        func.sum(case(((paid | outstanding) & ~euro, 1), else_=0)),
    ).select_from(Invoice).join(allocations, allocations.c.invoice_id == Invoice.id).filter(
        allocations.c.budget_id.in_(totals), Invoice.is_outgoing.is_(True), ~has_balance_changes()
    ).group_by(allocations.c.budget_id).all()
    for budget_id, paid_amount, outstanding_amount, count, unconverted in rows:
        totals[budget_id] = BudgetIncome(paid_amount or Decimal(0), outstanding_amount or Decimal(0), int(count), int(unconverted))

    for invoice, shares in adjusted_incomes(db, totals):
        for budget_id in totals.keys() & shares.keys():
            share = shares[budget_id]
            if invoice.currency not in (None, '', 'EUR'):
                totals[budget_id].unconverted_count += bool(share.paid or share.outstanding)
            else:
                totals[budget_id].paid += share.paid
                totals[budget_id].outstanding += share.outstanding
                totals[budget_id].outstanding_count += bool(share.outstanding)

    from core.supplier_credit import incomes
    for _, key, currency, received, pending in incomes(db, budget_ids):
        if currency not in (None, '', 'EUR'):
            totals[key].unconverted_count += 1
        else:
            totals[key].paid += received
            totals[key].outstanding += pending
            totals[key].outstanding_count += bool(pending)

    signed = case((BudgetBooking.reversal_of_id.is_not(None), -BudgetBooking.amount), else_=BudgetBooking.amount)
    bookings = db.query(BudgetBooking.budget_id, func.sum(signed)).filter(
        BudgetBooking.budget_id.in_(totals), BudgetBooking.kind == 'income',
    ).group_by(BudgetBooking.budget_id).all()
    for budget_id, amount in bookings:
        totals[budget_id].paid += amount
    return totals
