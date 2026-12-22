"""Parse untrusted bank exports into the movements sealed by the preview."""
import csv
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from lxml import etree

from core.bank_validation import normalize_iban, iban_error

MAX_ROWS = 500
MAX_BYTES = 4 * 1024 * 1024


def digest(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if c.isalnum())


def clean(value):
    return ' '.join((value or '').split())


def account_id(value):
    value = normalize_iban(value)
    if not re.fullmatch(r'[A-Z0-9]{4,34}', value) or (value[:2].isalpha() and iban_error(value)):
        raise ValueError('Eigenes Konto fehlt oder ist ungültig.')
    return value


def useful(value):
    return '' if compact(value) in ('notprovided', 'nonref', 'notavailable', 'none') else value


@dataclass(frozen=True)
class Movement:
    account: str
    day: date | None
    amount: Decimal
    currency: str
    status: str
    party: str
    other: str
    purpose: str
    method: str
    value_day: date | None = None
    reference: str = ''
    bank_id: str = ''
    returned: bool = False
    batch: bool = False
    parent_key: str | None = None
    original_amount: str = ''
    return_fee: str = ''
    # A missing transaction code gives no information beyond the direction.
    method_unspecified: bool = False

    @property
    def scope(self):
        return digest(self.account, self.day, self.currency, f'{self.amount:.2f}')

    @property
    def signature(self):
        return digest(self.scope, compact(self.other or self.party), compact(self.purpose), compact(self.reference))

    @property
    def stable(self):
        return digest(self.account, self.bank_id) if self.bank_id else None

    def blocked(self, today, *, allow_return=False):
        if self.status != 'booked':
            return 'Nur vorgemerkt' if self.status == 'pending' else 'Buchungsstatus unklar'
        if self.currency != 'EUR' or not self.amount:
            return 'Nur EUR und Beträge ungleich null'
        if self.day is None:
            return 'Buchungstag fehlt'
        if self.day > today:
            return 'Buchungstag liegt in der Zukunft'
        if self.returned and not allow_return:
            return 'Rückgabe oder Storno · im ursprünglichen Vorgang prüfen'
        return ''


ALIASES = {
    'account': ['Auftragskonto', 'Eigenes Konto', 'Konto', 'IBAN Auftragskonto', 'Konto IBAN'],
    'day': ['Buchungstag', 'Buchungsdatum', 'Datum', 'Buchung'],
    'value_day': ['Valutadatum', 'Valuta', 'Wertstellung', 'Wertstellungsdatum'],
    'party': ['Beguenstigter/Zahlungspflichtiger', 'Begünstigter/Zahlungspflichtiger', 'Gegenpartei',
              'Auftraggeber/Empfänger', 'Name Zahlungsbeteiligter', 'Name', 'Zahlungspflichtiger'],
    'other': ['Kontonummer/IBAN', 'IBAN', 'Gegenkonto', 'IBAN Zahlungsbeteiligter'],
    'purpose': ['Verwendungszweck', 'Buchungsdetails', 'Zweck'],
    'amount': ['Betrag', 'Umsatz', 'Betrag EUR', 'Betrag (in EUR)'],
    'debit': ['Soll', 'Soll EUR'], 'credit': ['Haben', 'Haben EUR'],
    'type': ['Buchungstext', 'Umsatzart', 'Buchungsart'],
    'status': ['Info', 'Status', 'Buchungsstatus'],
    'currency': ['Waehrung', 'Währung', 'Währungscode', 'Whrg'],
    'reference': ['Kundenreferenz (End-to-End)', 'End-to-End-Referenz', 'Kundenreferenz', 'EndToEndId'],
    'return_amount': ['Lastschrift Ursprungsbetrag', 'Auslagenersatz Ruecklastschrift', 'Auslagenersatz Rücklastschrift'],
}


