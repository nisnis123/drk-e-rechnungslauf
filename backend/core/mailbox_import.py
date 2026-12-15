"""Durable, replayable, read-only ingestion. Mailbox writes run separately."""
import base64
import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
import json
import re
from uuid import uuid4

from sqlalchemy import and_
from fastapi import HTTPException

from core.browser_sessions import utcnow, get_configuration
from core.local_ai import configuration as ai_configuration, candidates, classify, apply_classification
from core.config import settings
from core.mailbox_connections import MailboxError, imap_connection, uidvalidity
from core.mailbox_graph import GraphMailbox
from core.mailbox_mime import plain
from core.mailbox_parse import parse_message
from core.incoming_documents import check_incoming
from core.mailbox_state import configuration
from core.secrets import decrypt, encrypt, secret_hash
from database import SessionLocal
from models.budget import Budget
from models.mailbox import InboxDocument, InboxMessage, InboxRule, MailboxCursor


def acquire():
    with SessionLocal() as db:
        row = configuration(db, locked=True)
        config = row.active if row else None
        if not config or not config["incoming_enabled"]:
            return None
        cursor = db.query(MailboxCursor).filter_by(source_key=config["source_key"]).with_for_update().first()
        if cursor is None:
            raise MailboxError("IMPORT_CURSOR_MISSING")
        now = utcnow()
        if (cursor.lease_until and cursor.lease_until > now) or (cursor.next_poll_at and cursor.next_poll_at > now):
            return None
        from core.budget_year import ensure_year, follow_rules, today
        if not ensure_year(db):
            follow_rules(db, today().year)
        lease = str(uuid4())
        cursor.lease_id, cursor.lease_until = lease, now + timedelta(minutes=5)
        checkpoint = decrypt(cursor.cursor_encrypted) if cursor.cursor_encrypted else None
        db.commit()
        return config, lease, checkpoint


def held(db, config, lease):
    row = configuration(db, locked=True)
    if not row or not row.active or row.active["revision"] != config["revision"] or not row.active["incoming_enabled"]:
        raise MailboxError("IMPORT_CONFIGURATION_CHANGED")
    cursor = db.query(MailboxCursor).filter_by(source_key=config["source_key"]).with_for_update().first()
    if not cursor or cursor.lease_id != lease or not cursor.lease_until or cursor.lease_until < utcnow():
        raise MailboxError("IMPORT_LEASE_LOST")
    cursor.lease_until = utcnow() + timedelta(minutes=5)
    return cursor


def renew(config, lease):
    with SessionLocal() as db:
        held(db, config, lease)
        db.commit()


def already_imported(config, lease, remote_id):
    from models.retention import DeletedMailboxMessage
    with SessionLocal() as db:
        held(db, config, lease)
        found = db.query(InboxMessage.id).filter(
            InboxMessage.source_key == config["source_key"], InboxMessage.remote_key == secret_hash(remote_id),
            InboxMessage.status != "parsing").first() is not None
        found = found or db.get(DeletedMailboxMessage, (config["source_key"], secret_hash(remote_id))) is not None
        db.commit()
        return found


