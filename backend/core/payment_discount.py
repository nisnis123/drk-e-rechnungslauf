"""Cash discounts are confirmed by treasury, separately from the original bill."""
from datetime import date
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
    if value.tracked or not _eligible(invoice):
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


def book_discount(db, invoice, actor, value, index):
    from core.budget_monitoring import schedule
    from core.invoice_balance import adjust_budget, proportional, record_settlement
    option = next((item for item in payment_options(invoice, value) if item['index'] == index), None)
    if not option:
        raise HTTPException(422, 'Für diesen offenen Betrag ist die gewählte Skontostaffel nicht verfügbar.')
    if invoice.payment_date > date.fromisoformat(option['deadline']):
        raise HTTPException(422, 'Das Bezahldatum liegt nach der gewählten Skontofrist.')
    deduction = Decimal(option['deduction'])
    shares = proportional(deduction, amounts(invoice))
    if sum(shares.values()) != deduction:
        raise HTTPException(409, 'Skonto kann nicht vollständig auf die Budgets verteilt werden.')
    for key, share in sorted(shares.items()):
        adjust_budget(db, invoice, key, share, REASON)
    schedule(db, *shares, actor_id=actor)
    invoice.cash_paid_amount = Decimal(option['amount'])
    record_settlement(db, invoice, actor, 'discount', deduction, invoice.payment_date,
                      f"Skonto laut Zahlungsbedingungen ({option['percent'].replace('.', ',')} %).")
    record_settlement(db, invoice, actor, 'payment', invoice.cash_paid_amount, invoice.payment_date,
                      'Zahlung mit Skonto im Rechnungsprozess bestätigt.')
    return {**option, 'kind': 'discount', 'budget_shares': {str(k): str(v) for k, v in shares.items()}}


def after_discount(db, invoice):
    """Later credits can only free what remains reserved in each budget."""
    shares = amounts(invoice)
    if invoice.cash_paid_amount is not None:
        for key, delta in db.query(BudgetEntry.budget_id, BudgetEntry.incoming_delta).filter_by(
                invoice_id=invoice.id, reason=REASON):
            shares[key] += delta
    return shares
