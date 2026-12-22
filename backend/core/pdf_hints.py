"""Conservative suggestions from explicitly labelled, unambiguous text lines."""
from collections import defaultdict
from datetime import datetime
import re

LABELS = {
    'invoice_number': r'rechnung(?:s?[ -]?(?:nummer|nr\.?))|invoice (?:no\.?|number)',
    'supplier_name': r'lieferant|rechnungssteller|aussteller|supplier',
    'amount': r'bruttobetrag|gesamtbetrag(?: brutto)?|rechnungsbetrag|gesamt brutto',
    'invoice_date': r'rechnungsdatum|invoice date',
    'vat_id': r'ust[. -]*id(?:nr)?\.?|umsatzsteuer-id',
}
PATTERNS = {key: re.compile(r'(?:' + label + r')(?:\s*[:#]\s*|\s+)(.+)', re.I) for key, label in LABELS.items()}


def labeled_fields(text):
    found = defaultdict(set)
    for line in text.splitlines():
        if len(line) > 400:
            continue
        for key, pattern in PATTERNS.items():
            match = pattern.fullmatch(line.strip())
            if not match:
                continue
            value = match[1].strip()
            if key == 'invoice_number' and not re.fullmatch(r'[\w./-]{1,100}', value):
                continue
            if key == 'supplier_name' and (not 2 <= len(value) <= 255 or '@' in value or '   ' in value):
                continue
            if key == 'vat_id' and not re.fullmatch(r'[A-Z]{2}[0-9A-Z]{8,14}', value):
                continue
            if key == 'invoice_date':
                try:
                    value = datetime.strptime(value, '%d.%m.%Y' if '.' in value else '%Y-%m-%d').date().isoformat()
                except ValueError:
                    continue
            if key == 'amount':
                amount = re.fullmatch(r'(?:(?:EUR|€)\s*)?(\d{1,16}|\d{1,3}(?:\.\d{3}){1,5}),(\d\d)0*(?:\s*(?:EUR|€))?', value)
                if not amount:
                    continue
                if len(amount[1]) <= 3 and re.search(r',\d{3}(?!\d)', value):
                    continue  # A single separator followed by three digits can indicate thousands.
                if 'EUR' in value or '€' in value:
                    found['currency'].add('EUR')
                value = amount[1].replace('.', '') + '.' + amount[2]
            found[key].add(value)
    return {key: next(iter(values)) for key, values in found.items() if len(values) == 1}
