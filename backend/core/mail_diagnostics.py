"""Per-message, time-limited diagnostics. No addresses, messages or remote responses."""
from datetime import timedelta

from core.browser_sessions import utcnow
from core.operations import elapsed, error_fields, on_commit
from models.mail_outbox import MailDiagnostic

WINDOW = timedelta(minutes=15)
MAX_ENTRIES = 32


def record(db, mail, phase, *, start=None, exc=None):
    """Call while holding the outbox row lock. Terminal events follow the same commit."""
    fields = dict(state=mail.state, mail_id=mail.id, attempt_count=mail.attempt_count,
                  attempt_id=mail.attempt_id, code=mail.error_code, origin_id=mail.request_id)
    if start is not None:
        fields["duration_ms"] = elapsed(start)
    # Store only sanitized metadata, never a live exception or its traceback.
    failure = error_fields(exc, extended=True) if exc is not None else {}
    on_commit(db, "mail.delivery", **fields, failure=failure)
    diagnostic = db.get(MailDiagnostic, mail.id, with_for_update=True)
    now = utcnow()
    if diagnostic is None or diagnostic.expires_at <= now:
        return
    entry = dict(time=now.isoformat() + "Z", phase=phase, state=mail.state, attempt_id=mail.attempt_id,
                 attempt_count=mail.attempt_count, error_code=mail.error_code, **failure)
    if start is not None:
        entry["duration_ms"] = fields["duration_ms"]
    diagnostic.entries = [*diagnostic.entries, entry][-MAX_ENTRIES:]


def purge_expired(db):
    db.query(MailDiagnostic).filter(MailDiagnostic.expires_at <= utcnow()).delete(synchronize_session=False)
