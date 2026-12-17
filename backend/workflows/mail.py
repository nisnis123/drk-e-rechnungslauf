"""Build immutable mail snapshots; application transactions enqueue delivery."""
import mimetypes
import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from pathlib import Path
from uuid import uuid4

from email_validator import validate_email

from core.config import settings
from core.operations import on_commit, request_id
from models.mail_outbox import MailOutbox
from core.mailbox_state import transport


def smtp_address(value):
    # Keep Unicode domains in the outbox and Graph. SMTP headers and envelope
    # use IDNA, including when a message was queued before a runtime upgrade.
    return validate_email(value, check_deliverability=False, allow_smtputf8=False).ascii_email


def send_smtp_message(server, sender, recipients, message):
    refused = server.sendmail(smtp_address(sender), [smtp_address(r) for r in recipients], message)
    if refused:
        raise RuntimeError("Nicht alle Empfänger haben die Nachricht angenommen.")


def deliver_smtp(sender, recipients, message):
    if not settings.LOCAL_DEMO_MODE or not settings.MAIL_ENABLED:
        raise RuntimeError("Der Mailversand ist deaktiviert.")
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30) as server:
        if settings.SMTP_STARTTLS:
            server.starttls(context=ssl.create_default_context())
        if settings.SMTP_USER:
            server.login(settings.SMTP_USER, settings.SMTP_PASS)
        send_smtp_message(server, sender, recipients, message)


class Mail:
    def __init__(self, subject, text_body=None, html_body=None, *,
                 db=None, invoice_id=None, purpose=None):
        self.subject, self.text_body, self.html_body = subject, text_body, html_body
        self.db, self.invoice_id, self.purpose = db, invoice_id, purpose
        self.to_addrs, self.cc_addrs, self.bcc_addrs = [], [], []
        self.attachments = []
        self.status = "Entwurf"
        self.outbox_id = None

    def set_address(self, address_type, email_address):
        if address_type.lower() not in {"to", "cc", "bcc"}:
            raise ValueError("Unbekannter Empfängertyp.")
        setattr(self, f"{address_type.lower()}_addrs", [])
        self.add_address(address_type, email_address)

    def add_address(self, address_type, email_addresses):
        if address_type.lower() not in {"to", "cc", "bcc"}:
            raise ValueError("Unbekannter Empfängertyp.")
        values = [email_addresses] if isinstance(email_addresses, str) else email_addresses
        for value in values:
            address = validate_email(value, check_deliverability=False, allow_smtputf8=False).normalized
            getattr(self, f"{address_type.lower()}_addrs").append(address)

    def add_attachment(self, file_path):
        path = Path(file_path)
        if not path.is_file() or path.stat().st_size > settings.MAX_UPLOAD_SIZE:
            raise ValueError("Anhang fehlt oder überschreitet die zulässige Größe.")
        self.attachments.append((path.name, path.read_bytes()))

    def add_document(self, filename, content):
        if not filename or not content or len(content) > settings.MAX_UPLOAD_SIZE:
            raise ValueError("Anhang fehlt oder überschreitet die zulässige Größe.")
        if any(ord(c)<32 for c in filename) or '/' in filename or '\\' in filename:
            raise ValueError("Ungültiger Anhangsname.")
        self.attachments.append((filename, content))

    def build(self, sender=None, outbox_id=None):
        sender = smtp_address(sender or settings.SENDER_EMAIL)
        recipients = {}
        for address in self.to_addrs + self.cc_addrs + self.bcc_addrs:
            recipients.setdefault(address.casefold(), address)
        recipients = list(recipients.values())
        if not recipients:
            raise RuntimeError("E-Mail wurde nicht versendet: Empfänger fehlt.")
        msg = EmailMessage(policy=SMTP)
        msg["From"] = sender
        msg["To"] = ", ".join(map(smtp_address, self.to_addrs))
        if self.cc_addrs:
            msg["Cc"] = ", ".join(map(smtp_address, self.cc_addrs))
        msg["Subject"] = self.subject
        msg["Date"] = formatdate(localtime=False)
        domain = sender.split("@")[-1]
        msg["Message-ID"] = f"<drk.{outbox_id}@{domain}>" if outbox_id else make_msgid(domain=domain)
        if outbox_id:
            msg["X-DRK-Outbox-ID"] = outbox_id
        msg.set_content(self.text_body or "")
        if self.html_body:
            msg.add_alternative(self.html_body, subtype="html")
        for filename, content in self.attachments:
            # MIME databases differ between operating systems. Keep XML consistent
            # with a message whose final documents are regenerated after midnight.
            kind = "application/xml" if filename.lower().endswith(".xml") else mimetypes.guess_type(filename)[0]
            kind = kind or "application/octet-stream"
            main, sub = kind.split("/", 1)
            msg.add_attachment(content, maintype=main, subtype=sub, filename=filename)
        raw = msg.as_bytes()
        if len(raw) > settings.MAX_MAIL_MESSAGE_SIZE:
            raise ValueError("Die Nachricht einschließlich Anhängen überschreitet die zulässige Größe.")
        return recipients, raw

    def send(self):
        if self.db is not None:
            active = transport(self.db, locked=True)
            if active and not active["outgoing_enabled"]:
                raise RuntimeError("Der Rechnungsversand ist in der Postfachverwaltung deaktiviert.")
            if not active and not settings.LOCAL_DEMO_MODE:
                raise RuntimeError("Bitte zuerst ein Postfach für den Rechnungsversand einrichten.")
            sender = active["address"] if active else settings.SENDER_EMAIL
            outbox_id = str(uuid4())
            recipients, message = self.build(sender, outbox_id)
            self.db.add(MailOutbox(
                id=outbox_id, request_id=request_id(), transport_key=active["transport_key"] if active else None,
                invoice_id=self.invoice_id, purpose=self.purpose,
                sender=sender, recipients=recipients, message=message,
            ))
            self.db.flush()
            on_commit(self.db, "mail.delivery", state="queued", mail_id=outbox_id, count=len(recipients))
            self.outbox_id = outbox_id
            self.status = "In Versandwarteschlange"
            return
        # Explicit standalone diagnostics only. Business callers supply db.
        recipients, message = self.build()
        try:
            deliver_smtp(settings.SENDER_EMAIL, recipients, message)
        except Exception as exc:
            self.status = "Fehlgeschlagen"
            raise RuntimeError("E-Mail-Versand fehlgeschlagen.") from exc
        self.status = "Gesendet"
