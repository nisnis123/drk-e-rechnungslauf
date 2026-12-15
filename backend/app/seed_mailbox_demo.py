"""Optional local-only UI fixtures; no mailbox login, sending or budget booking."""
from email.message import EmailMessage
import hashlib
from io import BytesIO
from uuid import uuid4

from reportlab.pdfgen.canvas import Canvas

from core.browser_sessions import utcnow
from core.config import settings
from core.secrets import secret_hash
from database import SessionLocal
from models import registry  # noqa: F401
from models.budget import Budget
from models.mailbox import InboxDocument, InboxMessage


def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != "DRK-local":
        raise RuntimeError("Postfach-Demodaten sind nur in der ausdrücklichen lokalen Demo zulässig.")
    output = BytesIO()
    canvas = Canvas(output)
    canvas.setTitle("DEMO: keine echte Forderung")
    canvas.drawString(60, 780, "DEMO - keine echte Forderung")
    canvas.drawString(60, 745, "Testlieferant: supplier@example.org")
    canvas.drawString(60, 710, "Rechnungsnummer: MAIL-DEMO-001")
    canvas.drawString(60, 675, "Bruttobetrag: 119,00 EUR")
    canvas.save()
    content = output.getvalue()
    source = secret_hash("drk-local-mailbox-ui-fixture")
    with SessionLocal() as db:
        budget = db.query(Budget).filter_by(name="Testbudget Test-Bereitschaft 2026").one()
        for index, budget_id in ((1, None), (2, budget.id)):
            remote = f"synthetic-ui-{index}"
            if db.query(InboxMessage.id).filter_by(source_key=source, remote_key=secret_hash(remote)).first():
                continue
            mail = EmailMessage()
            mail["From"], mail["To"] = "supplier@example.org", "invoices@example.org"
            mail["Subject"] = "DEMO: Rechnungseingang – keine echte Forderung"
            mail.set_content("Synthetische Nachricht für die lokale Bedienprüfung. Keine Zahlung ausführen.")
            filename = f"DEMO-Rechnung-{index}.pdf"
            mail.add_attachment(content, maintype="application", subtype="pdf", filename=filename)
            raw = mail.as_bytes()
            message = InboxMessage(id=str(uuid4()), source_key=source, remote_key=secret_hash(remote),
                remote_id=remote, subject=str(mail["Subject"]), sender="supplier@example.org",
                preview_text="Synthetische Nachricht für die lokale Bedienprüfung. Keine Zahlung ausführen.",
                raw_message=raw, raw_sha256=hashlib.sha256(raw).hexdigest(), imported_at=utcnow(), status="review")
            db.add(message)
            db.flush()
            db.add(InboxDocument(id=str(uuid4()), message_id=message.id, filename=filename, media_type="application/pdf",
                sha256=hashlib.sha256(content).hexdigest(), content=content, budget_id=budget_id,
                status="assigned" if budget_id else "new", created_at=utcnow(), modified_at=utcnow()))
        db.commit()
    print("Lokale Postfach-Demodokumente bereit; keine E-Mail versendet und kein Budget gebucht.")


if __name__ == "__main__":
    seed()
