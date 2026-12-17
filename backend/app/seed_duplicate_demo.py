"""Local-only examples. No external delivery, real approvals or payments."""
import asyncio
from datetime import datetime
from decimal import Decimal
from email.message import EmailMessage
from io import BytesIO
from uuid import uuid4

from reportlab.pdfgen.canvas import Canvas

from core.browser_sessions import utcnow
from core.config import settings
from core.incoming_check_cache import pack
from core.incoming_documents import check_incoming
from core.invoice_document import InvoiceDocument
from core.invoice_identity import digest
from core.invoice_xml import ubl
from core.secrets import secret_hash
from database import SessionLocal
from models import registry  # noqa: F401
from models.audit import AuditEvent
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.mailbox import InboxDocument, InboxMessage
from models.organizational_unit import OrganizationalUnit
from models.user import User
from processes.store import invoice_version
from schema.invoice import InvoiceCreate
from tests.invoice_samples import invoice_data
from workflows.workflows import Workflow

NAME = 'DEMO · Dublettenprüfung 2026'
SUPPLIER = 'DEMO Nordlicht GmbH'
LABEL = 'DEMO · Keine echte Forderung'
WORKFLOW_CASES = {'DUB-106': 'LEAD_APPROVAL', 'DUB-107': 'MARK_AS_PAID'}


def xml(number, *, changed=False, quantity=1, order=None):
    items = [dict(positionsnummer=str(n), beschreibung=label, menge=str(quantity), einheit='C62',
                  einzelpreis_netto=price, umsatzsteuersatz='19', steuerkategorie='S')
             for n, (label, price) in enumerate([('Papier', '40'), ('Hefte', '30'),
                 ('Stifte', '20' if changed else '30')], 1)]
    data = invoice_data(rechnungsnummer=number, lieferant_name=SUPPLIER, posten=items,
        lieferant_id='DEMO-DUB', betreff=LABEL, bestellnummer=order or 'BEST-' + number)
    return ubl(InvoiceDocument.model_validate(data))


def pdf(number, supplier, amount):
    output = BytesIO()
    canvas = Canvas(output, invariant=True)
    canvas.setTitle(LABEL)
    for i, line in enumerate([LABEL, 'Lieferant: ' + supplier, 'Rechnungsnummer: ' + number,
                              'Rechnungsdatum: 20.10.2026', 'Bruttobetrag: ' + amount + ' EUR']):
        canvas.drawString(60, 780 - 32*i, line)
    canvas.save()
    return output.getvalue()


def add_message(db, budget, key, title, checked, invoice=None):
    sender = 'team@example.org' if invoice else 'versand@example.org'
    now = utcnow()
    mail = EmailMessage()
    mail['From'], mail['To'], mail['Subject'] = sender, 'eingang@example.org', 'DEMO · ' + title
    mail.set_content(LABEL)
    media = 'pdf' if checked.suffix == '.pdf' else 'xml'
    mail.add_attachment(checked.original, maintype='application', subtype=media, filename=checked.filename)
    raw = mail.as_bytes()
    msg = InboxMessage(id=str(uuid4()), source_key=secret_hash('local-duplicate-fixtures'),
        remote_key=secret_hash(key), remote_id=key, sender=sender, subject=str(mail['Subject']),
        preview_text=LABEL, imported_at=now, raw_message=raw, raw_sha256=digest(raw),
        status='processed' if invoice else 'review')
    db.add(msg)
    db.flush()
    doc = InboxDocument(id=str(uuid4()), message_id=msg.id, filename=checked.filename,
        content=checked.original, sha256=digest(checked.original), media_type='application/'+media,
        invoice_id=invoice.id if invoice else None, budget_id=budget.id, created_at=now, modified_at=now,
        status='converted' if invoice else 'assigned', check_cache=pack(checked),
        extracted=dict(metadata=checked.metadata, pdf_hints=checked.pdf_hints, validation_report=checked.report))
    db.add(doc)
    if invoice:
        invoice.document_data = {**invoice.document_data, 'mailbox_source_id': doc.id}
    return doc.id


def stage_after_budget_review(db, invoice, target, *, comment='DEMO · Simulierte Budgetfreigabe für den Dublettentest.'):
    # Only for newly created demo records. Do not execute workflow commands,
    # dispatch notifications or modify the signed process to fabricate a step.
    steps = sorted(invoice.workflows, key=lambda step: step.step_position)
    if [step.step_id for step in steps[:2]] != ['BUDGET_APPROVAL', target]:
        raise RuntimeError(f'{invoice.invoice_number} benötigt den Standardprozess mit Folgeschritt {target}.')
    review = steps[0]
    review.completed_by = db.query(User).filter_by(username='admin').one().id
    review.completed_at = utcnow()
    review.completed = True
    invoice.status = InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER
    db.add(AuditEvent(entity_type='invoice', entity_id=invoice.id, actor_id=review.completed_by,
        action='workflow.BUDGET_APPROVAL', data={
            'synthetic': True, 'action_comment': comment,
            'workflow_step': {'id': review.step_id, 'position': review.step_position,
                              'completed_at': review.completed_at.isoformat()}}))
    db.flush()
    invoice_version(db, invoice)


