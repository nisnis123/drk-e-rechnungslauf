"""Suggest invoice links. All monetary decisions are checked again under lock."""
import re
from collections import Counter, defaultdict
from decimal import Decimal
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import defer

from core import budget_year
from core.bank_statement import compact, digest
from core.bank_validation import normalize_iban, iban_error
from core.invoice_balance import balance
from core.bank_review import admission, applicable, approval_day
from core.invoice_duplicates import require_cleared
from core.invoice_overview import CLOSED
from core.payment_discount import payment_options, receipt_options
from models.bank_import import ImportedMovement
from models.budget_booking import BudgetBooking
from models.invoice import Invoice
from models.invoice_correction import InvoiceSettlement


PREVIEW_OPTIONS = (defer(Invoice.file_blob), defer(Invoice.xml_blob))


def is_donation(movement, row, budget):
    """Treat the purpose as a whole. A donor name or a donation receipt is not enough."""
    if (not budget or row['blocked'] or row['possible'] or row['exact'] or row['suggested']
            or movement.amount <= 0 or movement.batch
            or (movement.method != 'transfer' and not movement.method_unspecified)
            or not budget.start_date.date() <= movement.day <= budget.end_date.date()):
        return False
    words = [compact(w) for w in re.findall(r'[^\W_]+', movement.purpose)]
    if any(w.startswith(('ruckzahl', 'rueckzahl', 'ruckgab', 'rueckgab', 'erstatt', 'storno',
                         'ruckerstatt', 'rueckerstatt', 'retour', 'mitgliedsbeitrag', 'kostenersatz', 'ratenzahl',
                         'rechnung', 'sammeluberweis', 'sammelueberweis', 'spendenruck', 'spendenrueck'))
           or w in {'kein', 'keine', 'keinen', 'keinerlei', 'nicht', 'ohne', 'beitrag', 'beitrage',
                    'gebuhr', 'gebuehr', 'gebuehren', 'gebuhren', 're', 'rg', 'invoice', 'refunded', 'refund'}
           for w in words):
        return False
    donation = (r'(?:geld|privat|zweck|weihnachts|geburtstags|jubilaums|einmal|dauer|trauer|'
                r'forder|jahres|monats|firmen|sammel)?spenden?|spenden(?:betrag|zahlung)|donations?')
    return (any(re.fullmatch(donation, w) for w in words)
            or ('freiwillige', 'zuwendung') in zip(words, words[1:]))


def near(a, b):
    """One substitution, insertion, deletion or adjacent transposition."""
    if abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 6:
        return False
    if len(a) < len(b):
        a, b = b, a
    for i, char in enumerate(a):
        if i >= len(b) or char != b[i]:
            if len(a) > len(b):
                return a[i+1:] == b[i:]
            return a[i+1:] == b[i+1:] or (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:])
    return False


def references(m):
    # Compare complete tokens, never just a numeric substring of a longer ID.
    result = set()
    for part in (m.purpose, m.reference):
        tokens = [compact(v) for v in re.findall(r'[^\W_]+', part)]
        for index in range(len(tokens)):
            value = ''
            for word in tokens[index:index+10]:
                value += word
                if len(value) > 100:
                    break
                if len(value) >= 6 or (len(value) >= 3 and any(c.isdigit() for c in value)):
                    result.add(value)
    return result


def same_direction(invoice, m):
    return bool(invoice.is_outgoing or invoice.is_supplier_credit) == (m.amount > 0)


def party(invoice):
    return (invoice.customer_name if invoice.is_outgoing else invoice.supplier_name) or ''


def check_party(invoice, m):
    name = compact(party(invoice))
    sender = compact(m.party)
    # The IBAN printed on an outgoing invoice belongs to the association.
    iban = normalize_iban(invoice.iban) if not invoice.is_outgoing else ''
    known = bool(iban and not iban_error(iban) and iban != m.account)
    same = bool(name and name == sender)
    same_account = known and iban == m.other
    conflict = bool(known and m.other and iban != m.other)
    return same, same_account, conflict


