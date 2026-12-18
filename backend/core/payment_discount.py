"""Cash discounts are confirmed by treasury, separately from the original bill."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

from core.budget_distribution import amounts
from core.invoice_discounts import discount_amount, ManualDiscount, resolve_manual_terms, with_discounts
from models.audit import BudgetEntry


REASON = 'invoice.discount'


def _eligible(invoice):
    return (not invoice.is_outgoing and not invoice.is_supplier_credit and not invoice.is_self_billed
            and invoice.document_format == 'incoming' and invoice.invoice_date is not None)


def payment_options(invoice, value):
    if (value.tracked and not (invoice.return_review and not value.paid and value.outstanding == value.original
                               and not value.credit and not value.reduction and not value.offset_in and not value.settled)
            or not _eligible(invoice)):
        return []
    data = invoice.document_data or {}
    return _options(invoice, value.original, data.get('metadata') or {}, data.get('manual_discount'))


def _manual_options(invoice, original, manual):
    """Revalidate the complete reviewed schedule before exposing stable payment indices."""
    tiers = manual if isinstance(manual, list) else [manual]
    if not 1 <= len(tiers) <= 400:
        return []
    try:
        inputs = [ManualDiscount(percent=tier['percent'], **(
            {'days': tier['days']} if tier['mode'] == 'days' else {'deadline': tier['deadline']})) for tier in tiers]
        if resolve_manual_terms(inputs, invoice) != tiers or tiers[0]['original'] != f'{original:.2f}':
            return []
    except (TypeError, KeyError, ValueError, HTTPException):
        return []
    single = (inputs[0].percent, tiers[0]['days']) if len(tiers) == 1 else (None, None)
    if (invoice.discount_percentage, invoice.discount_days) != single:
        return []
    options = []
    for i, tier in enumerate(tiers):
        deduction = discount_amount(original, inputs[i].percent)
        options.append(dict(index=i, percent=tier['percent'], deadline=tier['deadline'],
                            amount=str(original - deduction), deduction=str(deduction), original=str(original)))
    return options


def _options(invoice, original, source, manual=None):
    if manual:
        return [] if source.get('zahlungsbedingung_text') else _manual_options(invoice, original, manual)
    # Recalculate from preserved BT-20 and BT-115. Never trust a submitted
    # amount or apply a second deduction to a manually reduced payable.
    if (not source.get('zahlungsbedingung_text') or source.get('waehrung') != invoice.currency
            or source.get('rechnungsdatum') != invoice.invoice_date.date().isoformat()):
        return []
    try:
        if (Decimal(str(source.get('zahlbetrag'))) != original
                or Decimal(str(source.get('gesamtbetrag_brutto'))) != invoice.amount):
            return []
    except InvalidOperation:
        return []
    metadata = with_discounts({**source, 'skontostaffeln': []})
    return [dict(index=i, percent=tier['prozent'], deadline=tier['frist'], amount=tier['zahlbetrag'],
                 deduction=tier['abzug'], original=str(original))
            for i, tier in enumerate(metadata['skontostaffeln'])
            if tier.get('frist') and tier.get('abzug') and Decimal(tier['zahlbetrag']) > 0
            and 0 < Decimal(tier['abzug']) <= invoice.amount]


def list_discount_deadlines(db, invoices):
    """Project only the required terms for the authorized page, without loading documents."""
    from core.invoice_balance import original_payable
    from core.invoice_overview import CLOSED
    from models.invoice import Invoice

    candidates = {row.id: row for row in invoices
                  if _eligible(row) and not row.is_archived and row.status not in CLOSED}
    if not candidates:
        return {}
    fields = ('zahlungsbedingung_text', 'rechnungsdatum', 'waehrung', 'dokumenttyp', 'zahlbetrag', 'gesamtbetrag_brutto')
    columns = [Invoice.document_data['metadata', key].as_string().label(key) for key in fields]
    columns.append(Invoice.document_data['manual_discount'].label('manual_discount'))
    result = {}
    for row in db.query(Invoice.id, *columns).filter(Invoice.id.in_(candidates)):
        invoice = candidates[row.id]
        options = _options(invoice, original_payable(invoice), row._mapping, row.manual_discount)
        result[row.id] = sorted(
            [dict(deadline=o['deadline'], percent=o['percent']) for o in options],
            key=lambda item: item['deadline'])
    return result


def book_discount(db, invoice, actor, value, index, *, bank_day=None):
    from core.budget_monitoring import schedule
    from core.invoice_balance import adjust_budget, proportional, record_settlement
    option = next((item for item in payment_options(invoice, value) if item['index'] == index), None)
    if not option:
        raise HTTPException(422, 'Für diesen offenen Betrag ist die gewählte Skontostaffel nicht verfügbar.')
    paid = bank_day or invoice.payment_date
    if paid > date.fromisoformat(option['deadline']):
        raise HTTPException(422, 'Das Bezahldatum liegt nach der gewählten Skontofrist.')
    deduction = Decimal(option['deduction'])
    shares = proportional(deduction, amounts(invoice))
    if sum(shares.values()) != deduction:
        raise HTTPException(409, 'Skonto kann nicht vollständig auf die Budgets verteilt werden.')
    for key, share in sorted(shares.items()):
        adjust_budget(db, invoice, key, share, REASON)
    schedule(db, *shares, actor_id=actor)
    invoice.cash_paid_amount = Decimal(option['amount'])
    record_settlement(db, invoice, actor, 'discount', deduction, paid,
                      f"Skonto laut Zahlungsbedingungen ({option['percent'].replace('.', ',')} %).")
    payment = record_settlement(db, invoice, actor, 'payment', invoice.cash_paid_amount, paid,
                                'Zahlung mit Skonto im Rechnungsprozess bestätigt.')
    if bank_day:
        option = {**option, 'payment_id': payment.id}
    return {**option, 'kind': 'discount', 'budget_shares': {str(k): str(v) for k, v in shares.items()}}


def after_discount(db, invoice):
    """Later credits can only free what remains reserved in each budget."""
    shares = amounts(invoice)
    if invoice.cash_paid_amount is not None:
        for key, delta in db.query(BudgetEntry.budget_id, BudgetEntry.incoming_delta).filter_by(
                invoice_id=invoice.id, reason=REASON):
            shares[key] += delta
    return shares


def _receipt_discount(invoice, value, last):
    from core.generated_invoices import require_validated_outgoing
    from core.invoice_document import rounded
    from core.outgoing_credit import original_document

    if not invoice.invoice_date or not invoice.discount_percentage:
        return None
    try:
        require_validated_outgoing(invoice)
        doc = original_document(invoice)
        if (doc.dokumenttyp != '380' or not doc.skonto_tage or not doc.skonto_prozent
                or doc.rechnungsdatum != invoice.invoice_date.date() or doc.waehrung != invoice.currency
                or doc.skonto_prozent != invoice.discount_percentage or doc.skonto_tage != invoice.discount_days
                or doc.gross != invoice.amount or doc.payable != value.original):
            return None
        deadline = doc.rechnungsdatum + timedelta(days=doc.skonto_tage)
    except (ValueError, OverflowError):
        return None
    deduction = rounded(doc.payable * doc.skonto_prozent / 100)
    if not 0 < deduction < min(value.original, invoice.amount) or deduction > value.outstanding:
        return None
    return dict(percent=str(doc.skonto_prozent), deadline=deadline.isoformat(), deduction=str(deduction),
                amount=str(value.outstanding - deduction), last_payment=last)


def receipt_options(db, invoice, value):
    """Offer terms and waiver authority independently, using verified cash and the invoice's signed process."""
    from sqlalchemy import func
    from models.invoice_correction import InvoiceSettlement
    from processes.store import invoice_version
    from processes.thresholds import DEFAULT_WAIVER_LIMIT

    if (not invoice.is_outgoing or not value.outstanding or value.cancelled or value.correction_pending
            or value.credit or value.offset_in or value.settled or value.reduction):
        return None, None
    last = None
    if value.paid:
        from core.invoice_balance import unreversed
        total, latest = db.query(func.sum(InvoiceSettlement.amount), func.max(InvoiceSettlement.booking_date)).filter_by(
            invoice_id=invoice.id, kind='payment').filter(unreversed()).one()
        if total != value.paid or not latest:
            return None, None
        last = latest.isoformat()
    waiver = None
    if invoice.currency == 'EUR':
        version, _ = invoice_version(db, invoice)
        waiver = dict(limit=version.document.get('waiver_limit_eur', DEFAULT_WAIVER_LIMIT), last_payment=last)
    return _receipt_discount(invoice, value, last), waiver


