"""Supplier-scoped incoming numbers; outgoing numbers stay permanently unique."""
import hashlib
import json
import unicodedata

from fastapi import HTTPException


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', str(value or '')).split()).casefold()


def match_number(value):
    number = ''.join(normalized(value).split())
    return hashlib.sha256(number.encode()).hexdigest() if number else None


def digest(blob):
    return hashlib.sha256(blob).hexdigest() if blob else None


def number_identity(*, invoice_number, is_outgoing, status=None, supplier_name=None,
                    vat_id=None, tax_number=None, supplier_address=None,
                    supplier_zip_code=None, supplier_city=None, supplier_country=None):
    number = str(invoice_number or '').strip()
    if not number:
        return None
    if is_outgoing:
        identity = ['outgoing', number]
    else:
        if getattr(status, 'value', status) in {'rejected', 'REJECTED'}:
            return None
        # Fiscal identifiers survive spelling/address changes. Without one, use
        # the reviewed supplier name and address, never the selected budget.
        if normalized(vat_id):
            supplier = ['vat', ''.join(normalized(vat_id).split())]
        elif normalized(tax_number):
            supplier = ['tax', ''.join(normalized(tax_number).split())]
        else:
            supplier = ['supplier', *map(normalized, [supplier_name, supplier_address,
                        supplier_zip_code, supplier_city, supplier_country])]
        identity = ['incoming', supplier, number]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


IDENTITY_FIELDS = ('invoice_number', 'is_outgoing', 'status', 'supplier_name', 'vat_id',
                   'tax_number', 'supplier_address', 'supplier_zip_code', 'supplier_city', 'supplier_country')


def set_number_identity(mapper, connection, invoice):
    # All ORM writers, including rejection/cancellation, maintain the same key.
    # The unique database index also protects imports into different budgets.
    invoice.number_identity = number_identity(**{key: getattr(invoice, key) for key in IDENTITY_FIELDS})
    if not invoice.is_outgoing:
        from sqlalchemy import inspect
        state = inspect(invoice)
        invoice.match_number = match_number(invoice.invoice_number)
        for field, column in (('file_blob', 'match_file'), ('xml_blob', 'match_xml')):
            if state.pending or state.attrs[field].history.has_changes():
                setattr(invoice, column, digest(getattr(invoice, field)))


def number_conflict(error):
    constraint = getattr(getattr(error.orig, 'diag', None), 'constraint_name', None)
    return constraint == 'ix_invoices_number_identity' or any(
        marker in str(error.orig) for marker in ('ix_invoices_number_identity', 'invoices.number_identity'))


def incoming_conflict(error):
    if number_conflict(error):
        return HTTPException(409, 'Eine Eingangsrechnung mit dieser Rechnungsnummer ist für diesen Lieferanten bereits erfasst. '
                             'Bitte den bestehenden Vorgang verwenden. Nach dem Zurückziehen oder Ablehnen ist eine neue Erfassung möglich.')
    return HTTPException(409, 'Die Rechnung oder ihre Zuordnung wurde inzwischen geändert. Bitte neu laden und erneut versuchen.')
