"""Deterministic, fictional bank examples used by the local demo and regression tests."""
import csv
from io import StringIO
from decimal import Decimal
from xml.etree import ElementTree as ET

ACCOUNT = 'DE71000000000000004123'
OTHER = 'DE68000000000000009900'
HEADERS = ('Auftragskonto;Buchungstag;Valutadatum;Buchungstext;Verwendungszweck;Glaeubiger ID;Mandatsreferenz;'
           'Kundenreferenz (End-to-End);Sammlerreferenz;Lastschrift Ursprungsbetrag;Auslagenersatz Ruecklastschrift;'
           'Beguenstigter/Zahlungspflichtiger;Kontonummer/IBAN;BIC (SWIFT-Code);Betrag;Waehrung;Info').split(';')

CUSTOMERS = [
    ('101', 'Stadt Lindenau', '100'), ('352', 'Sportverein West', '210'),
    ('403', 'Schule am Park', '120'), ('404', 'Schule am Park', '80'),
    ('505', 'Kulturhaus Nord', '180'), ('606', 'Förderkreis Süd', '150'),
    ('707', 'Theatergruppe Eiche', '110'), ('808', 'Gemeinde Birkenau', '140'),
    ('909', 'Stadtteilverein Ost', '90'),
]


REVIEW_CUSTOMERS = [
    ('451', 'Förderverein Westend', '90'), ('452', 'Förderverein Westend', '140'),
    ('453', 'Blasorchester Nord', '190'), ('454', 'Jugendzentrum Ost', '130'),
]


def review_csv(day):
    y = day.year
    stream = StringIO()
    writer = csv.writer(stream, delimiter=';', quoting=csv.QUOTE_ALL)
    writer.writerow(HEADERS)

    def add(key, name, amount, purpose, kind='UEBERWEISUNG', original='', fee=''):
        date = day.strftime('%d.%m.%y')
        writer.writerow([ACCOUNT, date, date, kind, purpose, '', '', f'PRUEF-{y}-{key}', '', original, fee,
                         name, 'DE79000000001234567890' if name.startswith('DEMO') else OTHER, '', amount, 'EUR', 'Umsatz gebucht'])

    add('01', 'Förderverein Westend', '273,70', f'Für BI-{y}-451 / BI-{y}-452')
    add('02', 'Blasorchester Nord', '88,00', f'Abschlag für BI-{y}-453')
    add('03', 'Jugendzentrum Ost', '151,61', f'BI-{y}-454, vielen Dank')
    add('04', 'Spendenkreis Morgenrot', '64,00', 'Spende für den Ortsverein')
    for key, amount, method in [('41', '-166,60', 'UEBERWEISUNG'), ('42', '-198,25', 'UEBERWEISUNG'),
                                ('43', '-136,85', 'SEPA-BASISLASTSCHRIFT'), ('44', '-148,75', 'UEBERWEISUNG')]:
        number = f'BE-{y}-{key}'
        add(key, 'DEMO Musterhandel ' + number, amount, f'Rechnung {number}', method)
    add('09', 'Jugendzentrum Ost', '-154,11', f'Rückgabe BI-{y}-454', 'RUECKLASTSCHRIFT', '151,61', '2,50')
    return stream.getvalue()


def entries(day):
    y = day.year
    return [
        ('Stadt Lindenau', '119.00', f'Danke, Rechnung BI-{y}-101 für den Stadtlauf'),
        ('Sportverein West', '249.90', f'Turnier BI-{y}-325'),
        (f'DEMO Musterhandel BE-{y}-11', '-119.00', f'BE-{y}-11 Vereinsbedarf'),
        ('Spendenkreis Morgenrot', '50.00', 'Spende für den Ortsverein'),
        ('Schule am Park', '238.00', f'BI-{y}-403 / BI-{y}-404'),
        ('Kulturhaus Nord', '100.00', f'Abschlag für BI-{y}-505'),
        (f'DEMO Musterhandel BE-{y}-12', '-70.52', f'BE-{y}-12 mit Skonto'),
        ('Förderkreis Süd', '185.00', f'BI-{y}-606'),
        ('Theatergruppe Eiche', '130.90', f'BI-{y}-707 / BI-{y}-707'),
        ('Vereinsbank', '-9.50', 'Kontoführung'),
        ('Gemeinde Birkenau', '60.00', f'BI-{y}-808 Rate 1'),
        ('Gemeinde Birkenau', '106.60', f'BI-{y}-808 Rate 2'),
        ('Stadtteilverein Ost', '104.96', f'BI-{y}-909 mit 2 % Skonto'),
        (f'DEMO Musterhandel BE-{y}-13', '-95.20', f'BE-{y}-13 ohne Freigabe'),
        ('', '-35.00', 'Überweisung ohne Gegenpartei'),
        ('Mobilfunk Stern', '-21.00', 'Noch nicht gebucht'),
        ('Testverein', '-12.30', 'Rücklastschrift Beitrag'),
    ]


