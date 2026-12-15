"""Real FK/trigger/transaction checks, called only by the disposable DB runner."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def verify():
    import database
    from core import retention
    from models.audit import AuditEvent, BudgetEntry
    from models.budget import Budget
    from models.budget_booking import BudgetBooking
    from models.invoice import Invoice, InvoiceItem, InvoiceStatus
    from models.mailbox import InboxDocument, InboxMessage
    from models.mail_outbox import MailOutbox
    from models.outgoing import OutgoingNumber
    from models.retention import RetentionConfiguration, RetentionHold, RetentionRun
    old, now = datetime(2000, 6, 1), datetime(2026, 10, 23)
    with database.SessionLocal() as db:
        policy = db.get(RetentionConfiguration, 1)
        assert policy.years == retention.DEFAULT_YEARS and not policy.enabled
        policy.enabled = True
        budget = Budget(name="Synthetic retention ledger", total_amount=1000, remaining_amount=900,
            outgoing_amount=0, is_archived=True, created_at=old, updated_at=old, start_date=old, end_date=old, org_unit_id=1)
        db.add(budget)
        db.flush()
        budget_id = budget.id
        invoice = Invoice(invoice_number="RETENTION-" + uuid4().hex, amount=100, budget_id=budget_id,
            creator_id=1, status=InvoiceStatus.PAID, created_at=old, updated_at=old, invoice_date=old,
            file_blob=b"private original", xml_blob=b"private XML")
        db.add(invoice)
        db.flush()
        invoice_id = invoice.id
        db.add(InvoiceItem(invoice_id=invoice_id, position=1, description="private", amount=100, tax_percent=0, tax_amount=0))
        db.add(OutgoingNumber(key=str(uuid4()), number=invoice.invoice_number, actor_id=1, budget_id=budget_id,
            invoice_date=old.date(), created_at=old, invoice_id=invoice_id))
        db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice_id, incoming_delta=100, outgoing_delta=0, reason="synthetic", created_at=old))
        first = None
        for reversal in (False, True):
            entry = BudgetEntry(budget_id=budget_id, incoming_delta=-10 if reversal else 10, outgoing_delta=0,
                reason="synthetic.reverse" if reversal else "synthetic.book", created_at=old)
            db.add(entry)
            db.flush()
            booking = BudgetBooking(budget_id=budget_id, entry_id=entry.id, reversal_of_id=first, actor_id=1,
                actor_name="Synthetic", request_id=str(uuid4()), kind="expense", amount=10, booking_date=old.date(),
                payment_method="cash", description="Synthetic", counterparty="Synthetic", reference="Synthetic",
                authorization_reference="Synthetic", created_at=old)
            db.add(booking)
            db.flush()
            first = first or booking.id
            db.add(AuditEvent(entity_type="budget_booking", entity_id=str(booking.id), action="synthetic", data={"private": "snapshot"}, created_at=old))
        db.add(AuditEvent(entity_type="invoice", entity_id=str(invoice_id), action="synthetic", data={"private": "snapshot"}, created_at=old))
        mail = InboxMessage(id=str(uuid4()), source_key="retention-test", remote_key=uuid4().hex,
            remote_id="private", subject="private", raw_message=b"MIME", status="processed", imported_at=old, received_at=old)
        db.add(mail)
        db.flush()
        mail_id = mail.id
        db.add(InboxDocument(id=str(uuid4()), message_id=mail_id, filename="private.pdf", media_type="application/pdf",
            sha256="a" * 64, content=b"private", status="converted", invoice_id=invoice_id, budget_id=budget_id,
            created_at=old, modified_at=old))
        db.add(MailOutbox(id=str(uuid4()), invoice_id=invoice_id, sender="synthetic@example.org", recipients=[],
            message=b"MIME", state="sent", created_at=old, sent_at=old))
        db.commit()
        booking_id = first

    def run(kind):
        with database.SessionLocal() as db:
            p = retention.configuration(db, locked=True)
            p.scan_kind, p.scan_after, p.next_run_at = retention.KINDS.index(kind), None, None
            db.commit()
        with database.SessionLocal() as db:
            return retention.run_batch(db, now=now, force=True, limit=100)

    if database.engine.dialect.name == "postgresql":
        with database.SessionLocal() as db:
            for sql in ("UPDATE budget_bookings SET amount=11 WHERE id=:id", "DELETE FROM budget_bookings WHERE id=:id"):
                try:
                    db.execute(text(sql), {"id": booking_id})
                    db.commit()
                except DBAPIError:
                    db.rollback()
                else:
                    raise AssertionError("Ordinary SQL bypassed the immutable journal")
        # Hold creation acquires the very same policy lock as deletion. A worker
        # must wait and then see the committed hold rather than a stale snapshot.
        with database.SessionLocal() as db, ThreadPoolExecutor(max_workers=1) as pool:
            retention.lock_context(db)
            hold_id = str(uuid4())
            db.add(RetentionHold(id=hold_id, scope="budget", target_id=str(budget_id), kind="examination",
                reason="Synthetic open audit", created_by=1, created_at=now))
            db.flush()
            future = pool.submit(run, "ledger")
            try:
                future.result(timeout=0.2)
            except TimeoutError:
                pass
            else:
                raise AssertionError("Concurrent worker did not wait for the hold")
            db.commit()
            future.result(timeout=10)
        for kind in retention.KINDS:
            run(kind)
        with database.SessionLocal() as db:
            assert db.get(Invoice, invoice_id) and db.get(InboxMessage, mail_id)
            assert db.get(BudgetBooking, booking_id)
            hold = db.get(RetentionHold, hold_id)
            hold.released_at, hold.released_by, hold.release_reason = now, 1, "Synthetic audit closed"
            db.commit()

    original = retention.purge
    def fail(db, kind, row, at):
        original(db, kind, row, at)
        if kind == "ledger" and row.id == budget_id:
            raise RuntimeError("synthetic failure before receipt")
    with patch("core.retention.purge", side_effect=fail):
        try:
            run("ledger")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Synthetic ledger was not eligible")
    with database.SessionLocal() as db:
        assert db.get(BudgetBooking, booking_id)
        assert db.get(Budget, budget_id).retention_purged_at is None
    for kind in retention.KINDS:
        run(kind)
    with database.SessionLocal() as db:
        assert db.get(Invoice, invoice_id) is None
        assert db.get(InboxMessage, mail_id) is None
        assert db.get(BudgetBooking, booking_id) is None
        assert not db.query(BudgetEntry).filter_by(budget_id=budget_id).count()
        assert not db.query(OutgoingNumber).filter_by(invoice_id=invoice_id).count()
        assert not db.query(AuditEvent).filter_by(entity_type="invoice", entity_id=str(invoice_id)).count()
        assert db.get(Budget, budget_id).remaining_amount == 900
        assert db.get(Budget, budget_id).retention_purged_at is not None
        assert db.query(RetentionRun).filter(RetentionRun.deleted > 0).count() >= 4
    print("PASS: Retention respects holds across all linked data, concurrent locks, immutable bookings, foreign keys and transaction rollback.")
