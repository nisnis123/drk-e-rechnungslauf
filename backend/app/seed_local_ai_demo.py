"""Local-only real PDF/OCR/model fixture. No mailbox access, email or booking."""
import asyncio
from email.message import EmailMessage
from io import BytesIO
import hashlib
from uuid import uuid4
from reportlab.pdfgen.canvas import Canvas

from core.browser_sessions import get_configuration, utcnow
from core.config import settings
from core.incoming_documents import check_incoming
from core.local_ai import configuration, candidates, classify, apply_classification
from core.secrets import secret_hash
from database import SessionLocal
from models import registry  # noqa: F401
from models.mailbox import InboxDocument, InboxMessage


async def main():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur in der lokalen Demo erlaubt.')
    source, remote = secret_hash('drk-local-ai-ui-fixture'), 'synthetic-ai-ui-v3'
    with SessionLocal() as db:
        existing = db.query(InboxMessage).filter_by(source_key=source, remote_key=secret_hash(remote)).first() is not None
        ai = configuration(get_configuration(db))
        assert ai.assignment_enabled and ai.digest, 'KI-Zuordnung zuerst in der Administration testen und aktivieren.'
        choices = candidates(db)
    output = BytesIO()
    pdf = Canvas(output)
    for index, line in enumerate(['Testmaterial GmbH - Beispielrechnung',
        'Rechnungsnummer: LOCAL-AI-UI-20261021', 'Lieferant: Testmaterial GmbH',
        'Rechnungsdatum: 21.10.2026', 'Verbandkästen und Kompressen für die Test-Bereitschaft',
        'Einsatzmaterial für den Sanitätsdienst der Test-Bereitschaft', 'Bruttobetrag: 119,00 EUR']):
        pdf.drawString(50, 780 - index * 30, line)
    pdf.save()
    content, filename = output.getvalue(), 'DEMO-KI-Zuordnung.pdf'
    checked = await check_incoming(content, filename)
    trace = await classify(content, filename, checked.metadata, ai, choices)
    assert trace['status'] == 'suggested', trace
    if existing:
        print('PASS: PDF → OCR → lokales Modell erneut geprüft; vorhandenes Testdokument unverändert erhalten.')
        return
    mail = EmailMessage()
    mail['From'], mail['To'], mail['Subject'] = 'supplier@example.org', 'invoices@example.org', 'DEMO: lokale KI-Prüfung'
    mail.set_content('Synthetischer lokaler Test. Keine echte Forderung, kein Versand.')
    mail.add_attachment(content, maintype='application', subtype='pdf', filename=filename)
    raw = mail.as_bytes()
    with SessionLocal() as db:
        config = get_configuration(db, locked=True)
        message = InboxMessage(id=str(uuid4()), source_key=source, remote_key=secret_hash(remote), remote_id=remote,
            subject=str(mail['Subject']), sender='supplier@example.org', raw_message=raw,
            raw_sha256=hashlib.sha256(raw).hexdigest(), imported_at=utcnow(), status='review')
        db.add(message); db.flush()
        doc = InboxDocument(id=str(uuid4()), message_id=message.id, filename=filename, content=content,
            media_type='application/pdf', sha256=hashlib.sha256(content).hexdigest(), status='new',
            extracted={'metadata': checked.metadata, 'validation_report': checked.report},
            created_at=utcnow(), modified_at=utcnow())
        applied = apply_classification(db, config, doc, trace)
        assert applied['status'] == 'assigned', applied['status']
        db.add(doc); db.commit()
        print('PASS: echtes PDF → isolierte OCR → lokales Modell → Budget', doc.budget_id, 'Dokument', doc.id)
        print('Kein Finanzbeleg angelegt, kein Budget gebucht, keine E-Mail versendet.')


if __name__ == '__main__':
    asyncio.run(main())
