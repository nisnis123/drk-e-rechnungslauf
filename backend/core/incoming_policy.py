"""Server-side intake requirements, pinned to the signed invoice process."""
from fastapi import HTTPException
import re
from core.bank_validation import iban_error, normalize_iban
from models.process import ProcessHead, ProcessVersion
from processes.fields import FIXED_FIELDS, OPTIONAL_FIELDS
from processes.store import require_verified


def policy(db, invoice=None):
    current = db.get(ProcessHead, 1)
    version_id = getattr(invoice, 'process_version_id', None) or (current.active_id if current else None)
    if not version_id:
        raise HTTPException(409, 'Zuerst muss ein Admin den Rechnungsprozess einschließlich der Pflichtfelder signieren und aktivieren.')
    version = require_verified(db, db.get(ProcessVersion, version_id))
    required = list(FIXED_FIELDS) + version.document.get('incoming_required_fields', [])
    conditions = version.document.get('conditional_fields', [])
    if invoice and conditions:
        kind = 'self_billed' if invoice.is_self_billed else 'credit' if invoice.is_supplier_credit else 'invoice'
        for rule in conditions:
            if rule['kind'] in {'any', kind} and rule['payment_method'] in {'any', invoice.payment_method or 'transfer'}:
                required.extend(f for f in rule['fields'] if f not in required)
    return {'version_id': version.id, 'version_number': version.number,
        'required_fields': required,
        **({'conditional_fields': conditions, 'base_fields': list(FIXED_FIELDS) + version.document.get('incoming_required_fields', [])} if conditions else {}),
        'labels': {**FIXED_FIELDS, **OPTIONAL_FIELDS}}


def field_error(errors):
    raise HTTPException(422, {'message': 'Bitte die markierten Rechnungsangaben korrigieren.', 'field_errors': errors})


def validate_intake(db, invoice):
    if invoice.is_outgoing:
        return
    from core.payment_detection import is_direct_debit, invoice_has_discount
    if is_direct_debit(invoice) and invoice_has_discount(invoice):
        field_error({'payment_method': 'Bei Skonto ist nur Zahlung auf Rechnung möglich.'})
    requirements = policy(db, invoice)
    errors = {}
    for name in requirements['required_fields']:
        value = getattr(invoice, name, None)
        if value is None or (isinstance(value, str) and not value.strip()):
            errors[name] = f"{requirements['labels'][name]} ist ein Pflichtfeld. Bitte ergänzen."
    if invoice.iban and normalize_iban(invoice.iban):
        issue = iban_error(invoice.iban)
        if issue:
            errors['iban'] = issue['message']
        else:
            invoice.iban = normalize_iban(invoice.iban)
    elif invoice.iban:
        invoice.iban = None
        if 'iban' in requirements['required_fields']:
            errors['iban'] = 'IBAN ist ein Pflichtfeld. Bitte ergänzen.'
    if invoice.currency and not re.fullmatch(r'[A-Z]{3}', invoice.currency):
        errors['currency'] = 'Bitte die Währung als drei Großbuchstaben angeben, zum Beispiel EUR.'
    if errors:
        field_error(errors)


def submission_errors(exc):
    """Map Pydantic field errors without echoing input or exception context."""
    labels = {**FIXED_FIELDS, **OPTIONAL_FIELDS, 'review_reason': 'Grundlage der manuellen Prüfung'}
    errors = {}
    for item in exc.errors():
        if 'manual_discount' in item['loc']:
            errors['manual_discount'] = 'Bitte Skontosatz und Frist prüfen. Der Satz muss zwischen 0 und 100 % liegen und darf höchstens zwei Nachkommastellen haben.'
            continue
        name = str(item['loc'][-1]) if item['loc'] else 'invoice'
        label = labels.get(name, 'Rechnungsangabe')
        message = ('Bitte einen Betrag ab 0 mit höchstens zwei Nachkommastellen eingeben.' if name in {'amount', 'payment_amount'}
            else item['msg'].removeprefix('Value error, ') if name == 'iban' and item['type'] == 'value_error'
            else 'Bitte ein gültiges Datum eingeben.' if name in {'invoice_date', 'due_date'}
            else f'{label}: Bitte einen gültigen Wert im vorgesehenen Format eingeben.')
        errors[name] = message
    field_error(errors)
