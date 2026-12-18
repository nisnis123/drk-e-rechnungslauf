"""Compensating cash entries. The original invoice and its approvals remain intact."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func

from core import budget_monitoring, budget_year, receipt_waiver
from core.audit import record_invoice_change
from core.customer_refunds import reference
from core.invoice_balance import (adjust_budget, balance, cancel_stale_reminders, has_pending_delivery,
                                  record_settlement, refund_review_pending, unreversed)
from core.invoice_ids import InvoiceId
from core.payment_discount import REASON
from models.audit import BudgetEntry
from models.invoice import InvoiceStatus, InvoiceYearShare
from models.invoice_correction import InvoiceSettlement
from processes.store import invoice_version
from schema.budget_booking import BookingCreate
from schema.money import Money


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ReturnedPayment(StrictModel):
    id: InvoiceId
    version: int = Field(ge=1)
    payment_id: str = Field(min_length=1, max_length=48)
    amount: Money = Field(gt=0)


class ReturnOrder(StrictModel):
    parts: list[ReturnedPayment] = Field(min_length=1, max_length=50)
    reopen: Literal[True]
    undo_discount: StrictBool = True
    fee: Money = Decimal(0)
    fee_budget_id: int | None = Field(None, gt=0)
    authorization_reference: str = Field('', max_length=1000)
    pass_fee: StrictBool = False


class ManualReturn(ReturnOrder):
    day: date
    evidence: str = Field(min_length=10, max_length=1000)
    method: Literal['direct_debit', 'transfer', 'other']


class FollowUp(StrictModel):
    version: int = Field(ge=1)
    task: Literal['clarify', 'account', 'fee']
    note: str = Field(min_length=5, max_length=500)


TASKS = {'clarify': 'Rückgabe klären', 'account': 'Bankverbindung prüfen', 'fee': 'Weiterberechnung der Bankgebühr prüfen'}


def pending_fee(db, invoice):
    review = invoice.return_review or {}
    if not review.get('pending') or not invoice.is_outgoing:
        return Decimal(0)
    if 'fee' in review:
        return Decimal(review['fee'])
    # Before fee decisions were introduced the amount lived only on the return.
    last = db.query(InvoiceSettlement).filter_by(invoice_id=invoice.id, kind='return').order_by(
        InvoiceSettlement.created_at.desc(), InvoiceSettlement.id.desc()).first()
    return Decimal((last.return_details or {}).get('fee', '0')) if last else Decimal(0)


def permitted_tasks(invoice, actor, treasury, units, *, db=None, staffed=None):
    pending = (invoice.return_review or {}).get('tasks', [])
    if treasury:
        return pending
    if pending and invoice.is_outgoing:
        from core.org_memberships import responsibility_unit
        budgets = [a.budget for a in invoice.budget_allocations] or [invoice.budget]
        if any((unit := responsibility_unit(db, budget.org_unit, staffed=staffed)) and unit.id in units
               for budget in budgets if budget):
            return pending
    if 'account' in pending and (actor == invoice.creator_id
            or any(s.completed_by == actor and s.step_id == 'BUDGET_APPROVAL' for s in invoice.workflows)
            or any(b and b.org_unit_id in units for b in [invoice.budget, *(a.budget for a in invoice.budget_allocations)])):
        return ['account']
    return []


def payable(db, invoice, value):
    if (invoice.is_supplier_credit or reference(invoice) or (invoice.currency or 'EUR') != 'EUR'
            or invoice.status in (InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED)
            or value.cancelled or value.correction_pending or value.credit or value.settled or value.offset_in
            or value.refundable or value.goodwill or receipt_waiver.pending(invoice)
            or (invoice.is_outgoing and refund_review_pending(db, invoice))):
        return False
    return value.paid > 0 and not has_pending_delivery(db, invoice, allow_queued_reminders=True)


def payments(db, invoice, value=None):
    value = value or balance(db, invoice)
    if not payable(db, invoice, value):
        return []
    entries = db.query(InvoiceSettlement).filter_by(invoice_id=invoice.id, kind='payment').filter(
        unreversed()).order_by(InvoiceSettlement.booking_date.desc(), InvoiceSettlement.created_at.desc()).all()
    result = []
    if not entries and invoice.is_paid and invoice.payment_date and any(
            s.step_id in ('PAID', 'MARK_AS_PAID', 'PROCESS_CLOSED') and s.completed and s.completed_by for s in invoice.workflows):
        # A legacy workflow completion can be the only preserved payment evidence.
        result = [('legacy', invoice.payment_date, value.paid)]
    elif sum(e.amount for e in entries) == value.paid:
        result = [(e.id, e.booking_date, e.amount) for e in entries]
    return [dict(id=invoice.id, version=invoice.version, number=invoice.invoice_number or '',
                 outgoing=invoice.is_outgoing, party=invoice.customer_name if invoice.is_outgoing else invoice.supplier_name,
                 payment_id=key, day=day.isoformat(), amount=str(amount), original=str(value.original),
                 outstanding=str(value.outstanding), discount=str(value.discount)) for key, day, amount in result]


def undo_discount(db, invoice, actor, day, evidence, amount):
    discount = db.query(InvoiceSettlement).filter_by(invoice_id=invoice.id, kind='discount').filter(unreversed()).one_or_none()
    if not discount or discount.amount != amount:
        raise HTTPException(409, 'Skonto konnte nicht eindeutig zugeordnet werden.')
    delta = BudgetEntry.outgoing_delta if invoice.is_outgoing else BudgetEntry.incoming_delta
    shares = db.query(BudgetEntry.budget_id, func.sum(delta)).filter_by(
        invoice_id=invoice.id, reason=REASON).group_by(BudgetEntry.budget_id).order_by(BudgetEntry.budget_id).all()
    if sum(value for _, value in shares) != -amount:
        raise HTTPException(409, 'Budgetanteile des Skontos sind nicht eindeutig.')
    for key, value in shares:
        adjust_budget(db, invoice, key, value, REASON)
    if not invoice.is_outgoing:
        budget_monitoring.schedule(db, *(key for key, _ in shares), actor_id=actor)
    record_settlement(db, invoice, actor, 'undo_skonto', amount, day, evidence, reverses=discount.id)


def reopen(db, invoice, actor, part, payment_id, day, evidence, method, order, fee, bank):
    invoice_version(db, invoice)
    value = balance(db, invoice)
    payment = next((p for p in payments(db, invoice, value) if p['payment_id'] == payment_id), None)
    if not payment or Decimal(payment['amount']) != part.amount or payment['day'] > day.isoformat():
        raise HTTPException(409, 'Keine passende, noch nicht zurückgegebene Zahlung. Guthaben und Gutschriften separat prüfen.')
    if db.query(InvoiceYearShare).filter_by(invoice_id=invoice.id).first():
        raise HTTPException(409, 'Die Zahlung ist bereits über mehrere Haushaltsjahre verteilt. Bitte die Jahreszuordnung klären.')
    cancel_stale_reminders(db, invoice)
    if payment_id == 'legacy':
        paid = next((s for s in invoice.workflows if s.step_id in ('PAID', 'MARK_AS_PAID', 'PROCESS_CLOSED') and s.completed), None)
        if not paid or not paid.completed_by:
            raise HTTPException(409, 'Der ursprüngliche Zahlungsnachweis fehlt.')
        payment_id = record_settlement(db, invoice, paid.completed_by, 'payment', value.paid,
            invoice.payment_date, 'Übernommen aus dem ursprünglichen Zahlungsabschluss.').id
    if order.undo_discount and value.discount:
        undo_discount(db, invoice, actor, day, evidence, value.discount)
    invoice.cash_paid_amount = value.paid - part.amount
    invoice.payment_date = None
    if invoice.is_archived or invoice.is_paid:
        invoice.is_archived = False
        invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT if invoice.is_outgoing else InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER
        for step in list(invoice.workflows):
            if step.step_id == 'PAID':
                # Ad-hoc closing marker appended by /paid, outside the signed workflow.
                invoice.workflows.remove(step)
            elif step.step_id in ('MARK_AS_PAID', 'PROCESS_CLOSED', 'OUT_PAYMENT_RECEIVED_BOOKED'):
                step.completed, step.completed_at, step.completed_by = False, None, None
    if invoice.bank_review:
        pending = list(invoice.bank_review['payments'])
        match = next((p for p in pending if p.get('payment_id') == payment_id), None)
        if not match:
            match = next((p for p in pending if not p.get('payment_id') and p['day'] == payment['day']
                          and Decimal(p['amount']) == part.amount), None)
        if match:
            pending.remove(match)
        invoice.bank_review = {'payments': pending} if pending else None
    review = dict(invoice.return_review or {})
    tasks = set(review.get('tasks', []))
    if invoice.is_outgoing or method == 'direct_debit' or (method == 'other' and invoice.payment_method == 'direct_debit'):
        tasks.add('clarify')
    else:
        tasks.add('account')
    if invoice.is_outgoing:
        review['pause_until'] = (budget_year.today() + timedelta(days=7)).isoformat()
        review['fee'] = str(pending_fee(db, invoice) + Decimal(fee.get('fee', '0')))
        for key in ('decision', 'passed', 'delivery', 'replacement_id', 'replacement_number'):
            review.pop(key, None)
        if Decimal(review['fee']):
            tasks.add('fee')
    review.update(tasks=sorted(tasks), pending=True, day=day.isoformat())
    invoice.return_review = review
    open_amount = balance(db, invoice).outstanding
    details = dict(method=method, bank=bank, outstanding=str(open_amount),
                   restored_discount=str(value.discount if order.undo_discount else 0), **fee)
    event = record_settlement(db, invoice, actor, 'return', part.amount, day, evidence,
                              reverses=payment_id, details=details)
    record_invoice_change(db, invoice, actor, 'payment.returned', comment=evidence, correction={
        **details, 'id':event.id, 'payment_id':payment_id, 'amount':str(part.amount), 'booking_date':day.isoformat()})
    return dict(id=invoice.id, number=invoice.invoice_number, outgoing=invoice.is_outgoing,
                amount=str(part.amount), outstanding=str(open_amount), payment_id=payment_id, return_id=event.id)


def apply_return(db, claims, actor, invoices, order, day, evidence, method, *, movement=None, linked=None):
    from api.budget_bookings import record_booking
    if day > budget_year.today():
        raise HTTPException(422, 'Der Buchungstag liegt in der Zukunft.')
    outgoing = invoices[order.parts[0].id].is_outgoing
    principal = sum(p.amount for p in order.parts)
    if any(invoices[p.id].is_outgoing != outgoing for p in order.parts):
        raise HTTPException(422, 'Bitte nur Zahlungen derselben Richtung auswählen.')
    if movement:
        expected = (-principal if outgoing else principal) - order.fee
        if (expected != movement.amount or outgoing != (movement.amount < 0)
                or (movement.original_amount and Decimal(movement.original_amount) != principal)
                or (movement.return_fee and Decimal(movement.return_fee) != order.fee)):
            raise HTTPException(422, 'Rückgabe, Zahlungsrichtung und Gebühr müssen zum Auszug passen.')
    if (order.pass_fee and (not order.fee or not outgoing)) or (order.fee_budget_id and not order.fee):
        raise HTTPException(422, 'Bitte die Bankgebühr prüfen.')
    fee = dict(fee=str(order.fee), pass_fee=order.pass_fee)
    targets = {}
    if order.fee_budget_id:
        booking = BookingCreate(request_id=uuid4(), kind='expense', amount=order.fee, booking_date=day,
            payment_method='other', counterparty='Bank', description='Bankgebühr zur Zahlungsrückgabe · ' +
            ', '.join(dict.fromkeys(invoices[p.id].invoice_number or p.id for p in order.parts))[:1800],
            reference=evidence[:200], authorization_reference=order.authorization_reference, confirmed=True)
        result = record_booking(db, claims, actor, order.fee_budget_id, booking)
        targets.update(budget_id=result.budget_id, booking_id=result.id)
        fee.update(targets)
    items = []
    for part in order.parts:
        key = (linked or {}).get((part.payment_id, part.id), part.payment_id)
        items.append(reopen(db, invoices[part.id], actor, part, key, day, evidence, method,
                            order, fee if not items else {}, bool(movement)))
    return {**targets, 'invoices':items, 'returned':True}


def suggest_returns(db, rows, catalog):
    """Suggest actual payments and explicitly link a selected payment in this very file."""
    from models.invoice import Invoice
    from core.bank_match import PREVIEW_OPTIONS
    cached = {}
    for row in rows:
        if not row['reversal'] or row['blocked']:
            continue
        options = []
        ids = {x['id'] for x in (row['targets'] or {}).get('invoices', [])}
        for key in sorted(ids):
            if key not in cached:
                cached[key] = payments(db, db.get(Invoice, key, options=PREVIEW_OPTIONS))
            options.extend(p for p in cached[key] if p['day'] <= row['day'].isoformat())
        for prior in rows:
            if (not prior.get('plan') or prior['account_key'] != row['account_key']
                    or prior['day'] > row['day'] or Decimal(prior['amount']) * Decimal(row['amount']) >= 0):
                continue
            if not any(p['id'] in ids for p in prior['plan']):
                continue
            for part in prior['plan']:
                bill = catalog[part['id']]
                if bill['supplier_credit']:
                    continue
                discount = next((o['deduction'] for o in bill['discounts'] if o['index'] == part['discount_index']), '0')
                options.append(dict(id=bill['id'], version=bill['version'], outgoing=bill['outgoing'],
                    number=bill['number'], party=bill['party'], payment_id='row:' + str(prior['position']),
                    day=prior['day'].isoformat(), amount=part['amount'], original=bill['original'],
                    outstanding=bill['outstanding'],
                    discount=discount))
        row['return_options'] = options
        row['reason'] = ('Ursprüngliche Zahlung prüfen' if options else 'Ursprüngliche Zahlung suchen')
