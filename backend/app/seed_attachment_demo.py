"""Local inbox scenarios with synthetic, independently checked originals."""
import asyncio
import base64
from email.message import EmailMessage
from io import BytesIO
from uuid import uuid4

import pikepdf
from reportlab.pdfgen.canvas import Canvas

from core.browser_sessions import utcnow
from core.config import settings
from core.document_client import generate_invoice_document
from core.incoming_check_cache import pack
from core.incoming_documents import check_incoming
from core.invoice_document import InvoiceDocument
from core.invoice_identity import digest
from core.invoice_xml import ubl
from core.einvoice_extract import EN16931, XRECHNUNG_3
from core.mailbox_cases import auto_group, unresolved
from core.mailbox_parse import invoice_digest
from core.secrets import secret_hash
from database import SessionLocal
from models import registry  # noqa: F401
from models.mailbox import InboxDocument, InboxMessage
from tests.invoice_samples import invoice_data

CASES = (
    ('Zahlungserinnerung und Rechnung mit PDF/A-Hinweis', 'warning', ['Zahlungserinnerung']),
    ('Zwei Rechnungen und ein Lieferschein', 'two', ['Lieferschein']),
    ('Zwei einfache PDFs', 'plain', ['Rechnung', 'Arbeitsbericht']),
    ('Gleiche Rechnung als ZUGFeRD und XML', 'pair', ['Lieferschein']),
    ('ZUGFeRD und Lieferschein', 'single', ['Lieferschein']),
    ('Prüfdienst erneut versuchen', 'retry', ['Leistungsnachweis']),
    ('Eine Rechnung und drei Anlagen', 'many', ['Lieferschein', 'Auftrag', 'Leistungsnachweis']),
    ('Drei ZUGFeRD-Rechnungen und vier PDFs', 'multiple',
     ['Lieferschein', 'Stundenzettel', 'Auftrag', 'Leistungsnachweis']),
    ('ZUGFeRD mit PDF/A-Hinweis und separater XRechnung ohne BT-10', 'xml_copy', []),
)
LABEL = 'Lokale Testdaten · Keine echte Forderung. Keine Zahlung ausführen.'


def sample(number):
    return InvoiceDocument.model_validate(invoice_data(rechnungsnummer=number, betreff=LABEL,
        lieferant_name='Nordwerk Demo GmbH', bestellnummer='Auftrag-' + number))


def plain_pdf(title, number):
    output = BytesIO()
    pdf = Canvas(output, invariant=True)
    pdf.setTitle(title)
    pdf.setFont('Helvetica-Bold', 20)
    pdf.drawString(55, 755, title)
    pdf.setFont('Helvetica', 12)
    for i, line in enumerate(('Nordwerk Demo GmbH', 'Vorgang ' + number, 'Beispielmaterial · 119,00 EUR', LABEL)):
        pdf.drawString(55, 700 - 28 * i, line)
    pdf.save()
    return output.getvalue()


def with_pdfa_defect(generated_pdf):
    # Only ever open our own generated sample here. A missing annotation flag
    # produces a real PDF/A error without touching the embedded invoice XML.
    output = BytesIO()
    with pikepdf.Pdf.open(BytesIO(generated_pdf)) as pdf:
        pdf.pages[0].Annots = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[0, 0, 1, 1], Border=[0, 0, 0]))])
        pdf.save(output)
    return output.getvalue()


