"""Poll the configured invoice mailbox; every batch is replayable."""
import argparse
import logging
import time

from models import registry  # noqa: F401
from core.mailbox_import import poll_one
from core.mailbox_actions import process_one


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            changed = process_one()
            processed = poll_one() or changed
        except Exception:
            # Never log protocol responses, message content or credentials.
            logging.error("Postfachabruf vorübergehend nicht verfügbar (INITIALIZATION_FAILED).")
            processed = False
        if args.once:
            break
        if not processed:
            time.sleep(5)


if __name__ == "__main__":
    main()
