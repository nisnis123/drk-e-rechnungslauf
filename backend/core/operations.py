"""Bounded operational events. Never format exception text, URLs, payloads or locals."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger("operations")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())

_release = os.environ.get("APP_RELEASE", "local")
_release = _release if re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", _release) else "unknown"
_context = ContextVar("operation", default=("api", None))


@contextmanager
def operation(service):
    reference = str(uuid4())
    token = _context.set((service, reference))
    try:
        yield reference
    finally:
        _context.reset(token)


def request_id():
    return _context.get()[1]


def elapsed(start):
    return int((monotonic() - start) * 1000)


def error_fields(exc, *, extended=False):
    """Use code metadata only. Traceback formatting can expose source lines and arguments."""
    name = type(exc).__name__
    frames = []
    tb = exc.__traceback__
    while tb:
        code = tb.tb_frame.f_code
        filename = Path(code.co_filename).name
        if re.fullmatch(r"[a-zA-Z0-9_]+\.py", filename) and code.co_name.isidentifier():
            frames.append(f"{filename}:{tb.tb_lineno}:{code.co_name[:64]}")
        tb = tb.tb_next
    result = {"exception": name if name.isidentifier() and len(name) <= 64 else "Exception"}
    if frames:
        result["location"] = frames[-1]
        if extended:
            result["frames"] = frames[-8:]
    return result


def emit(event_name, *, state=None, code=None, step=None, count=None, mail_id=None, attempt_id=None,
         attempt_count=None, duration_ms=None, status=None, exc=None, origin_id=None, failure=None):
    service, reference = _context.get()
    fields = dict(time=datetime.now(timezone.utc).isoformat(), service=service, release=_release,
                  event=event_name, state=state, error_code=code, request_id=reference, origin_id=origin_id,
                  recipient_count=count, mail_id=mail_id, attempt_id=attempt_id, attempt_count=attempt_count,
                  duration_ms=duration_ms, http_status=status)
    if step:
        fields["step"] = step if re.fullmatch(r"[A-Z][A-Z_0-9]{0,63}", step) else "CUSTOM"
    if exc is not None:
        fields.update(error_fields(exc))
    if failure:
        fields.update({key: failure[key] for key in ("exception", "location") if key in failure})
    line = json.dumps({k: v for k, v in fields.items() if v is not None}, separators=(",", ":"))
    logger.log(logging.ERROR if exc is not None or failure else logging.WARNING if code else logging.INFO, line)


def on_commit(db, name, **fields):
    """Buffer only safe scalar values. A savepoint release is not a database commit."""
    tx = db.get_nested_transaction() or db.get_transaction()
    if tx is None:
        raise RuntimeError("Missing transaction for operational event")
    db.info.setdefault("operation_events", {}).setdefault(tx, []).append((name, fields))


def discard_provisional_mail(db, mail_id):
    """A digest merged before commit has no lasting outbox ID or links."""
    tx = db.get_nested_transaction() or db.get_transaction()
    items = db.info.get("operation_events", {}).get(tx, [])
    items[:] = [(name, fields) for name, fields in items if fields.get("mail_id") != mail_id]


@event.listens_for(Session, "after_commit")
def committed(db):
    pending = db.info.get("operation_events")
    if not pending:
        return
    tx = db.get_nested_transaction() or db.get_transaction()
    items = pending.pop(tx, [])
    if tx.nested:
        pending.setdefault(tx.parent, []).extend(items)
    else:
        for name, fields in items:
            emit(name, **fields)


@event.listens_for(Session, "after_transaction_end")
def discard(db, tx):
    # Also runs for rollbacks and session.close().
    db.info.get("operation_events", {}).pop(tx, None)