def parse_date(value):
    if re.fullmatch(r'\d{2}\.\d{2}\.\d{2}', value):
        value = value[:6] + '20' + value[6:]
    for fmt in ('%d.%m.%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError('Ungültiges Buchungs- oder Valutadatum.')


def money(raw, *, xml=False):
    # A bare 1.000 or 1,000 in a CSV could be one or a thousand. CAMT has no grouping.
    if not xml and re.fullmatch(r'[+-]?\d{1,3}[.,]\d{3}', raw):
        raise ValueError('Betragsformat nicht eindeutig.')
    if not xml and ',' in raw:
        if not re.fullmatch(r'[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}0*', raw):
            raise ValueError('Betragsformat nicht eindeutig.')
        raw = raw.replace('.', '').replace(',', '.')
    if not re.fullmatch(r'[+-]?[0-9]{1,12}(?:\.[0-9]{1,2}0*)?', raw) or (xml and raw.startswith('-')):
        raise ValueError('Ungültiger Betrag.')
    return Decimal(raw).quantize(Decimal('.01'))


def csv_rows(data, profile):
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('cp1252')
    if any(ord(c) < 32 and c not in '\r\n\t' for c in text):
        raise ValueError('Unzulässige Steuerzeichen in der CSV-Datei.')
    first = text.lstrip().partition('\n')[0]
    delimiter = max([';', '\t', ','], key=first.count)
    reader = csv.reader(io.StringIO(text.lstrip(), newline=''), delimiter=delimiter, strict=True)
    headers = [clean(c) for c in next(reader, [])]
    if not 2 <= len(headers) <= 80 or any(len(c) > 160 for c in headers):
        raise ValueError('CSV-Kopfzeile fehlt oder ist ungültig.')
    auto = {}
    for key, names in ALIASES.items():
        matches = [i for i, h in enumerate(headers) if compact(h) in {compact(n) for n in names}]
        if len(matches) == 1:
            auto[key] = matches[0]
    fields = profile.columns if profile.columns is not None else auto
    if (set(fields) - ALIASES.keys() or len(set(fields.values())) != len(fields)
            or any(i < 0 or i >= len(headers) for i in fields.values())):
        raise ValueError('Jede Spalte darf nur einmal zugeordnet sein.')
    if (not {'day', 'purpose'} <= fields.keys() or ('account' not in fields and not profile.account)
            or ('amount' in fields) == bool({'credit', 'debit'} & fields.keys())
            or ('amount' not in fields and not {'credit', 'debit'} <= fields.keys())
            or ('status' not in fields and not profile.booked) or ('currency' not in fields and not profile.eur)):
        return [], headers, fields
    if any(key in auto and auto[key] != fields.get(key) for key in ('status', 'account', 'currency', 'type')):
        raise ValueError('Konto, Status, Buchungstext und Währung aus der Datei müssen erhalten bleiben.')
    returns = {i for i, h in enumerate(headers) if compact(h) in {compact(v) for v in ALIASES['return_amount']}}
    if 'return_amount' in fields:
        returns.add(fields['return_amount'])
    rows = []
    for line in reader:
        if not any(x.strip() for x in line):
            continue
        if len(rows) >= MAX_ROWS:
            raise ValueError(f'Bitte höchstens {MAX_ROWS} Umsätze auf einmal einlesen.')
        if len(line) != len(headers) or any(len(v) > 4000 for v in line):
            raise ValueError(f'Zeile {reader.line_num} hat ungültige Spalten.')
        def get(k, default=''):
            return clean(line[fields[k]]) if k in fields else default
        try:
            if 'amount' in fields:
                amount = money(get('amount'))
            else:
                debit, credit = money(get('debit') or '0'), money(get('credit') or '0')
                if (debit and credit) or credit < 0:
                    raise ValueError('Bitte Soll und Haben prüfen.')
                amount = credit - abs(debit)
            state = compact(get('status', 'gebucht'))
            status = ('booked' if state in {'umsatzgebucht', 'gebucht', 'booked', 'book'} else
                      'pending' if state in {'umsatzvorgemerkt', 'vorgemerkt', 'pending', 'pdng'} else 'unknown')
            kind = compact(get('type'))
            method = ('direct_debit' if 'lastschrift' in kind else 'transfer' if 'uberweis' in kind
                      or 'ueberweis' in kind or 'gutschrift' in kind else 'other')
            codes = ('rucklast', 'ruecklast', 'storno', 'retoure', 'ruckgabe', 'rueckgabe',
                     'ruckhol', 'rueckhol', 'ruckuberweisung', 'rueckueberweisung', 'retouren')
            returned = any(x in kind for x in codes) or compact(get('purpose')).startswith(codes)
            original, fee = '', ''
            for i in returns:
                if clean(line[i]) not in ('', '0', '0,00', '0.00'):
                    if 'auslagenersatz' in compact(headers[i]):
                        fee = str(abs(money(clean(line[i]))))
                    else:
                        original = str(abs(money(clean(line[i]))))
            day = parse_date(get('day')) if get('day') else None
            rows.append(Movement(account_id(get('account', profile.account)), day, amount,
                get('currency', 'EUR').upper(), status, get('party'), normalize_iban(get('other')), get('purpose'),
                method, parse_date(get('value_day')) if get('value_day') else None, useful(get('reference')),
                returned=returned or any(clean(line[i]) not in ('', '0', '0,00', '0.00') for i in returns),
                batch='sammel' in kind, original_amount=original, return_fee=fee, method_unspecified=not kind))
        except ValueError as exc:
            raise ValueError(f'CSV-Zeile {reader.line_num} · {exc}') from exc
    if not rows:
        raise ValueError('Keine Umsatzzeilen in der Datei.')
    return rows, headers, fields


def xml_rows(data):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser)
    ns = etree.QName(root).namespace or ''
    if (root.getroottree().docinfo.doctype or not re.fullmatch(
            r'urn:iso:std:iso:20022:tech:xsd:camt\.053\.001\.(?:0[2-9]|1[0-4])', ns)
            or root.tag != f'{{{ns}}}Document'):
        raise ValueError('Bitte einen camt.053-Kontoauszug ohne DTD auswählen.')
    def nodes(parent, path):
        return parent.findall(path, namespaces={'': ns})
    def one(parent, path):
        return parent.find(path, namespaces={'': ns})
    def read(parent, *paths):
        for path in paths:
            node = one(parent, path)
            if node is not None and clean(node.text):
                return clean(node.text)
        return ''
    def amount(node, direction):
        if node is None or direction not in ('CRDT', 'DBIT') or not node.get('Ccy'):
            raise ValueError('Betrag, Währung oder Soll/Haben fehlt im Kontoauszug.')
        return money(clean(node.text), xml=True) * (1 if direction == 'CRDT' else -1), node.get('Ccy')
    rows = []
    for statement in nodes(root, 'BkToCstmrStmt/Stmt'):
        account = account_id(read(statement, 'Acct/Id/IBAN', 'Acct/Id/Othr/Id'))
        for entry in nodes(statement, 'Ntry'):
            direction = read(entry, 'CdtDbtInd')
            total, currency = amount(one(entry, 'Amt'), direction)
            booking_date = read(entry, 'BookgDt/Dt', 'BookgDt/DtTm')
            day = parse_date(booking_date[:10]) if booking_date else None
            value_day = read(entry, 'ValDt/Dt', 'ValDt/DtTm')[:10]
            status = {'BOOK': 'booked', 'PDNG': 'pending'}.get(read(entry, 'Sts/Cd', 'Sts'), 'unknown')
            children = nodes(entry, 'NtryDtls/TxDtls')
            counts = [clean(x.text) for x in nodes(entry, 'NtryDtls/Btch/NbOfTxs')]
            if any(not re.fullmatch(r'[0-9]{1,15}', c) or int(c) < 1 for c in counts):
                raise ValueError('Ungültige Anzahl der Einzelposten.')
            count = sum(map(int, counts))
            if children and count and count != len(children):
                raise ValueError('Unvollständige Sammelbuchung.')
            parent = useful(read(entry, 'AcctSvcrRef'))
            subtotal = Decimal(0)
            for index, tx in enumerate(children or [entry]):
                if len(rows) >= MAX_ROWS:
                    raise ValueError(f'Bitte höchstens {MAX_ROWS} Umsätze einlesen.')
                signed, code = total, currency
                n = one(tx, 'Amt')
                if n is None:
                    n = one(tx, 'AmtDtls/TxAmt/Amt')
                if len(children) > 1 or (children and n is not None):
                    signed, code = amount(n, read(tx, 'CdtDbtInd') or direction)
                    if code != currency or (signed and signed * total <= 0):
                        raise ValueError('Sammelbuchung enthält abweichende Währung oder Zahlungsrichtung.')
                elif read(tx, 'CdtDbtInd') not in ('', direction):
                    raise ValueError('Widersprüchliche Zahlungsrichtung im Kontoauszug.')
                returned = (read(entry, 'RvslInd') in ('true','1') or one(tx, 'RtrInf') is not None
                            or any(read(node, 'BkTxCd/Domn/Fmly/SubFmlyCd') in ('RRTN', 'UPDD', 'UPCT')
                                   for node in (entry, tx)))
                charge = one(tx, 'Chrgs/TtlChrgsAndTaxAmt')
                if charge is None and len(children) == 1:
                    charge = one(entry, 'Chrgs/TtlChrgsAndTaxAmt')
                fee = (str(money(clean(charge.text), xml=True)) if returned and charge is not None
                       and charge.get('Ccy') == code else '')
                original = ''
                if returned and len(children) == 1 and fee and total == signed - Decimal(fee):
                    original, signed = str(abs(signed)), total
                subtotal += signed
                who = 'Dbtr' if signed > 0 else 'Cdtr'
                party = read(tx, f'RltdPties/{who}/Pty/Nm', f'RltdPties/{who}/Nm')
                other = read(tx, f'RltdPties/{who}Acct/Id/IBAN', f'RltdPties/{who}Acct/Id/Othr/Id')
                purpose = ' '.join(clean(x.text) for p in ('Ustrd', 'Strd/CdtrRefInf/Ref', 'Strd/RfrdDocInf/Nb')
                                   for x in nodes(tx, 'RmtInf/' + p) if clean(x.text))
                purpose = purpose or read(tx, 'AddtlTxInf') or read(entry, 'AddtlNtryInf')
                transaction = useful(read(tx, 'Refs/AcctSvcrRef'))
                bank_id = parent or transaction
                parent_key = None
                if len(children) > 1:
                    parent_key = digest(account, parent) if parent else None
                    bank_id = transaction if transaction and transaction != parent else (
                        f'{parent}/{index}' if parent else '')
                family = read(tx, 'BkTxCd/Domn/Fmly/Cd') or read(entry, 'BkTxCd/Domn/Fmly/Cd')
                method = 'direct_debit' if family in ('RDDT','IDDT') else 'transfer' if family in ('RCDT','ICDT') else 'other'
                if any(len(v) > 4000 for v in (party, other, purpose, bank_id, read(tx, 'Refs/EndToEndId'))):
                    raise ValueError('Zu lange Textfelder im Kontoauszug.')
                rows.append(Movement(account, day, signed, code, status, party, normalize_iban(other), purpose, method,
                    parse_date(value_day) if value_day else None, useful(read(tx, 'Refs/EndToEndId')), bank_id,
                    returned, count > 1 and not children, parent_key, original_amount=original,
                    return_fee=fee, method_unspecified=not family))
            if subtotal != total:
                raise ValueError('Summe der Einzelposten stimmt nicht mit der Sammelbuchung überein.')
    if not rows:
        raise ValueError('Keine camt.053-Buchungen gefunden.')
    return rows, ns.split(':')[-1]


def parse_statement(data, profile):
    if not data or len(data) > MAX_BYTES:
        raise ValueError('Bitte eine Datei mit maximal 4 MB wählen.')
    try:
        if data.removeprefix(b'\xef\xbb\xbf').lstrip().startswith(b'<'):
            rows, label = xml_rows(data)
            return rows, dict(format=label)
        rows, headers, fields = csv_rows(data, profile)
        return rows, dict(format='CSV', headers=headers, columns=fields)
    except (etree.XMLSyntaxError, UnicodeError, csv.Error, OverflowError) as exc:
        raise ValueError('Datei beschädigt oder in einem unbekannten Format.') from exc
