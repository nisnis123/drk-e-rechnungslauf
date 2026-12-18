"""Conservative payment hints from invoice-level data; intake confirms the choice."""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from core.invoice_discounts import with_discounts


def has_discount(metadata, manual=None, percentage=None, payment_terms=None):
    """Include older BT-20 records and expired terms, independently of payment eligibility."""
    data = metadata if isinstance(metadata, dict) else {}
    if manual or data.get('skontostaffeln'):
        return True
    for rate in (percentage, data.get('skonto_prozent')):
        try:
            if rate is not None and 0 < Decimal(str(rate)) <= 100:
                return True
        except InvalidOperation:
            continue
    terms = data.get('zahlungsbedingung_text') or payment_terms
    return bool(terms and with_discounts({'zahlungsbedingung_text': terms}).get('skontostaffeln'))


def invoice_has_discount(invoice):
    data = invoice.document_data or {}
    return has_discount(data.get('metadata'), data.get('manual_discount'), invoice.discount_percentage,
                        invoice.payment_terms)


def restored_transfer(db, invoice):
    """Keep the former collection instruction visible until payment, including after approval."""
    from models.audit import AuditEvent
    if (invoice.payment_method != 'transfer' or invoice.is_outgoing or invoice.is_supplier_credit
            or invoice.is_self_billed or invoice.bank_review or invoice.return_review
            or invoice.payment_date or invoice.cash_paid_amount is not None):
        return None
    change = (db.query(AuditEvent.id, AuditEvent.action, AuditEvent.data['payment_method'].as_string().label('method'))
              .filter_by(entity_type='invoice', entity_id=str(invoice.id))
              .filter(AuditEvent.action.in_(('payment.method_migrated', 'payment.method_changed')))
              .order_by(AuditEvent.id.desc()).first())
    return change if change and change.method == 'transfer' else None


def direct_debit_hint(metadata):
    if has_discount(metadata):
        return None
    # UNCL4461 / BT-81: 49 direct debit, 59 SEPA direct debit.
    codes = metadata.get('zahlungsart_codes') or []
    if any(str(code).strip() in {'49', '59'} for code in codes):
        return 'Die XML nennt Lastschrift als Zahlungsart (Code 49/59).'
    parts = [metadata.get('zahlungsbedingung_text') or '']
    parts.extend(note.get('text', '') for note in metadata.get('rechnungstexte') or [] if isinstance(note, dict))
    for part in parts:
        if not isinstance(part, str):
            continue
        normalized = unicodedata.normalize('NFKC', part).casefold()
        # A mere mandate/creditor ID or an offer of payment options is not an
        # announcement. Negated sentences must never select direct debit.
        for sentence in re.split(r'[!?\n]|\.(?=\s|$)', normalized):
            if re.search(r'\b(?:nicht|kein\w*|ohne|no|not|never)\b', sentence):
                continue
            if (re.search(r'\b(?:wird|werden)\b.{0,220}\b(?:abgebucht|eingezogen)\b', sentence)
                    or re.search(r'\b(?:ziehen|buchen)\b.{0,180}\b(?:ein|ab)\b', sentence)
                    or re.search(r'\b(?:zahlung|zahlungsart|zahlweise)\s*:?\s*(?:per|durch|via)?\s*(?:sepa[ -]?)?lastschrift\b', sentence)
                    or re.search(r'\b(?:will be|shall be)\s+(?:collected|debited)\b', sentence)):
                return 'Die Zahlungsbedingungen kündigen einen automatischen Einzug an. Bitte am Original prüfen.'
    return None


def is_direct_debit(invoice):
    return not invoice.is_outgoing and invoice.payment_method == 'direct_debit'


def block_pending(invoice):
    from models.invoice import InvoiceStatus
    return is_direct_debit(invoice) and invoice.status == InvoiceStatus.REJECTED and not invoice.direct_debit_blocked_at


def collection_step(invoice, step):
    return is_direct_debit(invoice) and step is not None and step.step_id in {'MARK_AS_PAID', 'PAID'}
