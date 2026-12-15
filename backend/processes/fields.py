"""Capture fields selectable in an administrator-signed process version."""
from typing import Literal

IncomingField = Literal['supplier_name', 'invoice_date', 'due_date', 'iban', 'payment_amount', 'notes']
OPTIONAL_FIELDS = {'supplier_name': 'Lieferant', 'invoice_date': 'Rechnungsdatum',
    'due_date': 'Fällig am', 'iban': 'IBAN', 'payment_amount': 'Zahlbetrag', 'notes': 'Interne Notiz'}
FIXED_FIELDS = {'invoice_number': 'Rechnungsnummer', 'description': 'Beschreibung',
    'amount': 'Bruttobetrag', 'currency': 'Währung', 'budget_id': 'Budget'}
DEFAULT_REQUIRED = ['supplier_name', 'invoice_date']