async def documents(number, scenario, extras):
    files = []
    if scenario != 'plain':
        if scenario in {'two', 'retry', 'many'}:
            files.append((number + '.xml', ubl(sample(number))))
        elif scenario == 'multiple':
            for suffix in ('A', 'B', 'C'):
                reference = number + '-' + suffix
                generated = await generate_invoice_document(sample(reference), 'zugferd')
                files.append((reference + '.pdf', base64.b64decode(generated['pdf_base64'], validate=True)))
        else:
            doc = sample(number)
            if scenario == 'xml_copy':
                doc = doc.model_copy(update={'kundennummer': None, 'lieferdatum': doc.leistung_ende})
            generated = await generate_invoice_document(doc, 'zugferd')
            pdf = base64.b64decode(generated['pdf_base64'], validate=True)
            files.append((number + '.pdf', with_pdfa_defect(pdf) if scenario in {'warning', 'xml_copy'} else pdf))
            if scenario == 'xml_copy':
                xml = base64.b64decode(generated['xml_base64'], validate=True)
                files.append((number + '.xml', xml.replace(EN16931.encode(), XRECHNUNG_3.encode(), 1)))
            if scenario == 'pair':
                files.append((number + '.xml', base64.b64decode(generated['xml_base64'], validate=True)))
        if scenario == 'two':
            files.append((number + '-B.xml', ubl(sample(number + '-B'))))
    for index, title in enumerate(extras):
        reference = number + '-' + 'ABAC'[index] if scenario == 'multiple' else number
        files.append((f'{title}-{reference}.pdf', plain_pdf(title, reference)))
    checked = [await check_incoming(content, filename) for filename, content in files]
    if scenario in {'warning', 'xml_copy'}:
        report = checked[0].report
        if not report.get('xml_valid') or report.get('pdfa_valid') is not False:
            raise RuntimeError('Der PDF/A-Testfall wurde nicht erkannt.')
        if scenario == 'xml_copy' and any(issue['severity'] == 'warning' for issue in report['issues']):
            raise RuntimeError('Unerwartete zusätzliche Warnung im PDF/A-Beispiel.')
    elif any(not item.structured for item in checked[:-len(extras)]):
        raise RuntimeError('Ungültige Testrechnung ' + number)
    return checked


def insert(db, source, key, title, scenario, docs):
    mail = EmailMessage()
    mail['From'], mail['To'] = 'nordwerk@example.org', 'eingang@example.org'
    mail['Subject'] = f'DEMO · {key} · {title}'
    mail.set_content(LABEL)
    for item in docs:
        mail.add_attachment(item.original, maintype='application', subtype=item.suffix[1:], filename=item.filename)
    raw = mail.as_bytes()
    now = utcnow()
    msg = InboxMessage(id=str(uuid4()), source_key=source, remote_key=secret_hash(key), remote_id=key,
        sender=mail['From'], subject=str(mail['Subject']), preview_text=LABEL, raw_message=raw,
        raw_sha256=digest(raw), status='review', imported_at=now)
    db.add(msg)
    db.flush()
    rows = []
    for item in docs:
        retry = scenario == 'retry' and item.plain_pdf
        extracted = {'validation_error': 'DOCUMENT_CHECK_UNAVAILABLE'} if retry else dict(
            metadata=item.metadata, pdf_hints=item.pdf_hints, validation_report=item.report,
            original_hashes=item.preview()['original_hashes'], cii_digest=invoice_digest(item.xml))
        rows.append(InboxDocument(id=str(uuid4()), message_id=msg.id, filename=item.filename,
            media_type='application/' + item.suffix[1:], content=item.original, sha256=digest(item.original),
            status='new', created_at=now, modified_at=now, extracted=extracted,
            check_cache=None if retry else pack(item), version=1))
    auto_group(rows)
    if scenario == 'xml_copy':
        if unresolved(rows) or not rows[1].extracted.get('xml_copy'):
            raise RuntimeError('XML-Ausfertigung wurde nicht zugeordnet.')
    elif not unresolved(rows) or (scenario == 'pair' and not rows[1].related_to):
        raise RuntimeError('Unerwartete Gruppierung in ' + key)
    db.add_all(rows)
    return rows[0].id


async def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Demo zugelassen.')
    source = secret_hash('local-attachment-folders')
    with SessionLocal() as db:
        known = {msg.remote_id for msg in db.query(InboxMessage.remote_id).filter_by(source_key=source)}
    new = []
    for index, (title, scenario, extras) in enumerate(CASES, 1):
        key = f'MAPPE-{index:02}'
        if key not in known:
            new.append((key, title, scenario, await documents(key, scenario, extras)))
    with SessionLocal() as db:
        for key, title, scenario, docs in new:
            insert(db, source, key, title, scenario, docs)
        db.commit()
        for key, doc_id in db.query(InboxMessage.remote_id, InboxDocument.id).join(InboxDocument).filter(
                InboxMessage.source_key == source, InboxDocument.related_to.is_(None)).order_by(
                InboxMessage.remote_id, InboxDocument.created_at, InboxDocument.filename):
            print(key, '/posteingang?document=' + doc_id)
    print(f'{len(new)} neue Testmails. Keine Nachricht versendet, kein Budget gebucht.')


if __name__ == '__main__':
    asyncio.run(seed())