def store(config, lease, remote_id, raw=None, *, error_code=None, subject=None, received_at=None):
    """Persist the original before parsing; checkpoints advance only afterwards."""
    with SessionLocal() as db:
        held(db, config, lease)
        from models.retention import DeletedMailboxMessage
        if db.get(DeletedMailboxMessage, (config["source_key"], secret_hash(remote_id))) is not None:
            db.commit()
            return None
        message = db.query(InboxMessage).filter_by(
            source_key=config["source_key"], remote_key=secret_hash(remote_id)).with_for_update().first()
        if message and message.status != "parsing":
            db.commit()
            return message.id
        if message is None:
            message = InboxMessage(id=str(uuid4()), source_key=config["source_key"],
                remote_key=secret_hash(remote_id), remote_id=remote_id, subject=plain(subject, 500),
                received_at=received_at, imported_at=utcnow(), raw_message=raw,
                raw_sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,
                status="parsing" if raw is not None else "quarantined", error_code=error_code)
            db.add(message)
        message_id, original = message.id, message.raw_message
        db.commit()
    if original is None:
        return message_id
    try:
        parsed = parse_message(original)
    except MailboxError as error:
        parsed = None
        error_code = error.code
    if parsed is not None:
        # Never hold DB locks while untrusted document tools run. Renew the
        # mailbox lease before each bounded call; the original is already safe.
        for item in parsed["documents"]:
            if item["error_code"] or item.get('inline_image'):
                continue
            renew(config, lease)
            content = base64.b64decode(item["content_base64"], validate=True)
            if hashlib.sha256(content).hexdigest() != item["sha256"]:
                raise MailboxError("PARSE_CONTENT_MISMATCH")
            try:
                checked = asyncio.run(check_incoming(content, item["filename"]))
                item["checked"] = checked.preview()
                item["metadata"] = checked.metadata
                from core.incoming_check_cache import pack
                item['check_cache'] = pack(checked)
                # Only validated, complete business data drives auto-assignment.
                item["buyer_reference"] = checked.metadata.get("kundennummer") if checked.structured else None
            except HTTPException as exc:
                item["validation_error"] = "DOCUMENT_CHECK_UNAVAILABLE"
                item["buyer_reference"] = None
                if exc.status_code in {400, 413, 422}:
                    item["error_code"] = "DOCUMENT_REJECTED"
            if (not item["error_code"] and not item.get("validation_error")
                    and (not item.get("metadata") or item.get("checked", {}).get("structured"))):
                with SessionLocal() as snapshot:
                    ai = ai_configuration(get_configuration(snapshot))
                    choices = candidates(snapshot) if ai.assignment_enabled else []
                    rule_matches = matching_rules(snapshot, parsed["sender"], item["buyer_reference"])
                if ai.assignment_enabled and ai.digest and not rule_matches:
                    renew(config, lease)
                    item["ai_assignment"] = asyncio.run(classify(content, item["filename"],
                        item.get("metadata"), ai, choices))
    with SessionLocal() as db:
        # Same lock ordering as admin changes: identity/settings before mailbox.
        ai_config = get_configuration(db, locked=True)
        # Supplier reversals now mutate existing invoices. Lock these parents
        # before the mailbox, matching workflow and delivery-resolution order.
        if parsed is not None:
            from core.incoming_cancellation import references,is_correction
            from models.invoice import Invoice
            numbers = set()
            for item in parsed['documents']:
                metadata = item.get('metadata') or {}
                refs = references(metadata)
                if is_correction(metadata) and len(refs) == 1 and refs[0].get('nummer'):
                    numbers.add(refs[0]['nummer'])
            if numbers:
                db.query(Invoice.id).filter(Invoice.is_outgoing.is_(False),Invoice.invoice_number.in_(numbers)).order_by(Invoice.id).with_for_update().all()
        from core.failed_delivery import match_report, attach_report
        report = (parsed or {}).get('delivery_report')
        failed_invoice = match_report(db, report, config.get('address', ''))
        held(db, config, lease)
        message = db.query(InboxMessage).filter_by(id=message_id).with_for_update().one()
        if message.status != "parsing":
            db.commit()
            return message_id
        if parsed is None:
            message.status, message.error_code = "quarantined", error_code
        else:
            message.subject, message.sender = parsed["subject"], parsed["sender"]
            message.message_id, message.preview_text = parsed["message_id"], parsed["preview_text"]
            message.status = "review" if parsed["documents"] else "no_documents"
            message.error_code = parsed["errors"][0] if parsed["errors"] else None
            if failed_invoice:
                attach_report(db, failed_invoice, message, report)
            if report is not None:
                db.commit()
                return message_id
            for item in parsed["documents"]:
                content = base64.b64decode(item["content_base64"], validate=True)
                if hashlib.sha256(content).hexdigest() != item["sha256"]:
                    raise MailboxError("PARSE_CONTENT_MISMATCH")
                doc = InboxDocument(id=str(uuid4()), message_id=message.id, filename=item["filename"],
                    media_type=item["media_type"], sha256=item["sha256"], content=content,
                    status="ignored" if item.get('inline_image') else "quarantined" if item["error_code"] else "new", error_code=item["error_code"],
                    extracted={"buyer_reference": item["buyer_reference"], "metadata": item.get("metadata"),
                               "inline_image": bool(item.get('inline_image')),
                               "validation_report": item.get("checked", {}).get("pruefbericht"),
                               "validation_error": item.get("validation_error")},
                    check_cache=item.get('check_cache'), created_at=utcnow(), modified_at=utcnow())
                # Sender headers are untrusted. These rules classify documents;
                # they never authorize invoices, approvals or payments.
                rules = matching_rules(db, message.sender, item["buyer_reference"]) if not item["error_code"] and not item.get('inline_image') else []
                if len(rules) == 1:
                    doc.budget_id, doc.assignment_rule_id, doc.status = rules[0].budget_id, rules[0].id, "assigned"
                elif not rules and item.get("ai_assignment") and not doc.error_code:
                    result = apply_classification(db, ai_config, doc, item["ai_assignment"])
                    from core.provisioning import security_event
                    security_event(db, "inbox.ai_classified", target_id=doc.id,
                                   details={"status": result["status"], "budget_id": doc.budget_id,
                                            "model": result["model"], "digest": result["digest"],
                                            "prompt_version": result["prompt_version"]})
                db.add(doc)
            db.flush()
            from core.mailbox_cases import auto_group, message_documents
            auto_group(message_documents(db, message_id))
            from core.incoming_cancellation import import_cancellations
            import_cancellations(db,message_documents(db,message_id))
        db.commit()
    return message_id



