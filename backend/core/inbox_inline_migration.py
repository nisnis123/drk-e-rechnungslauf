"""Reclassify old MIME inline images without touching invoices or originals."""
import hashlib
from sqlalchemy import or_
from sqlalchemy.orm import defer
from core.mailbox_parse import parse_message
from core.mailbox_connections import MailboxError
from core.browser_sessions import utcnow, get_configuration
from core.provisioning import security_event
from models.mailbox import InboxDocument, InboxMessage


def reconcile_inline_images(db, limit=50):
    # Own the initial read transaction. Parsing must finish outside business
    # locks, in the same restricted subprocess as normal mailbox ingestion.
    candidates = db.query(InboxDocument.id, InboxDocument.message_id).filter(
        or_(InboxDocument.media_type.startswith('image/'),
            InboxDocument.filename.ilike('%.gif'), InboxDocument.filename.ilike('%.svg'),
            InboxDocument.filename.ilike('%.webp')),
        InboxDocument.invoice_id.is_(None), InboxDocument.status.in_(['new', 'assigned', 'quarantined']),
        or_(InboxDocument.extracted['inline_checked'].as_boolean().is_(None),
            InboxDocument.extracted['inline_checked'].as_boolean().is_(False))).order_by(
                InboxDocument.message_id, InboxDocument.id).limit(limit).all()
    db.rollback()
    parsed = {}
    for message_id in dict.fromkeys(r.message_id for r in candidates):
        raw = db.query(InboxMessage.raw_message).filter_by(id=message_id).scalar()
        db.rollback()
        if raw is None:
            continue
        digest = hashlib.sha256(raw).hexdigest()
        try:
            hashes = {d['sha256'] for d in parse_message(raw)['documents'] if d.get('inline_image')}
        except MailboxError:
            hashes = set()
        parsed[message_id] = digest, hashes
    if not parsed:
        return 0
    get_configuration(db, locked=True)
    count = 0
    for message_id, (digest, hashes) in parsed.items():
        message = db.query(InboxMessage).filter_by(id=message_id).with_for_update().first()
        if not message or hashlib.sha256(message.raw_message or b'').hexdigest() != digest:
            continue
        ids = [r.id for r in candidates if r.message_id == message_id]
        for row in db.query(InboxDocument).options(defer(InboxDocument.content)).filter(
                InboxDocument.id.in_(ids)).populate_existing().with_for_update():
            if row.invoice_id or row.status not in {'new', 'assigned', 'quarantined'}:
                continue
            inline = row.sha256 in hashes
            row.extracted = {**(row.extracted or {}), 'inline_checked': True, 'inline_image': inline}
            if inline:
                row.status = 'ignored'
                row.version += 1
                row.modified_at = utcnow()
                security_event(db, 'inbox.inline_image_classified', actor_type='system', target_id=row.id,
                               details={'reason': 'Eingebettetes Mailbild; Original bleibt erhalten.'})
                count += 1
    return count
