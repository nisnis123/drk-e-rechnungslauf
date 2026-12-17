"""Scoped invoice volumes, independent of list pagination and selected status."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import and_, func

from core.access import FINANCE_ROLES, access_summary, roles_for
from core.budget_distribution import scope
from core.customer_refunds import is_linked_refund
from core.invoice_balance import balance, has_balance_changes
from core.outgoing_dispatch import dispatch_day
from core.workspace import build_workspace
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus, PAID_INVOICE_STATUSES as PAID
from models.workflows import Workflows

CLOSED = PAID | {InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED}


def open_invoices():
    return and_(Invoice.is_archived.is_(False), Invoice.status.notin_(CLOSED))


def apply_view(query, view):
    if view == 'offen':
        return query.filter(open_invoices())
    if view == 'bezahlt':
        return query.filter(Invoice.status.in_(PAID))
    if view == 'archiv':
        return query.filter(Invoice.is_archived.is_(True))
    return query


def currency_totals(query, db, *, open_only=False):
    currency = func.coalesce(Invoice.currency, 'EUR')
    changes = has_balance_changes()
    totals = defaultdict(Decimal, query.filter(~changes).with_entities(
        currency, func.coalesce(func.sum(Invoice.amount), 0)).group_by(currency).all())
    from sqlalchemy.orm import load_only
    for invoice in query.options(load_only(Invoice.id, Invoice.currency, Invoice.amount, Invoice.is_outgoing,
            Invoice.payment_amount, Invoice.cash_paid_amount, Invoice.status, Invoice.is_supplier_credit, Invoice.expense_reduction)).filter(changes):
        value = balance(db, invoice)
        amount = value.outstanding if open_only else max(Decimal(0), value.gross(invoice.amount) - value.reduction)
        if invoice.expense_reduction and not open_only:
            amount = -(value.paid + value.offset_in)
        totals[invoice.currency or 'EUR'] += amount
    return [dict(currency=code, amount=str(Decimal(amount).quantize(Decimal('0.01')))) for code, amount in sorted(totals.items())]


def overview(db, token, outgoing, year=None):
    access = access_summary(db, token)
    year = year or dispatch_day().year
    query = db.query(Invoice).filter(Invoice.status != InvoiceStatus.REJECTED,
        ~Invoice.workflows.any(and_(Workflows.completed.is_(True),
            Workflows.step_id.in_(['CANCELLED', 'SUPPLIER_CANCELLED']))))
    if not roles_for(token) & FINANCE_ROLES:
        budgets = db.query(Budget.id).filter(Budget.org_unit_id.in_(access['finance_org_ids'])).statement
        query = query.filter(scope(budgets))
    direction = query.filter(Invoice.is_outgoing.is_(outgoing))
    annual = query.filter(Invoice.invoice_date >= datetime(year, 1, 1),
                         Invoice.invoice_date < datetime(year + 1, 1, 1))
    workspace = build_workspace(db, token, access)
    return dict(year=year, total=direction.count(), open_amounts=currency_totals(direction.filter(open_invoices(), ~is_linked_refund(), ~Invoice.is_supplier_credit), db, open_only=True),
        actions_required=workspace['tasks']['direction_counts']['outgoing' if outgoing else 'incoming'],
        annual_income=currency_totals(annual.filter(Invoice.is_outgoing.is_(True) | (Invoice.is_supplier_credit & ~Invoice.expense_reduction)), db),
        annual_expenses=currency_totals(annual.filter(Invoice.is_outgoing.is_(False), ~is_linked_refund(), ~Invoice.is_supplier_credit | Invoice.expense_reduction), db))
