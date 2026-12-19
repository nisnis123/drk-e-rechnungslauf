"""Derive the payable balance from preserved documents and separate payment evidence."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import aliased, load_only

from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from models.audit import BudgetEntry
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice, InvoiceStatus, PAID_INVOICE_STATUSES
from models.invoice_correction import InvoiceSettlement, OutgoingCredit
from models.mail_outbox import MailOutbox
from models.outgoing_cancellation import OutgoingCancellation
from models.workflows import Workflows

ZERO = Decimal(0)
CENT = Decimal('.01')
PAID = PAID_INVOICE_STATUSES
REMINDERS = {'REMINDER_1_SENT', 'REMINDER_2_SENT'}
QUEUED_REMINDERS = REMINDERS | {'RETURN_REMINDER'}


def today():
    from core import budget_year
    return budget_year.today()


def original_payable(invoice):
    return invoice.payment_amount if invoice.payment_amount is not None else (invoice.amount or ZERO)


@dataclass(frozen=True)
class Balance:
    original: Decimal
    credit: Decimal
    corrected: Decimal
    paid: Decimal
    offset_in: Decimal
    settled: Decimal
    cancelled: bool
    correction_pending: bool
    tracked: bool
    discount: Decimal = ZERO
    goodwill: Decimal = ZERO
    return_fee: Decimal = ZERO

    @property
    def reduction(self):
        return self.discount + self.goodwill

    @property
    def net(self):
        return self.corrected - self.paid - self.offset_in + self.settled

    @property
    def outstanding(self):
        return max(ZERO, self.net)

    @property
    def refundable(self):
        return max(ZERO, -self.net)

    def payload(self):
        return {key: str(getattr(self, key)) for key in (
            'original', 'credit', 'discount', 'goodwill', 'return_fee', 'corrected', 'paid', 'offset_in', 'settled', 'outstanding', 'refundable')
        } | {'cancelled': self.cancelled, 'correction_pending': self.correction_pending, 'tracked': self.tracked}

    def gross(self, original_gross):
        return max(ZERO, original_gross - self.credit)

    def current_amounts(self, invoice):
        return dict(gross=self.gross(invoice.amount), outstanding=self.outstanding, refundable=self.refundable) if self.tracked else None


def incoming_cases(db, invoice):
    return db.query(IncomingCancellation).filter_by(original_invoice_id=invoice.id)


def outgoing_credits(db, invoice):
    return db.query(OutgoingCredit).filter_by(invoice_id=invoice.id)


def refund_cases(db, invoice):
    refund = aliased(Invoice)
    return (outgoing_credits(db, invoice).join(refund, refund.id == OutgoingCredit.refund_invoice_id), refund)


def refund_amount(db, invoice, *, paid):
    query, refund = refund_cases(db, invoice)
    status = refund.status.in_(PAID) if paid else refund.status.notin_(PAID | {InvoiceStatus.REJECTED})
    return query.filter(OutgoingCredit.state == 'issued', status).with_entities(func.coalesce(func.sum(refund.amount), 0)).scalar()


def refund_review_pending(db, invoice):
    query, refund = refund_cases(db, invoice)
    return db.query(query.filter(OutgoingCredit.state == 'review', refund.status != InvoiceStatus.REJECTED).exists()).scalar()


def manual_refundable(db, invoice, value):
    reserved = refund_amount(db, invoice, paid=False) if invoice.is_outgoing and value.refundable else ZERO
    return max(ZERO, value.refundable - reserved)


def outgoing_gross():
    credits = select(func.coalesce(func.sum(OutgoingCredit.amount), 0)).where(
        OutgoingCredit.invoice_id == Invoice.id, OutgoingCredit.state == 'issued').scalar_subquery()
    cancelled = select(OutgoingCancellation.invoice_id).where(
        OutgoingCancellation.invoice_id == Invoice.id, OutgoingCancellation.mode == 'storno',
        OutgoingCancellation.completed_at.is_not(None), OutgoingCancellation.delivered_at.is_not(None)).exists()
    return case((cancelled, 0), else_=Invoice.amount - credits)


def has_balance_changes():
    return or_(
        Invoice.cash_paid_amount.is_not(None),
        Invoice.id.in_(select(IncomingCancellation.original_invoice_id).where(
            IncomingCancellation.original_invoice_id.is_not(None), IncomingCancellation.kind == 'partial')),
        Invoice.id.in_(select(OutgoingCredit.invoice_id).where(OutgoingCredit.state == 'issued')),
        Invoice.id.in_(select(OutgoingCancellation.invoice_id).where(OutgoingCancellation.delivered_at.is_not(None))),
    )


def has_partial_credit(db, invoice):
    query = (outgoing_credits(db, invoice).filter(OutgoingCredit.state.in_(['queued', 'issued'])) if invoice.is_outgoing
             else incoming_cases(db, invoice).filter_by(kind='partial'))
    return db.query(query.exists()).scalar()


def unreversed():
    """Keep the original evidence, excluding reversed entries from live totals."""
    reversal = aliased(InvoiceSettlement)
    return ~select(reversal.id).where(reversal.reverses_id == InvoiceSettlement.id).exists()


def balance(db, invoice):
    original = original_payable(invoice)
    paid = invoice.cash_paid_amount
    if paid is None:
        paid = original if invoice.status in PAID else ZERO
    cancelled = pending = False
    legacy_refund = ZERO
    if invoice.is_outgoing:
        storno = db.get(OutgoingCancellation, invoice.id, options=[load_only(
            OutgoingCancellation.completed_at, OutgoingCancellation.mode, OutgoingCancellation.delivered_at,
            OutgoingCancellation.mail_id)])
        cancelled = bool(storno and storno.completed_at and storno.mode == 'storno' and storno.delivered_at)
        credit, full_credit = outgoing_credits(db, invoice).filter_by(state='issued').with_entities(
            func.coalesce(func.sum(OutgoingCredit.amount), 0), func.max(case((OutgoingCredit.kind == 'storno', 1), else_=0))).one()
        cancelled = cancelled or bool(full_credit)
        pending = bool(storno and storno.completed_at and storno.mode == 'storno' and storno.mail_id and not storno.delivered_at)
        pending = pending or db.query(outgoing_credits(db, invoice).filter_by(state='queued').exists()).scalar()
    else:
        rows = incoming_cases(db, invoice).with_entities(IncomingCancellation.kind, IncomingCancellation.state, IncomingCancellation.amount).all()
        cancelled = any(kind == 'storno' for kind, _, _ in rows)
        credit = sum((amount for kind, _, amount in rows if kind == 'partial'), ZERO)
        legacy_refund = sum((amount for kind, state, amount in rows if kind == 'storno' and state == 'refunded'), ZERO)
    events = db.query(InvoiceSettlement)
    offset_in = events.filter_by(offset_invoice_id=invoice.id).with_entities(func.coalesce(func.sum(InvoiceSettlement.amount), 0)).scalar()
    settled = events.filter(InvoiceSettlement.invoice_id == invoice.id, InvoiceSettlement.kind.in_(['refund', 'offset'])).with_entities(
        func.coalesce(func.sum(InvoiceSettlement.amount), 0)).scalar() + legacy_refund
    if invoice.is_supplier_credit:
        # A supplier credit reduces the payable on the target and the receivable here.
        offset_in += settled
        settled = ZERO
    if invoice.is_outgoing and credit:
        settled += refund_amount(db, invoice, paid=True)
    if legacy_refund:
        # Older full-storno confirmations were explicitly recorded at gross.
        paid = max(paid, legacy_refund)
    reductions = {}
    if invoice.cash_paid_amount is not None:
        reductions = dict(events.filter(InvoiceSettlement.invoice_id == invoice.id, unreversed(),
            InvoiceSettlement.kind.in_(['discount', 'goodwill'])).with_entities(
            InvoiceSettlement.kind, func.sum(InvoiceSettlement.amount)).group_by(InvoiceSettlement.kind).all())
    discount, goodwill = reductions.get('discount', ZERO), reductions.get('goodwill', ZERO)
    review = (invoice.return_review or {}) if invoice.is_outgoing and invoice.cash_paid_amount is not None else {}
    return_fee = Decimal(review.get('charged', '0'))
    stopped = review.get('decision') in ('stop', 'replace')
    corrected = ZERO if cancelled else max(ZERO, original + return_fee - credit - discount - goodwill)
    if stopped:
        corrected = paid + offset_in - settled
    return Balance(original, invoice.amount if cancelled else credit, corrected, paid, offset_in, settled,
                   cancelled, pending, invoice.cash_paid_amount is not None or bool(credit or offset_in or settled or cancelled),
                   discount, goodwill, return_fee)


def adjust_budget(db, invoice, budget_id, amount, reason):
    from api.invoices import lock_budgets
    if not amount:
        return
    budgets = lock_budgets(db, budget_id)
    if not budgets or budgets[0].retention_purged_at:
        raise HTTPException(409, 'Das Budgetjournal für diese Korrektur ist nicht mehr verfügbar.')
    budget = budgets[0]
    if invoice.is_outgoing:
        budget.outgoing_amount = (budget.outgoing_amount or ZERO) - amount
    else:
        budget.remaining_amount += amount
    db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice.id,
                       incoming_delta=ZERO if invoice.is_outgoing else -amount,
                       outgoing_delta=-amount if invoice.is_outgoing else ZERO, reason=reason))
    db.flush()


def proportional(amount, available):
    """Split a cent amount proportionally and preserve the original caps."""
    total = sum(available.values(), ZERO)
    amount = min(max(amount, ZERO), total)
    if not amount:
        return {}
    result = {key: (amount * part / total).quantize(CENT, rounding=ROUND_DOWN) for key, part in available.items()}
    rest = amount - sum(result.values(), ZERO)
    for key in sorted(available, key=int):
        remainder = min(rest, available[key] - result[key])
        result[key] += remainder
        rest -= remainder
        if not rest:
            break
    return result


def release_incoming_credit(db, invoice, case, amount, reason):
    from api.invoices import lock_budgets
    assigned = {key: Decimal(value) for key, value in (case.budget_credit or {}).items()}
    released = {key: Decimal(value) for key, value in (case.budget_released or {}).items()}
    shares = proportional(amount, {key: value - released.get(key, ZERO) for key, value in assigned.items()})
    lock_budgets(db, *(int(key) for key in shares))
    for key, value in sorted(shares.items(), key=lambda pair: int(pair[0])):
        adjust_budget(db, invoice, int(key), value, reason)
        released[key] = released.get(key, ZERO) + value
    case.budget_released = {key: str(value) for key, value in released.items()}
    return sum(shares.values(), ZERO)


def has_pending_delivery(db, invoice, *, allow_queued_reminders=False):
    from core.failed_delivery import pending as delivery_failed
    if delivery_failed(invoice):
        return True
    pending = db.query(MailOutbox.id).filter(MailOutbox.invoice_id == invoice.id,
        MailOutbox.state.notin_(['sent', 'cancelled']))
    if invoice.is_outgoing and allow_queued_reminders:
        pending = pending.filter(or_(MailOutbox.state != 'queued', MailOutbox.purpose.is_(None),
                                    MailOutbox.purpose.notin_(QUEUED_REMINDERS)))
    return pending.first() is not None


def cancel_stale_reminders(db, invoice, *, queued_only=False):
    if not invoice.is_outgoing:
        return
    states = ['queued'] if queued_only else ['queued', 'sending', 'uncertain']
    mails = db.query(MailOutbox).filter(MailOutbox.invoice_id == invoice.id, MailOutbox.purpose.in_(QUEUED_REMINDERS),
        MailOutbox.state.in_(states)).with_for_update().all()
    if any(mail.state != 'queued' for mail in mails):
        raise HTTPException(409, 'Bitte zuerst den laufenden oder ungeklärten Mahnungsversand im Postausgang klären.')
    for mail in mails:
        mail.state = 'cancelled'
        if mail.purpose == 'RETURN_REMINDER':
            if (invoice.return_review or {}).get('delivery') == 'queued':
                invoice.return_review = dict(invoice.return_review, delivery='cancelled')
            continue
        step = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id=mail.purpose).first()
        if step:
            step.completed, step.completed_at, step.completed_by = False, None, None


def reminder_pause_until(invoice):
    from datetime import date
    until = (invoice.return_review or {}).get('pause_until')
    return date.fromisoformat(until) if until and today().isoformat() < until else None


def reminder_date(db, invoice):
    from datetime import timedelta
    from processes.rules import current_step
    if not invoice.process_version or invoice.process_version.document.get('policy_version') != 4:
        return None
    doc = invoice.process_version.document
    step = current_step(db, invoice.id)
    if step and step.step_id == 'REMINDER_1_SENT' and doc.get('first_reminder_days') is not None:
        if not invoice.due_date:
            raise HTTPException(409, 'Bitte zuerst die Fälligkeit der Rechnung klären.')
        return invoice.due_date.date() + timedelta(days=doc['first_reminder_days'])
    if step and step.step_id == 'REMINDER_2_SENT' and doc.get('second_reminder_days') is not None:
        from datetime import timezone
        from zoneinfo import ZoneInfo
        first = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='REMINDER_1_SENT', completed=True).first()
        if not first or not first.completed_at:
            raise HTTPException(409, 'Der Zeitpunkt der ersten Erinnerung fehlt.')
        return first.completed_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('Europe/Berlin')).date() + timedelta(days=doc['second_reminder_days'])
    return None


def reminder_balance(db, invoice, *, check_date=True):
    # The executor recalculates the balance after marking this step complete.
    # Only the pre-command check may consult the pending reminder's deadline.
    earliest = reminder_date(db, invoice) if check_date else None
    if earliest and today() < earliest:
        raise HTTPException(409, f'Erinnerung laut Prozess ab {earliest:%d.%m.%Y} möglich.')
    from core.receipt_waiver import pending
    if (invoice.return_review or {}).get('pending'):
        raise HTTPException(409, 'Bitte zuerst über die Rückbuchung entscheiden.')
    if until := reminder_pause_until(invoice):
        raise HTTPException(409, f'Zahlungsrückgabe · Mahnungen sind bis zum {until:%d.%m.%Y} pausiert.')
    if pending(invoice):
        raise HTTPException(409, 'Die Mahnung pausiert bis zur Entscheidung über den Restbetrag.')
    value = balance(db, invoice)
    if value.correction_pending:
        raise HTTPException(409, 'Bitte zuerst den Versand des Korrekturbelegs bestätigen.')
    if value.tracked and not value.outstanding:
        raise HTTPException(409, 'Zu dieser Rechnung ist kein Betrag mehr offen.')
    return value


def record_settlement(db, invoice, actor, kind, amount, booking_date, evidence, *, offset=None, reverses=None, details=None):
    event = InvoiceSettlement(invoice_id=invoice.id, invoice_number=invoice.invoice_number or invoice.id, kind=kind, amount=amount, booking_date=booking_date,
                              evidence=evidence, created_at=utcnow(), created_by=actor,
                              reverses_id=reverses, return_details=details)
    if offset:
        event.offset_invoice_id, event.offset_number = offset.id, offset.invoice_number
        if offset.cash_paid_amount is None:
            offset.cash_paid_amount = ZERO
    db.add(event)
    db.flush()
    return event


def apply_incoming_settlement(db, invoice, amount):
    from api.invoices import lock_budgets
    from core.budget_distribution import amounts
    lock_budgets(db, *amounts(invoice))
    for case in incoming_cases(db, invoice).order_by(IncomingCancellation.applied_at, IncomingCancellation.id):
        if not amount:
            break
        if case.kind == 'storno' and case.state == 'refund_pending' and not case.budget_credit:
            case.budget_credit = {str(key): str(value) for key, value in amounts(invoice).items()}
        if case.budget_credit:
            amount -= release_incoming_credit(db, invoice, case, amount, 'invoice.refund_received')


def finalize_legacy_payment(db, invoice, actor, payment_date=None, discount_index=None):
    from core.budget_year import confirm_payment
    if invoice.is_supplier_credit:
        raise HTTPException(409, 'Bitte den Eingang der Gutschrift mit Betrag und Buchungsart bestätigen.')
    value = balance(db, invoice)
    if value.correction_pending:
        raise HTTPException(409, 'Der Versand des Korrekturbelegs ist noch nicht bestätigt.')
    confirm_payment(db, invoice, actor, payment_date)
    if discount_index is not None:
        from core.payment_discount import book_discount
        return book_discount(db, invoice, actor, value, discount_index)
    if not value.tracked:
        return
    if value.outstanding:
        invoice.cash_paid_amount = value.paid + value.outstanding
        record_settlement(db, invoice, actor, 'payment', value.outstanding, invoice.payment_date, 'Zahlung im Rechnungsprozess bestätigt.')
    elif invoice.cash_paid_amount is None:
        invoice.cash_paid_amount = value.paid


def for_receiving_payment(db, invoice, actor, *, bank_statement=False):
    from core.customer_refunds import reference
    from workflows.approval_policy import payment_permission
    if reference(invoice):
        return False, 'Die Rückzahlung wird im Freigabe- und Auszahlungsprozess erfasst.'
    if invoice.is_outgoing:
        from core.outgoing_cancellation import confirmed_original
        if not confirmed_original(db, invoice):
            return False, 'Der Versand der Originalrechnung muss bestätigt sein.'
    # Settlement withdraws queued reminders under the invoice lock before recording payment.
    return payment_permission(db, invoice, actor, allow_queued_reminders=True, bank_statement=bank_statement)


def confirm_adjusted_closure(db, invoice, actor, booking_date, *, allow_refundable=False, receipt_reduction=None, bank_statement=False):
    from core.budget_year import confirm_payment
    value = balance(db, invoice)
    if invoice.is_archived or value.outstanding or (value.refundable and not allow_refundable) or not value.tracked:
        return
    allowed, _ = for_receiving_payment(db, invoice, actor, bank_statement=bank_statement)
    if not allowed:
        raise HTTPException(409, 'Die Freigaben für den Zahlungsabschluss sind nicht mehr aktuell.')
    confirm_payment(db, invoice, actor, booking_date)
    if invoice.cash_paid_amount is None:
        invoice.cash_paid_amount = value.paid
    if invoice.is_supplier_credit or bank_statement:
        step = db.query(Workflows).filter(Workflows.invoice_id == invoice.id, Workflows.step_id.in_(['MARK_AS_PAID', 'PAID'])).one()
        step.completed, step.completed_by, step.completed_at = True, actor, utcnow()
    invoice.is_archived = True
    invoice.status = InvoiceStatus.PAID
    if receipt_reduction:
        from core.payment_discount import reduce_income
        receipt_reduction['budget_shares'] = reduce_income(db, invoice, receipt_reduction['kind'], receipt_reduction)
    record_invoice_change(db, invoice, None if bank_statement else actor, 'invoice.balance_settled',
                          comment='Kontoauszug' if bank_statement else None, correction=receipt_reduction)