def details(db, claims, actor, invoice):
    blocked = ''
    early = False
    discounts = []
    value = balance(db, invoice)
    if invoice.status in CLOSED or invoice.is_archived or not value.outstanding:
        blocked = 'Bereits abgeschlossen oder kein offener Betrag.'
    elif (invoice.currency or 'EUR') != 'EUR':
        blocked = 'Abweichende Währung.'
    elif value.correction_pending:
        blocked = 'Korrekturversand ausstehend.'
    else:
        try:
            allowed, reason, early = admission(db, invoice, actor)
            if not allowed:
                blocked = reason or 'Freigabe fehlt.'
            else:
                require_cleared(db, claims, invoice)
                if invoice.is_outgoing:
                    option, _ = receipt_options(db, invoice, value)
                    if option:
                        discounts = [dict(option, index=0)]
                else:
                    discounts = payment_options(invoice, value)
        except HTTPException as exc:
            blocked = str(exc.detail)
    approved = approval_day(db, invoice) if not blocked and not early and applicable(db, invoice) else None
    return dict(id=invoice.id, version=invoice.version, number=invoice.invoice_number or '',
                approved=approved.isoformat() if approved else None,
                party=party(invoice), outgoing=invoice.is_outgoing, supplier_credit=invoice.is_supplier_credit,
                reduction=invoice.expense_reduction if invoice.cash_paid_amount is not None else None,
                issued=invoice.invoice_date.date().isoformat() if invoice.invoice_date else None,
                description=(invoice.description or '')[:180], outstanding=str(value.outstanding), original=str(value.original),
                blocked=blocked, early=early, discounts=discounts)


def previous_payments(db, days):
    seen = set()
    for day, kind, amount in db.query(BudgetBooking.booking_date, BudgetBooking.kind, BudgetBooking.amount).filter(
            BudgetBooking.booking_date.in_(days), BudgetBooking.reversal_of_id.is_(None)):
        seen.add((day, amount if kind == 'income' else -amount))
    for day, amount, outgoing, credit in db.query(InvoiceSettlement.booking_date, InvoiceSettlement.amount,
            Invoice.is_outgoing, Invoice.is_supplier_credit).join(Invoice, Invoice.id == InvoiceSettlement.invoice_id).filter(
            InvoiceSettlement.booking_date.in_(days), InvoiceSettlement.kind == 'payment'):
        seen.add((day, amount if outgoing or credit else -amount))
    for day, gross, payable, outgoing, credit in db.query(Invoice.payment_date, Invoice.amount, Invoice.payment_amount,
            Invoice.is_outgoing, Invoice.is_supplier_credit).filter(Invoice.payment_date.in_(days)):
        amount = payable if payable is not None else gross
        if amount:
            seen.add((day, amount if outgoing or credit else -amount))
    return seen


def find_imports(db, movements, sources):
    filters = [ImportedMovement.source.in_(sources), ImportedMovement.scope.in_([m.scope for m in movements])]
    keys = {m.stable for m in movements if m.stable}
    parents = {m.parent_key for m in movements if m.parent_key}
    if keys or parents:
        filters.append(ImportedMovement.bank_key.in_(keys | parents))
    if keys:
        filters.append(ImportedMovement.targets['parent_key'].as_string().in_(keys))
    return db.query(ImportedMovement).filter(or_(*filters)).all()


def duplicate(m, source, imports):
    stable = m.stable
    for old in imports:
        # A statement can report the same entry once aggregated and once itemised.
        if (old.source == source or (stable and stable in (old.bank_key, old.targets.get('parent_key')))
                or (m.parent_key and old.bank_key == m.parent_key)):
            return old
    return None


def automatic_parts(bills, day, amount):
    """Select a unique allocation. Ambiguous discount combinations require review."""
    options = {Decimal(0): []}
    for bill in bills:
        left = Decimal(bill['outstanding'])
        prices = {left: None}
        for option in bill['discounts']:
            if option['deadline'] >= day and (not option.get('last_payment') or option['last_payment'] <= day):
                prices.setdefault(Decimal(option['amount']), option['index'])
        if len(bills) == 1 and amount < left and amount not in prices:
            prices[amount] = None
        sums = {}
        if len(options) * len(prices) > 4096:
            return None
        for subtotal, parts in options.items():
            for value, tier in prices.items():
                total = subtotal + value
                if total > amount or value <= 0:
                    continue
                mode = 'discount' if tier is not None else 'partial' if value < left else 'payment'
                allocation = dict(id=bill['id'], version=bill['version'], amount=f'{value:.2f}',
                                  mode=mode, discount_index=tier)
                sums[total] = None if total in sums or parts is None else parts + [allocation]
        options = sums
    return options.get(amount)


