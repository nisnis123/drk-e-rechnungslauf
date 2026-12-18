"""Record actual cash independently from the outstanding approval work."""
from datetime import date, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from core import budget_monitoring, budget_year
from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.incoming_documents import require_intact_incoming
from core.invoice_balance import balance, confirm_adjusted_closure, for_receiving_payment, record_settlement
from core.invoice_duplicates import require_cleared
from core.payment_discount import book_discount, payment_options
from models.invoice import InvoiceStatus
from models.notifications import NotificationEvent
from models.user import User
from processes.store import invoice_version
from workflows.approval_policy import has_actor, modern, statement_conflict

WARNING_TITLE = 'Zahlung ohne vollständige Freigabe'


def applicable(db, invoice):
    from core.customer_refunds import reference
    return (not invoice.is_outgoing and not invoice.is_supplier_credit and not invoice.is_self_billed
            and not reference(invoice) and modern(db, invoice))


def board_addresses(db, invoice):
    budgets = [a.budget for a in invoice.budget_allocations] or [invoice.budget]
    return {u.email.strip().casefold() for budget in budgets if budget
            for u in budget_monitoring.board_users(db, budget) if u.email}


def waiting(db, invoice):
    return (any(s.step_id != 'MARK_AS_PAID' and not has_actor(s) for s in invoice.workflows)
            or budget_monitoring.pending(db, invoice))


def approval_day(db, invoice):
    """Bank files contain dates, so only later calendar days prove late approval."""
    times = [s.completed_at for s in invoice.workflows if s.step_id != 'MARK_AS_PAID' and s.completed_at]
    times.extend(r['approved_at'] for r in budget_monitoring.requirements(db, invoice) if r['approved_at'])
    return max((t.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('Europe/Berlin')).date() for t in times), default=None)


def observed_methods(db, invoice, transactions):
    """Keep the original bank evidence visible after review, including older imports without payment_id."""
    from models.audit import AuditEvent
    payments = [p for p in transactions if p.kind == 'payment' and p.invoice_id == invoice.id]
    if not payments:
        return {}
    observations = db.query(AuditEvent.data['correction']).filter_by(
        entity_type='invoice', entity_id=str(invoice.id), action='bank_import.observed').order_by(AuditEvent.id)
    methods = {}
    for (info,) in observations:
        key = info.get('payment_id')
        if not key:
            # Transactions arrive newest first. Match each legacy posting only once.
            key = next((p.id for p in reversed(payments) if p.id not in methods and
                        p.booking_date.isoformat() == info['day'] and p.created_by == info['importer']
                        and p.amount == Decimal(info['amount'])), None)
        if key:
            methods[key] = info['method']
    return methods


def admission(db, invoice, actor, *, recorded=False):
    """Only unfinished approvals may be outstanding. Never bypass document checks."""
    if not applicable(db, invoice):
        return (*for_receiving_payment(db, invoice, actor), False)
    try:
        invoice_version(db, invoice)
        require_intact_incoming(invoice)
    except (HTTPException, ValueError) as exc:
        return False, exc.detail if isinstance(exc, HTTPException) else str(exc), False
    if (not invoice.budget_id or invoice.is_archived or invoice.status in
            {InvoiceStatus.REJECTED, InvoiceStatus.PAID, InvoiceStatus.ARCHIVED, InvoiceStatus.OUT_PROCESS_CLOSED}
            or not any(s.step_id == 'MARK_AS_PAID' and not s.completed for s in invoice.workflows)):
        return False, 'Kein offener Zahlungsprozess.', False
    if statement_conflict(invoice, invoice.workflows, actor, recorded=recorded):
        return False, 'Eine andere Person aus der Kasse muss den Kontoauszug bestätigen.', False
    if waiting(db, invoice):
        return True, '', True
    return (*for_receiving_payment(db, invoice, actor, bank_statement=True), False)


def close(db, invoice, actor, day):
    if not balance(db, invoice).outstanding:
        confirm_adjusted_closure(db, invoice, actor, day, bank_statement=True)
        if not invoice.is_archived:
            raise HTTPException(409, 'Zahlungsabschluss nicht möglich.')


