"""Shared locking and transport selection for mailbox configuration and workers."""
from core.config import settings
from models.mailbox import MailboxConfiguration


def configuration(db, *, locked=False):
    query = db.query(MailboxConfiguration).filter_by(id=1).populate_existing()
    if locked:
        query = query.with_for_update()
    row = query.first()
    if row is None:
        # Production rows are created by the migration, never lazily by a worker.
        if not settings.LOCAL_DEMO_MODE:
            raise RuntimeError("Die Postfachkonfiguration fehlt. Datenbankmigration prüfen.")
        return None
    return row


def transport(db, *, locked=False):
    row = configuration(db, locked=locked)
    return row.active if row else None