def receipt_decision(discount, waiver, deduction, day):
    if discount and deduction == Decimal(discount['deduction']) and day <= discount['deadline']:
        return 'discount'
    if waiver:
        return 'request_waiver' if deduction > Decimal(waiver['limit']) else 'goodwill'
    return None


def remainder_action(discount, waiver, value):
    """Only verified, already recorded cash can support a separate remainder action."""
    last = (discount or waiver or {}).get('last_payment')
    if last and value.paid > 0 and value.outstanding > 0:
        return receipt_decision(discount, waiver, value.outstanding, last)
    return None


def check_receipt_reduction(db, invoice, value, command):
    """Close the entire remaining balance once. Never infer a payment from a waiver."""
    discount, waiver = receipt_options(db, invoice, value)
    if not (discount or waiver) or command.confirm_overpayment or command.kind not in {'payment', 'remainder'}:
        raise HTTPException(422, 'Für diesen Vorgang ist kein Restbetragsausgleich möglich.')
    day = command.booking_date.isoformat()
    last = (discount or waiver)['last_payment']
    if command.kind == 'remainder':
        if not last or last != day or command.amount != value.outstanding:
            raise HTTPException(422, 'Der Restbetrag passt nicht zu den dokumentierten Zahlungseingängen.')
        deduction = value.outstanding
    else:
        deduction = value.outstanding - command.amount
        if deduction <= 0 or (last and day < last):
            raise HTTPException(422, 'Bitte den offenen Restbetrag und das Datum der letzten Zahlung prüfen.')
    decision = receipt_decision(discount, waiver, deduction, day)
    if decision == 'discount':
        if command.close_with != 'discount':
            raise HTTPException(422, 'Bitte für den fristgerechten Abzug Skonto wählen.')
        return discount
    if command.close_with not in {'goodwill', 'request_waiver'}:
        raise HTTPException(422, 'Betrag oder Buchungsdatum passt nicht zum vereinbarten Skonto.')
    if not decision:
        raise HTTPException(422, 'Der Restverzicht ist nur für EUR-Rechnungen möglich.')
    if decision == 'request_waiver' and command.close_with != decision:
        raise HTTPException(422, 'Der Restbetrag liegt über der Kassengrenze. Bitte die Leitung um Freigabe bitten.')
    if command.close_with != decision:
        raise HTTPException(422, 'Über diesen Restbetrag entscheidet die Kasse direkt.')
    if len(command.evidence.strip()) < 10:
        raise HTTPException(422, 'Bitte den Verzicht auf den Restbetrag mit mindestens 10 Zeichen begründen.')
    exact = discount and deduction == Decimal(discount['deduction'])
    return {**(discount if exact else {}), 'deduction': str(deduction), 'waiver_limit_eur': waiver['limit']}


def reduced_income_shares(invoice, deduction):
    """Allocate the net receivable with the same cent rounding as incoming cash."""
    from core.invoice_balance import proportional
    allocations = amounts(invoice)
    if not deduction:
        return allocations
    return proportional(invoice.amount - deduction, allocations)


def reduce_income(db, invoice, decision, option):
    # The closing step may have transferred the invoice to the payment year.
    from core.invoice_balance import adjust_budget
    deduction = Decimal(option['deduction'])
    net = reduced_income_shares(invoice, deduction)
    shares = {key: amount - net.get(key, 0) for key, amount in amounts(invoice).items()}
    if not invoice.is_archived or sum(shares.values()) != deduction:
        raise HTTPException(409, 'Die Rechnung konnte nicht vollständig ausgeglichen werden.')
    for key, share in sorted(shares.items()):
        adjust_budget(db, invoice, key, share, 'invoice.' + decision)
    return {str(key): str(amount) for key, amount in shares.items()}