def post(db, claims, invoice, part, movement, evidence):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    allowed, reason, early = admission(db, invoice, actor)
    if not allowed:
        raise HTTPException(409, reason)
    require_cleared(db, claims, invoice)
    value = balance(db, invoice)
    if (value.correction_pending or part.amount > value.outstanding or
            (invoice.invoice_date and movement.day < invoice.invoice_date.date())):
        raise HTTPException(409, 'Betrag, Beleg oder Buchungstag hat sich geändert.')
    if movement.day.year != budget_year.today().year and (early or part.mode == 'partial'):
        raise HTTPException(409, 'Nur eine abschließende Zahlung ist im Vorjahr zulässig.')
    if invoice.bank_review and not early:
        raise HTTPException(409, 'Zuerst den bereits erfassten Kontoauszug am Beleg bestätigen.')
    approved = None if early else approval_day(db, invoice)
    late = bool(approved and approved > movement.day)
    if part.mode == 'discount':
        option = next((o for o in payment_options(invoice, value) if o['index'] == part.discount_index), None)
        if not option or Decimal(option['amount']) != part.amount:
            raise HTTPException(409, 'Skontobetrag stimmt nicht mehr.')
        discount = book_discount(db, invoice, actor, value, part.discount_index, bank_day=movement.day)
    else:
        expected = 'payment' if part.amount == value.outstanding else 'partial'
        if part.mode != expected:
            raise HTTPException(409, 'Restbetrag geändert. Zuordnung erneut prüfen.')
        invoice.cash_paid_amount = value.paid + part.amount
        payment = record_settlement(db, invoice, actor, 'payment', part.amount, movement.day, evidence)
    method = movement.method
    info = dict(day=movement.day.isoformat(), amount=str(part.amount), method=method, importer=actor,
                early=early, approved_after_payment=late, statement_closure=bool(invoice.process_version.document.get('bank_statement_closure')))
    if (early or late) and method != 'direct_debit':
        addresses = board_addresses(db, invoice)
        if not addresses:
            raise HTTPException(409, 'Zuständige Empfänger im obersten Gremium fehlen. Bitte die Zuständigkeit einrichten.')
        label = 'Überweisung' if method == 'transfer' else 'Kontobelastung mit ungeklärter Zahlungsart'
        note = f'Freigabe nachgeholt am {approved:%d.%m.%Y}.' if late else 'Bitte den Vorgang nachprüfen.'
        for email in sorted(addresses):
            db.add(NotificationEvent(recipient=email, kind='bank_warning', invoice_id=invoice.id,
                detail=f'{label} über {part.amount:.2f} EUR am {movement.day:%d.%m.%Y} vor vollständiger Freigabe erfasst. {note}',
                created_at=utcnow()))
    if early:
        info['payment_id'] = discount['payment_id'] if part.mode == 'discount' else payment.id
        invoice.bank_review = {'payments': (invoice.bank_review or {}).get('payments', []) + [info]}
    else:
        close(db, invoice, actor, movement.day)
    record_invoice_change(db, invoice, actor, 'bank_import.observed' if early else 'bank_import.settled',
        comment=evidence + (' · Nachprüfung offen' if early else ''), correction=info)


def needs_verifier(invoice):
    return any(statement_conflict(invoice, invoice.workflows, p['importer'], recorded=True)
               for p in invoice.bank_review['payments'])


def finish(db, invoice, claims, *, verifier=None):
    """Run after the last approval, or on independent verification by treasury."""
    if not invoice.bank_review:
        return False
    db.flush()
    # Budget approval can insert an independent leadership step in this transaction.
    db.expire(invoice, ['workflows'])
    payments = invoice.bank_review['payments']
    actor = verifier or payments[-1]['importer']
    if not verifier and needs_verifier(invoice):
        return False
    allowed, reason, early = admission(db, invoice, actor, recorded=verifier is None)
    if not allowed or early:
        if verifier:
            raise HTTPException(409, reason or 'Die Nachprüfung ist noch offen.')
        return False
    require_cleared(db, claims, invoice)
    day = max(date.fromisoformat(p['day']) for p in payments)
    close(db, invoice, actor, day)
    invoice.bank_review = None
    record_invoice_change(db, invoice, verifier, 'bank_import.reviewed',
        comment='Kontoauszug · Nachprüfung abgeschlossen', correction={'payments': payments})
    return True


def reconcile(db):
    """Catch up pre-switch reviews after the worker has reconciled leadership requirements."""
    from models.invoice import Invoice
    from models.invoice_correction import InvoiceSettlement
    from core.invoice_balance import unreversed
    from core.operations import emit
    candidates = db.query(Invoice).filter(
        Invoice.is_archived.is_(False), Invoice.is_outgoing.is_(False),
        Invoice.status == InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER,
        Invoice.bank_review['payments'][0]['early'].as_boolean().is_(True)
    ).order_by(Invoice.id).with_for_update(skip_locked=True)
    completed = 0
    for invoice in candidates:
        if (not invoice.process_version or 'bank_statement_closure' in invoice.process_version.document
                or waiting(db, invoice)):
            continue
        payments = db.query(InvoiceSettlement).filter_by(invoice_id=invoice.id, kind='payment').filter(unreversed()).all()
        if not payments or len(observed_methods(db, invoice, payments)) != len(payments):
            continue
        try:
            with db.begin_nested():
                if finish(db, invoice, None):
                    completed += 1
        except HTTPException as exc:
            emit('bank_import.review', state='skipped', status=exc.status_code)
    return completed
