"""Daily resumable retention scan, with short atomic batches and bounded retries."""
import argparse
import logging
import time
from models import registry  # noqa: F401
from core.retention import run_batch, configuration
from database import SessionLocal


def tick():
    try:
        with SessionLocal() as db:
            return run_batch(db)["state"] == "continuing"
    except Exception:
        logging.error("Löschroutine fehlgeschlagen (RETENTION_FAILED); keine Teiländerung übernommen.")
        try:
            with SessionLocal() as db:
                configuration(db, locked=True).last_error = "RETENTION_FAILED"
                db.commit()
        except Exception:
            pass
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Ein einzelnes Paket prüfen und gegebenenfalls löschen.")
    args = parser.parse_args()
    while True:
        continuing = tick()
        if args.once:
            break
        time.sleep(1 if continuing else 60)


if __name__ == "__main__":
    main()