async def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    cases = [
        ('DUB-101', 'Bezahlt · identische Datei', InvoiceStatus.PAID),
        ('DUB-102', 'In Bearbeitung · PDF und XRechnung', InvoiceStatus.PENDING),
        ('DUB-103', 'Abgelehnt · eine Position korrigiert', InvoiceStatus.REJECTED),
        ('23/2027', 'Gleiche Nummer · anderer Lieferant', InvoiceStatus.REJECTED),
        ('DUB-105', 'Laufender Vorgang mit Prüfbedarf', InvoiceStatus.REJECTED),
        ('DUB-106', 'Leitungsfreigabe · korrigierte Rechnung', InvoiceStatus.REJECTED),
        ('DUB-107', 'Zahlung · bereits bezahlte Bestellung', InvoiceStatus.PAID),
    ]
    with SessionLocal() as db:
        budget = db.query(Budget).filter_by(name=NAME).one_or_none()
        if budget:
            if budget.description != LABEL or budget.org_unit.name != 'Test-Bereitschaft':
                raise RuntimeError('Das vorhandene Budget ist kein Dubletten-Demobudget.')
            # Extend an existing installation without recreating handled inbox cases.
            existing = {n for n, in db.query(Invoice.invoice_number).filter_by(budget_id=budget.id)}
            cases = [case for case in cases if case[0] in WORKFLOW_CASES and case[0] not in existing]
    if not cases:
        print('Dublettenbeispiele sind bereits eingerichtet.')
        return
    examples = []
    for number, title, status in cases:
        key = number.replace('/', '-')
        quantity = 10 if number == 'DUB-106' else 1
        original = xml('DUB-107-A', order='BEST-DUB-107') if number == 'DUB-107' else xml(number, quantity=quantity)
        old = await check_incoming(original, key+'-alt.xml')
        if not old.structured:
            raise RuntimeError(str(old.report.get('issues', [])[:2]))
        if number in ('DUB-102', '23/2027'):
            content = pdf(number, SUPPLIER if number == 'DUB-102' else 'DEMO Hafen Technik GmbH',
                          '119,00' if number == 'DUB-102' else '284,00')
            fresh = await check_incoming(content, key+'.pdf')
            assert fresh.pdf_hints and fresh.pdf_hints.get('invoice_number') == number, fresh.pdf_hints
        else:
            content = original if number == 'DUB-101' else xml(number, changed=number != 'DUB-107', quantity=quantity)
            fresh = await check_incoming(content, key+'.xml')
            assert fresh.structured
        examples.append((number, title, status, old, fresh))
    with SessionLocal() as db:
        org = db.query(OrganizationalUnit).filter_by(name='Test-Bereitschaft').one()
        actor = db.query(User).filter_by(username='secretary').one()
        budget = db.query(Budget).filter_by(name=NAME).with_for_update().one_or_none()
        if budget is None:
            budget = Budget(name=NAME, description=LABEL, org_unit_id=org.id, total_amount=10000,
                remaining_amount=Decimal('10000'), outgoing_amount=0, outgoing_target=0,
                start_date=datetime(2026,1,1), end_date=datetime(2026,12,31))
            db.add(budget)
            db.flush()

        def create(checked, status):
            record = InvoiceCreate.model_validate(dict(**checked.suggested(), budget_id=budget.id,
                description=LABEL, is_outgoing=False, notes='Synthetischer Vergleichsfall für die Dublettenprüfung'))
            files = checked.persistence(None, record)
            invoice = Invoice(**record.model_dump(exclude={'items','budget_distribution'}),
                creator_id=actor.id, file_blob=files['file_blob'], xml_blob=files['xml_blob'],
                **files['document_fields'], status=status, is_archived=status != InvoiceStatus.PENDING,
                payment_date=datetime(2026,10,26).date() if status == InvoiceStatus.PAID else None)
            db.add(invoice)
            db.flush()
            if status == InvoiceStatus.PENDING:
                Workflow(invoice, db).init()
            if status != InvoiceStatus.REJECTED:
                budget.remaining_amount -= record.amount
            if status == InvoiceStatus.REJECTED:
                db.add(AuditEvent(entity_type='invoice', entity_id=invoice.id, action='workflow.declined',
                    data={'action_comment':'DEMO · Die letzte Position war zu hoch angesetzt.', 'synthetic': True}))
            return invoice

        for number, title, status, old, fresh in examples:
            previous = create(old, status)
            add_message(db, budget, number+'-alt', 'Vergleich ' + number, old, previous)
            current = create(fresh, InvoiceStatus.PENDING) if number == 'DUB-105' or number in WORKFLOW_CASES else None
            if number in WORKFLOW_CASES:
                stage_after_budget_review(db, current, WORKFLOW_CASES[number])
            doc_id = add_message(db, budget, number, title, fresh, current)
            print(number, '/rechnungen/RechnungseingangEinzelansicht?id='+current.id if current else '/posteingang?document='+doc_id)
        db.commit()


if __name__ == '__main__':
    asyncio.run(seed())
