"""Transactional intent, followed by bounded, source-bound mailbox writes."""
from datetime import timedelta
import re
from uuid import uuid4

from sqlalchemy import or_

from core.browser_sessions import utcnow
from core.mailbox_connections import MailboxError, imap_connection, imap_folder, uidvalidity
from core.mailbox_graph import GraphMailbox
from core.mailbox_state import configuration
from database import SessionLocal
from models.mailbox import InboxDocument, InboxMessage, InboxMailboxAction


def enqueue(db, message, target):
    if db.get(InboxMailboxAction, message.id) is None:
        db.add(InboxMailboxAction(message_id=message.id, target=target, state="queued", attempts=0))


def complete_message(db, message_id):
    """Called inside the same transaction as conversion/explicit dismissal."""
    db.flush()
    message = db.query(InboxMessage).filter_by(id=message_id).populate_existing().with_for_update().one()
    if message.status in {"delivery_failure", "processed", "irrelevant", "spam", "fraud"}:
        return
    rows = db.query(InboxDocument.status).filter_by(message_id=message_id).all()
    states = [row.status for row in rows]
    if "converted" in states and all(state in {"converted", "ignored"} for state in states):
        message.status, message.version = "processed", message.version + 1
        enqueue(db, message, "Bearbeitet")


def action_info(db, message):
    row = db.get(InboxMailboxAction, message.id)
    if row is None:
        return None
    config = configuration(db)
    active = config.active if config else None
    paused = row.state != "done" and (not active or not active.get("incoming_enabled")
                                    or active["source_key"] != message.source_key)
    return {"target": row.target, "state": row.state, "error_code": row.error_code,
            "attempts": row.attempts, "completed_at": row.completed_at, "paused": paused}


def imap_mark_read_and_move(config, remote_id, target):
    if target not in {"Bearbeitet", "Spam", "Unzustellbar"} or not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", remote_id):
        raise MailboxError("INVALID_MOVE_TARGET")
    validity, uid = remote_id.split(":")
    with imap_connection(config, readonly=False) as connection:
        if uidvalidity(connection) != int(validity):
            raise MailboxError("IMAP_UIDVALIDITY_CHANGED")
        status, capabilities = connection.capability()
        if status != "OK" or b"MOVE" not in b" ".join(capabilities).upper().split():
            # Never use global EXPUNGE: it can delete other clients' messages.
            raise MailboxError("IMAP_MOVE_UNSUPPORTED")
        status, data = connection.uid("FETCH", uid, "(UID)")
        if status != "OK":
            raise MailboxError("IMAP_FETCH_FAILED")
        rows = b" ".join(row for row in data if isinstance(row, bytes))
        found = re.search(rb"\bUID (\d+)\b", rows)
        if not found:
            # A lost MOVE acknowledgement is not proof of success; show it.
            raise MailboxError("IMAP_MOVE_SOURCE_MISSING")
        if found[1].decode() != uid:
            raise MailboxError("IMAP_INVALID_FETCH")
        # Ask for the namespace delimiter; do not assume '/' on every server.
        status, listing = connection.list('""', '""')
        if status != "OK" or not listing or not isinstance(listing[0], bytes):
            raise MailboxError("IMAP_FOLDER_FAILED")
        match = re.match(rb'^\([^)]*\) "([^"\\])" ', listing[0])
        if not match or not 32 <= match[1][0] <= 126:
            raise MailboxError("IMAP_FOLDER_DELIMITER_UNSUPPORTED")
        destination = config["imap_folder"] + match[1].decode("ascii") + target
        quoted = imap_folder(destination)
        # STATUS uses an exact mailbox name (LIST would interpret wildcards).
        status, _ = connection.status(quoted, "(UIDVALIDITY)")
        if status != "OK":
            connection.create(quoted)
            status, _ = connection.status(quoted, "(UIDVALIDITY)")
            if status != "OK":
                raise MailboxError("IMAP_FOLDER_CREATE_FAILED")
        if connection.uid("STORE", uid, "+FLAGS.SILENT", r"(\Seen)")[0] != "OK":
            raise MailboxError("IMAP_MARK_READ_FAILED")
        if connection.uid("MOVE", uid, quoted)[0] != "OK":
            raise MailboxError("IMAP_MOVE_FAILED")


def process_one():
    now = utcnow()
    with SessionLocal() as db:
        settings = configuration(db, locked=True)
        config = settings.active if settings else None
        if not config or not config.get("incoming_enabled"):
            return False
        # Serialize provider mutations per mailbox, including folder creation.
        if (db.query(InboxMailboxAction.message_id).join(InboxMessage)
                .filter(InboxMessage.source_key == config["source_key"], InboxMailboxAction.state == "running",
                        InboxMailboxAction.lease_until > now).first()):
            return False
        row = (db.query(InboxMailboxAction).join(InboxMessage)
            .filter(InboxMessage.source_key == config["source_key"],
                    or_(InboxMailboxAction.state == "queued",
                        (InboxMailboxAction.state == "running") & (InboxMailboxAction.lease_until < now)),
                    or_(InboxMailboxAction.next_attempt_at.is_(None), InboxMailboxAction.next_attempt_at <= now))
            .order_by(InboxMessage.imported_at, InboxMailboxAction.message_id).with_for_update().first())
        if row is None:
            return False
        message = db.get(InboxMessage, row.message_id)
        message_id, remote_id, target = row.message_id, message.remote_id, row.target
        lease = str(uuid4())
        row.state, row.lease_id, row.lease_until = "running", lease, now + timedelta(minutes=10)
        row.attempts += 1
        db.commit()
    error = None
    try:
        if config["kind"] == "microsoft":
            GraphMailbox(config).mark_read_and_move(remote_id, target)
        else:
            imap_mark_read_and_move(config, remote_id, target)
    except Exception as exc:
        error = exc.code if isinstance(exc, MailboxError) else "MAILBOX_ACTION_FAILED"
    with SessionLocal() as db:
        row = db.query(InboxMailboxAction).filter_by(message_id=message_id, lease_id=lease).with_for_update().first()
        if row is None:
            return True
        row.lease_id, row.lease_until, row.error_code = None, None, error
        if error:
            permanent = error in {"IMAP_MOVE_UNSUPPORTED", "IMAP_UIDVALIDITY_CHANGED", "IMAP_MOVE_SOURCE_MISSING",
                                  "MESSAGE_FOLDER_CHANGED", "GRAPH_NOT_FOUND", "IMAP_FOLDER_DELIMITER_UNSUPPORTED"}
            row.state = "failed" if permanent or row.attempts >= 5 else "queued"
            row.next_attempt_at = utcnow() + timedelta(minutes=2)
        else:
            row.state, row.completed_at, row.next_attempt_at = "done", utcnow(), None
        db.commit()
    return True
