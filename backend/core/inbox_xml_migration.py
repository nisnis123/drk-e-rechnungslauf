"""Reconcile earlier separate XML copies without changing invoice data or mailbox originals."""
import base64
from hashlib import sha256

from sqlalchemy.orm import aliased, defer

from core.browser_sessions import get_configuration
from core.incoming_documents import require_intact_incoming
from core.mailbox_actions import complete_message
from core.mailbox_cases import OPEN, attach_xml_copies, message_documents
from core.mailbox_parse import invoice_digest
from core.provisioning import security_event
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMessage


def candidates(db, after=None, limit=25):
    """Keyset pagination so a permanent mismatch cannot starve the next message."""
    pdf, xml = aliased(InboxDocument), aliased(InboxDocument)
    query = db.query(InboxMessage.id).filter(
        InboxMessage.status.in_(['review', 'processed']),
        db.query(pdf.id).filter(pdf.message_id == InboxMessage.id, pdf.related_to.is_(None),
            pdf.media_type == 'application/pdf', pdf.error_code.is_(None),
            pdf.status.in_(OPEN | {'converted'})).exists(),
        db.query(xml.id).filter(xml.message_id == InboxMessage.id, xml.related_to.is_(None),
            xml.media_type == 'application/xml', xml.error_code.is_(None),
            xml.invoice_id.is_(None), xml.status.in_(OPEN | {'ignored'})).exists())
    if after:
        query = query.filter(InboxMessage.id > after)
    return [key for key, in query.order_by(InboxMessage.id).limit(limit)]


def embedded_xml(db, row):
    if row.invoice_id:
        invoice = db.get(Invoice, row.invoice_id)
        if (not invoice or invoice.is_outgoing or invoice.is_self_billed or invoice.document_format != 'incoming'
                or invoice.budget_id != row.budget_id or invoice.file_blob != row.content
                or (invoice.document_data or {}).get('mailbox_source_id', row.id) != row.id):
            return None
        try:
            require_intact_incoming(invoice)
        except ValueError:
            return None
        return invoice.xml_blob
    # An expired preview is never used as a validation result. Only recover
    # the immutable bytes when their digest matches the original import.
    payload = (row.check_cache or {}).get('payload') or {}
    if not payload.get('xml') or payload.get('input_sha256') != row.sha256:
        return None
    try:
        data = base64.b64decode(payload['xml'], validate=True)
    except (ValueError, TypeError):
        return None
    if sha256(data).hexdigest() in ((row.extracted or {}).get('original_hashes') or []):
        return data


def reconcile_message(db, message_id):
    """Read immutable sources first, then serialize with conversion and source changes."""
    rows = message_documents(db, message_id)
    versions = {r.id: (r.version, r.sha256, r.invoice_id) for r in rows}
    data = {}
    for row in rows:
        if row.error_code or row.media_type not in {'application/pdf', 'application/xml'}:
            continue
        if sha256(row.content).hexdigest() != row.sha256:
            db.rollback()
            return 0
        if row.related_to or not (row.extracted or {}).get('metadata'):
            continue
        if row.media_type == 'application/xml':
            data[row.id] = row.content
        elif row.status in OPEN or row.status == 'converted':
            data[row.id] = embedded_xml(db, row)
    db.rollback()
    # Do not parse XML or run subprocesses under database locks.
    digests = {key: invoice_digest(content) for key, content in data.items() if content}
    if len([v for v in digests.values() if v]) < 2:
        return 0

    get_configuration(db, locked=True)
    parents = {v[2] for v in versions.values() if v[2]}
    invoices = {r.id: r for r in db.query(Invoice).filter(Invoice.id.in_(parents)).order_by(
        Invoice.id).populate_existing().with_for_update()} if parents else {}
    message = db.query(InboxMessage).options(defer(InboxMessage.raw_message)).filter_by(
        id=message_id).populate_existing().with_for_update().first()
    if not message or message.status not in {'review', 'processed'}:
        return 0
    rows = db.query(InboxDocument).filter_by(message_id=message_id).order_by(
        InboxDocument.id).populate_existing().with_for_update().all()
    if versions != {r.id: (r.version, r.sha256, r.invoice_id) for r in rows}:
        return 0
    for row in rows:
        if row.id in data and sha256(row.content).hexdigest() != row.sha256:
            return 0
        if row.invoice_id and row.id in data and (
                row.invoice_id not in invoices or embedded_xml(db, row) != data[row.id]):
            return 0
    linked = attach_xml_copies(rows, historical_digests=digests)
    for pdf, xml, status in linked:
        security_event(db, 'inbox.xml_copy_linked', actor_type='system', target_id=xml.id,
                       details={'primary_id': pdf.id, 'invoice_id': pdf.invoice_id, 'previous_status': status,
                                'reason': 'Übereinstimmende XML-Ausfertigung derselben Nachricht nachträglich zugeordnet.'})
    if any(pdf.invoice_id for pdf, _, _ in linked):
        complete_message(db, message_id)
    return len(linked)
