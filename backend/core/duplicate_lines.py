"""Format-independent line evidence, with original decimal precision and repetition."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import re

from core.invoice_identity import normalized


def decimal_text(raw):
    try:
        value = Decimal(str(raw))
        if value.is_finite() and -100 <= value.as_tuple().exponent <= 100:
            text = format(value, 'f')
            return text.rstrip('0').rstrip('.') if '.' in text else text
    except InvalidOperation:
        pass
    return ''


def line_keys(metadata):
    keys = []
    for line in (metadata or {}).get('posten') or []:
        # Keep IDs comparable to older imports which only stored BT-153.
        label = ' '.join(re.findall(r'\w+', normalized(line.get('artikelname') or line.get('beschreibung'))))
        if not label:
            continue
        parts = [label, normalized(line.get('einheit')), normalized(line.get('steuerkategorie'))]
        parts += [decimal_text(line.get(k)) for k in ('menge', 'einzelpreis_netto',
                  'positions_gesamtpreis_netto', 'umsatzsteuersatz', 'rabatt_prozent')]
        # Short hints only, never proof of document identity or grounds to auto-merge.
        keys.append(sha256(label.encode()).hexdigest()[:16] + sha256(repr(parts).encode()).hexdigest()[:16])
    return sorted(keys)


def overlap(left, right, metadata=None):
    if not left or not right:
        return None
    labels = Counter(v[:16] for v in left) & Counter(v[:16] for v in right)
    exact = Counter(left) & Counter(right)
    counts = dict(common=sum(labels.values()), equal=sum(exact.values()), current=len(left), other=len(right))
    if metadata and counts['common'] > counts['equal']:
        changed = labels - Counter(k[:16] for k in exact.elements())
        names = []
        for line in metadata.get('posten') or []:
            keys = line_keys({'posten': [line]})
            if keys and keys[0][:16] in changed:
                name = str(line['beschreibung'])[:100]
                if name not in names:
                    names.append(name)
                if len(names) == 5:
                    break
        if names:
            counts['changed_labels'] = names
    return counts