def matching_rules(db, sender, reference):
    if not sender or not reference:
        return []
    from core.budget_year import available
    rules = db.query(InboxRule).join(Budget, Budget.id == InboxRule.budget_id).filter(
        InboxRule.active.is_(True), InboxRule.sender == sender.casefold(),
        InboxRule.buyer_reference == reference, available()).all()
    return [r for r in rules if r.sender == sender.casefold() and r.buyer_reference == reference]


def graph_page(config, lease, checkpoint):
    client = GraphMailbox(config)
    try:
        messages, target, complete = client.delta_page(checkpoint)
    except MailboxError as error:
        if error.code != "GRAPH_CURSOR_EXPIRED":
            raise
        messages, target, complete = client.delta_page()
    for item in messages:
        # Deletions/read-state changes never remove local evidence.
        if item.get("@removed") or already_imported(config, lease, item["id"]):
            continue
        renew(config, lease)
        try:
            raw = client.mime(item["id"])
        except MailboxError as error:
            if error.code not in {"GRAPH_NOT_FOUND", "MESSAGE_TOO_LARGE"}:
                raise
            store(config, lease, item["id"], error_code=error.code, subject=item.get("subject"))
        else:
            received = None
            try:
                received = datetime.fromisoformat(item["receivedDateTime"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
            except (KeyError, ValueError, TypeError):
                pass
            store(config, lease, item["id"], raw, received_at=received)
    return target, complete


def imap_page(config, lease, checkpoint):
    with imap_connection(config) as connection:
        validity = uidvalidity(connection)
        try:
            next_uid = int(connection.response("UIDNEXT")[1][0])
            if not 1 <= next_uid <= 4294967295:
                raise ValueError
        except (TypeError, ValueError, IndexError):
            raise MailboxError("IMAP_UIDNEXT_MISSING") from None
        last = checkpoint.get("last_uid", 0) if isinstance(checkpoint, dict) and checkpoint.get("validity") == validity else 0
        if type(last) is not int or not 0 <= last <= 4294967295:
            raise MailboxError("IMAP_INVALID_CURSOR")
        target = min(last + 500, next_uid - 1)
        if target <= last:
            return {"validity": validity, "last_uid": last}, True
        since = datetime.fromisoformat(config["import_since"])
        months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        date = f"{since.day:02d}-{months[since.month - 1]}-{since.year}"
        status, data = connection.uid("SEARCH", None, "UID", f"{last + 1}:{target}", "SINCE", date)
        if status != "OK" or not data or not isinstance(data[0], bytes) or len(data[0]) > 6000:
            raise MailboxError("IMAP_SEARCH_FAILED")
        try:
            uids = sorted(set(int(value) for value in data[0].split()))
        except ValueError:
            raise MailboxError("IMAP_INVALID_UID") from None
        if any(uid <= last or uid > target for uid in uids) or len(uids) > 500:
            raise MailboxError("IMAP_INVALID_UID")
        batch = uids[:20]
        for uid in batch:
            remote_id = f"{validity}:{uid}"
            if already_imported(config, lease, remote_id):
                continue
            renew(config, lease)
            status, data = connection.uid("FETCH", str(uid), "(UID RFC822.SIZE)")
            if status != "OK":
                raise MailboxError("IMAP_FETCH_FAILED")
            meta = b" ".join(value for value in data if isinstance(value, bytes))
            found_uid = re.search(rb"\bUID (\d+)\b", meta)
            size = re.search(rb"\bRFC822.SIZE (\d+)\b", meta)
            if not meta:
                store(config, lease, remote_id, error_code="IMAP_MESSAGE_GONE")
                continue
            if not found_uid or int(found_uid[1]) != uid or not size:
                raise MailboxError("IMAP_INVALID_FETCH")
            if int(size[1]) > settings.MAX_MAIL_MESSAGE_SIZE:
                store(config, lease, remote_id, error_code="MESSAGE_TOO_LARGE")
                continue
            status, data = connection.uid("FETCH", str(uid), "(UID BODY.PEEK[])")
            literals = [value for value in data if isinstance(value, tuple)]
            if status != "OK":
                raise MailboxError("IMAP_FETCH_FAILED")
            if not literals:
                store(config, lease, remote_id, error_code="IMAP_MESSAGE_GONE")
                continue
            found_uid = re.search(rb"\bUID (\d+)\b", literals[0][0])
            if len(literals) != 1 or not found_uid or int(found_uid[1]) != uid or not isinstance(literals[0][1], bytes):
                raise MailboxError("IMAP_INVALID_FETCH")
            raw = literals[0][1]
            if len(raw) > settings.MAX_MAIL_MESSAGE_SIZE:
                store(config, lease, remote_id, error_code="MESSAGE_TOO_LARGE")
            else:
                store(config, lease, remote_id, raw)
        # Do not skip remaining UIDs when a bounded batch stops early.
        position = batch[-1] if len(uids) > len(batch) else target
        return {"validity": validity, "last_uid": position}, position >= next_uid - 1


def poll_one():
    acquired = acquire()
    if not acquired:
        return False
    config, lease, checkpoint = acquired
    try:
        result, complete = (graph_page if config["kind"] == "microsoft" else imap_page)(config, lease, checkpoint)
        # Validate our own serializable cursor before encrypting it.
        if len(json.dumps(result)) > 20000:
            raise MailboxError("IMPORT_CURSOR_LIMIT")
        with SessionLocal() as db:
            cursor = held(db, config, lease)
            cursor.cursor_encrypted = encrypt(result)
            cursor.lease_id, cursor.lease_until = None, None
            cursor.last_error_code, cursor.last_success_at = None, utcnow()
            cursor.next_poll_at = utcnow() + timedelta(seconds=60 if complete else 2)
            db.commit()
    except Exception as error:
        with SessionLocal() as db:
            # A replaced lease/configuration belongs to another worker.
            cursor = db.query(MailboxCursor).filter_by(source_key=config["source_key"], lease_id=lease).with_for_update().first()
            if cursor:
                cursor.lease_id, cursor.lease_until = None, None
                cursor.last_error_code = error.code if isinstance(error, MailboxError) else "IMPORT_FAILED"
                cursor.next_poll_at = utcnow() + timedelta(minutes=2)
                db.commit()
    return True
