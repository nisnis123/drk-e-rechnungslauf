"""Mailbox races against the disposable integration database."""
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from unittest.mock import Mock
from unittest.mock import patch
from threading import Event
from uuid import uuid4


def verify():
    import database
    from app.mail_worker import deliver_one
    from core.mailbox_config import MailboxInput, from_input
    from core.mailbox_import import acquire, store
    from models.mailbox import InboxDocument, InboxMessage, MailboxConfiguration, MailboxCursor
    from models.mail_outbox import MailOutbox
    from workflows.mail import Mail

    config = from_input(MailboxInput(kind="microsoft", label="Synthetic database", address="invoices@example.org",
        tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret="synthetic-test-only"))
    with database.SessionLocal() as db:
        db.get(MailboxConfiguration, 1).active = config
        db.add(MailboxCursor(source_key=config["source_key"]))
        db.commit()
    with ThreadPoolExecutor(max_workers=6) as pool:
        leases = list(pool.map(lambda _: acquire(), range(6)))
    assert sum(lease is not None for lease in leases) == 1
    active, lease, _ = next(lease for lease in leases if lease is not None)
    raw = EmailMessage()
    raw["From"], raw["Subject"] = "supplier@example.org", "Synthetic database"
    raw.set_content("Synthetic")
    raw.add_attachment(b"%PDF-synthetic", maintype="application", subtype="pdf", filename="invoice.pdf")
    source = raw.as_bytes()
    with ThreadPoolExecutor(max_workers=6) as pool:
        imported = list(pool.map(lambda _: store(active, lease, "same-immutable-id", source), range(6)))
    assert len(set(imported)) == 1
    with database.SessionLocal() as db:
        assert db.query(InboxMessage).count() == db.query(InboxDocument).count() == 1
        assert db.query(InboxMessage).one().raw_message == source
        mail = Mail("Synthetic", text_body="Synthetic", db=db)
        mail.add_address("to", "recipient@example.org")
        mail.send()
        db.commit()
    delivery = Mock()
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(lambda _: deliver_one(delivery), range(6)))
    assert sum(outcomes) == 1
    delivery.assert_called_once()
    with database.SessionLocal() as db:
        outbox = db.get(MailOutbox, mail.outbox_id)
        assert outbox.state == "sent" and outbox.attempt_count == 1
    from core.mailbox_actions import complete_message, process_one
    from models.mailbox import InboxMailboxAction
    with database.SessionLocal() as db:
        db.query(InboxDocument).one().status = "converted"
        message_id = db.query(InboxMessage).one().id
        db.commit()

    def complete(_):
        with database.SessionLocal() as db:
            complete_message(db, message_id)
            db.commit()

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(complete, range(6)))
    with database.SessionLocal() as db:
        assert db.query(InboxMailboxAction).count() == 1
        assert db.get(InboxMessage, message_id).version == 2
    started, release = Event(), Event()

    def move(*args):
        started.set()
        assert release.wait(20), "Postfachaktion wurde im Test nicht freigegeben."

    with patch("core.mailbox_actions.GraphMailbox.mark_read_and_move", side_effect=move) as transport:
        with ThreadPoolExecutor(max_workers=6) as pool:
            first = pool.submit(process_one)
            try:
                assert started.wait(10), "Postfachaktion wurde nicht gestartet."
                assert not any(pool.map(lambda _: process_one(), range(5)))
            finally:
                release.set()
            assert first.result()
        transport.assert_called_once_with("same-immutable-id", "Bearbeitet")
    with database.SessionLocal() as db:
        assert db.get(InboxMailboxAction, message_id).state == "done"
    print("PASS: Sechs parallele Postfach-Leases ergeben einen Abruf; Import-Wiederholung ohne Dubletten; ein Versand bei sechs konkurrierenden Workern.")
    print("PASS: Sechs parallele Mailabschlüsse erzeugen eine Verschiebung; konkurrierende Worker führen sie genau einmal aus.")