def prepare_choices(rows, catalog, shared):
    repeated = defaultdict(list)
    for row in rows:
        if not row.pop('clear', False):
            continue
        ids = row['suggested']
        if any(shared[k] > 1 for k in ids):
            row.update(auto=False, reason='Mehrere Zahlungen zu einer Rechnung')
            if len(ids) == 1:
                repeated[ids[0]].append(row)
            continue
        parts = automatic_parts([catalog[k] for k in ids], row['day'].isoformat(), abs(Decimal(row['amount'])))
        if not parts:
            continue
        reason = ('Sammelzahlung · Summe stimmt' if len(parts) > 1 else 'Teilzahlung · Rest bleibt offen'
                  if parts[0]['mode'] == 'partial' else 'Nummer und Betrag passen')
        if any(p['mode'] == 'discount' for p in parts):
            reason = 'Skonto innerhalb der Frist berücksichtigt'
        row.update(auto=True, plan=parts, reason=reason)
    for key, payments in repeated.items():
        bill = catalog[key]
        left = Decimal(bill['outstanding'])
        if (len(payments) != shared[key] or len({r['account_key'] for r in payments}) != 1
                or sum(abs(Decimal(r['amount'])) for r in payments) > left):
            continue
        for row in sorted(payments, key=lambda r: (r['day'], r['position'])):
            amount = abs(Decimal(row['amount']))
            left -= amount
            mode = 'partial' if left else 'payment'
            row.update(auto=True, reason='Rate · Rest bleibt offen' if left else 'Letzte Rate · ausgeglichen',
                       plan=[dict(id=key, version=bill['version'], amount=f'{amount:.2f}',
                                  mode=mode, discount_index=None)])