def sample_csv(day):
    stream = StringIO()
    writer = csv.writer(stream, delimiter=';', quoting=csv.QUOTE_ALL)
    writer.writerow(HEADERS)
    for i, (name, amount, purpose) in enumerate(entries(day), 1):
        kind = 'RUECKLASTSCHRIFT' if i == 17 else 'ONLINE-UEBERWEISUNG' if amount.startswith('-') else 'GUTSCHR. UEBERWEISUNG'
        writer.writerow([ACCOUNT, day.strftime('%d.%m.%y'), day.strftime('%d.%m.%y'), kind, purpose,
            '', '', f'DEMO-{day.year}-{i}', '', '', '', name, 'DE79000000001234567890' if name.startswith('DEMO') else OTHER,
            '', amount.replace('.', ','), 'EUR', 'Umsatz vorgemerkt' if i == 16 else 'Umsatz gebucht'])
    return stream.getvalue()


def sample_xml(day):
    root = ET.Element('Document', xmlns='urn:iso:std:iso:20022:tech:xsd:camt.053.001.08')
    def item(root, name, value='', **attrib):
        node = ET.SubElement(root, name, **attrib)
        node.text = value
        return node
    report = item(root, 'BkToCstmrStmt')
    timestamp = day.isoformat() + 'T12:00:00'
    header = item(report, 'GrpHdr')
    item(header, 'MsgId', 'DEMO-53')
    item(header, 'CreDtTm', timestamp)
    stmt = item(report, 'Stmt')
    item(stmt, 'Id', 'DEMO-01')
    item(stmt, 'CreDtTm', timestamp)
    item(item(item(stmt, 'Acct'), 'Id'), 'IBAN', ACCOUNT)
    examples = [('Sonnenhof', '72.00', 'Spende für die Jugendarbeit'),
                ('Vereinsbank', '-5.00', 'Monatliche Gebühr'), entries(day)[0]]
    for kind, value in [('OPBD', '1000.00'), ('CLBD', '1186.00')]:
        bal = item(stmt, 'Bal')
        item(item(item(bal, 'Tp'), 'CdOrPrtry'), 'Cd', kind)
        item(bal, 'Amt', value, Ccy='EUR')
        item(bal, 'CdtDbtInd', 'CRDT')
        item(item(bal, 'Dt'), 'Dt', day.isoformat())
    for i, (name, amount, text) in enumerate(examples):
        credit = Decimal(amount) > 0
        e = item(stmt, 'Ntry')
        item(e, 'Amt', amount.lstrip('-'), Ccy='EUR')
        item(e, 'CdtDbtInd', 'CRDT' if credit else 'DBIT')
        item(item(e, 'Sts'), 'Cd', 'BOOK')
        item(item(e, 'BookgDt'), 'Dt', day.isoformat())
        item(e, 'AcctSvcrRef', f'BANK-DEMO-{day.year}-{i}')
        item(item(item(e, 'BkTxCd'), 'Prtry'), 'Cd', 'DEMO')
        tx = item(item(e, 'NtryDtls'), 'TxDtls')
        item(item(tx, 'Refs'), 'EndToEndId', f'DEMO-{day.year}-1' if i == 2 else f'XML-{i}')
        who = 'Dbtr' if credit else 'Cdtr'
        party = item(tx, 'RltdPties')
        item(item(item(party, who), 'Pty'), 'Nm', name)
        item(item(item(party, who + 'Acct'), 'Id'), 'IBAN', OTHER)
        item(item(tx, 'RmtInf'), 'Ustrd', text)
    return ET.tostring(root, encoding='unicode')
