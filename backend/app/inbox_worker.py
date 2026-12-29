"""Poll the configured invoice mailbox; every batch is replayable."""
import argparse
import logging
import time

from models import registry  # noqa: F401
from core.mailbox_import import poll_one
from core.mailbox_actions import process_one
from core.inbox_xml_migration import candidates, reconcile_message
from core.operations import emit
from database import SessionLocal


def reconcile_previous_mail():
    """Scan once per start, yielding between messages to keep polling responsive."""
    cursor = None
    while True:
        with SessionLocal() as db:
            batch = candidates(db, cursor)
        if not batch:
            return
        for cursor in batch:
            try:
                with SessionLocal() as db:
                    count = reconcile_message(db, cursor)
                    if count:
                        db.commit()
                        emit('inbox.xml_reconciled', count=count, mail_id=cursor)
            except Exception as exc:
                emit('inbox.xml_reconcile_failed', mail_id=cursor, exc=exc)
            yield cursor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    previous = reconcile_previous_mail()
    while True:
        try:
            changed = process_one()
            processed = poll_one() or changed
        except Exception:
            # Never log protocol responses, message content or credentials.
            logging.error("Postfachabruf vorübergehend nicht verfügbar (INITIALIZATION_FAILED).")
            processed = False
        try:
            if args.once:
                for _ in previous:
                    pass
            elif next(previous, None):
                continue
        except Exception as exc:
            emit('inbox.xml_scan_failed', exc=exc)
            previous = reconcile_previous_mail()
        if args.once:
            break
        if not processed:
            time.sleep(5)


if __name__ == "__main__":
    main()