def propose(db, actor, claims, rows, file_hash):
    sources = [digest(file_hash, i) for i in range(len(rows))]
    imports = find_imports(db, rows, sources)
    previous = previous_payments(db, {m.day for m in rows if m.day})
    scopes = Counter(m.scope for m in rows if m.status == 'booked')
    bank_keys = Counter(m.stable for m in rows if m.stable and m.status == 'booked')
    parents = {m.parent_key for m in rows if m.parent_key and m.status == 'booked'}
    index = defaultdict(list)
    candidates = []
    for item in db.query(Invoice.id, Invoice.invoice_number, Invoice.is_outgoing, Invoice.is_supplier_credit,
            Invoice.iban, Invoice.supplier_name, Invoice.customer_name, Invoice.status, Invoice.is_archived,
            Invoice.amount, Invoice.payment_amount).order_by(Invoice.id):
        number = compact(item.invoice_number or '')
        if len(number) >= 3:
            index[number].append(item)
        if not item.is_archived and item.status not in CLOSED:
            candidates.append((item, number))
    prepared, catalog, shared = [], {}, Counter()

    def fetch(item):
        if item.id not in catalog:
            catalog[item.id] = details(db, claims, actor, db.get(Invoice, item.id, options=PREVIEW_OPTIONS))
        return catalog[item.id]

    for pos, m in enumerate(rows):
        source = sources[pos]
        old = duplicate(m, source, imports)
        blocked = m.blocked(budget_year.today(), allow_return=True) or ('Bereits importiert' if old else '')
        if not blocked and m.stable and (bank_keys[m.stable] > 1 or m.stable in parents):
            blocked = 'Bankreferenz mehrfach im Auszug'
        signature, scope = m.signature, m.scope
        identical = next((x for x in imports if x.signature == signature), None)
        possible = scopes[scope] > 1 or any(x.scope == scope for x in imports) or (m.day, m.amount) in previous
        row = dict(position=pos, day=m.day or '', value_day=m.value_day, amount=str(m.amount), currency=m.currency,
            account='•••• ' + m.account[-4:], account_key=digest(m.account), party=m.party, purpose=m.purpose,
            other='•••• ' + m.other[-4:] if m.other else '', method=m.method, reference=m.reference,
            status=m.status, blocked=blocked, possible=possible, suggested=[], exact=False, auto=False, reversal=m.returned,
            reason='', targets=(old or identical).targets if old or identical else None, source=source)
        prepared.append(row)
        if m.returned and not blocked:
            row.update(original_amount=m.original_amount, return_fee=m.return_fee)
            original = [item for key in sorted(references(m)) for item in index.get(key, [])
                        if not same_direction(item, m)]
            if original and not old:
                row['targets'] = dict(invoices=[dict(id=i.id, number=i.invoice_number, outgoing=i.is_outgoing)
                                                for i in original[:12]])
            continue
        if blocked:
            continue
        tokens = references(m)
        referenced = [item for key in sorted(tokens) for item in index.get(key, [])]
        matches = [item for item in referenced if same_direction(item, m)]
        if not matches and any(len(compact(item.invoice_number)) >= 5 for item in referenced):
            row.update(blocked='Abweichende Zahlungsrichtung · Rückzahlung am Beleg prüfen', reversal=True,
                       targets=dict(invoices=[dict(id=i.id, outgoing=i.is_outgoing) for i in referenced[:24]]))
            continue
        row['exact'] = bool(matches)
        if not matches:
            fuzzy = []
            name = compact(m.party)
            for item, number in candidates:
                if not same_direction(item, m):
                    continue
                same, known, _ = check_party(item, m)
                amount = (item.payment_amount or item.amount) == abs(m.amount)
                similar = (amount and name and SequenceMatcher(None, name[:200], compact(party(item))).ratio() >= .78)
                typo = (same or known or amount) and any(near(number, t) for t in tokens)
                if typo or known or same or similar:
                    fuzzy.append((int(typo)*8 + int(known)*4 + int(same)*2 + int(amount), item, typo))
            fuzzy.sort(key=lambda t: -t[0])
            matches = [f[1] for f in fuzzy[:4]]
            shared.update(item.id for _, item, typo in fuzzy[:4] if typo)
            if matches:
                row['reason'] = ('Möglicher Tippfehler in der Nummer' if fuzzy[0][2]
                                 else 'Gegenpartei ähnlich · Nummer fehlt oder weicht ab')
        else:
            shared.update(item.id for item in matches)
        hit_ids = [item.id for item in matches[:24]]
        for item in matches[:24]:
            fetch(item)
        row['suggested'] = hit_ids
        if not matches:
            row['reason'] = 'Keine passende Rechnung'
        elif len(matches) > 1:
            same_total = sum(Decimal(catalog[k]['outstanding']) for k in hit_ids) == abs(m.amount)
            row['reason'] = 'Sammelzahlung prüfen' if same_total and row['exact'] else 'Mehrere mögliche Rechnungen'
        else:
            item = matches[0]
            info = catalog[item.id]
            same, known, conflict = check_party(item, m)
            diff = abs(m.amount) - Decimal(info['outstanding'])
            if info['blocked']:
                row['reason'] = info['blocked']
            elif info['issued'] and info['issued'] > m.day.isoformat():
                row['reason'] = 'Zahlung vor Rechnungsdatum'
            elif conflict:
                row['reason'] = 'Gegenkonto weicht ab'
            elif diff:
                discount = next((o for o in info['discounts'] if Decimal(o['amount']) == abs(m.amount)), None)
                row['reason'] = ('Skonto prüfen' if discount and discount['deadline'] >= m.day.isoformat()
                    else 'Skontofrist abgelaufen' if discount else 'Teilzahlung prüfen' if diff < 0 else 'Überzahlung prüfen')
            elif item.is_supplier_credit:
                row['reason'] = 'Lieferantengutschrift prüfen'
            elif row['exact']:
                row['reason'] = 'Gegenpartei prüfen'
        if (row['exact'] and not possible and len(matches) == len(referenced) == len(hit_ids)
                and len({compact(i.invoice_number) for i in matches}) == len(matches)
                and (not m.batch or len(matches) > 1)):
            def clear(item):
                info = catalog[item.id]
                same, known, conflict = check_party(item, m)
                return (not info['blocked'] and not item.is_supplier_credit and not conflict
                        and (not info['issued'] or info['issued'] <= m.day.isoformat())
                        and len(compact(item.invoice_number)) >= 5 and (same or known or not m.party)
                        and not (m.party and party(item) and not same))
            row['clear'] = all(clear(item) for item in matches)
        if m.batch or possible:
            row.update(auto=False, reason='Identische Umsatzdaten bereits erfasst' if identical else
                       'Mögliche Doppelbuchung' if possible else 'Sammelbuchung prüfen')
    prepare_choices(prepared, catalog, shared)
    from core.payment_returns import suggest_returns
    suggest_returns(db, prepared, catalog)
    return prepared, catalog
