"""Server-only, authenticated cache of a completed check of immutable bytes.

Not an approval: current access, revisions, human review and original integrity
are still checked at every command. Bump VERSION when validation rules change.
"""
import base64
import hashlib
import hmac
import json
from datetime import timedelta
from pathlib import PurePath
from core.browser_sessions import utcnow
from core.config import settings
from core.incoming_documents import IncomingDocument
from schema.e_invoice import DokumentPruefbericht

VERSION = 7  # Recheck pending originals with Mustang 2.27 and ZUGFeRD 2.6 rules.
MAX_AGE = timedelta(days=7)


def signature(payload):
    key = settings.CONFIG_ENCRYPTION_KEY
    if not key:
        raise ValueError('Application key missing')
    return hmac.new(key.encode(), b'incoming-check-cache/v1\0' + json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode(), hashlib.sha256).hexdigest()


def pack(checked):
    payload = dict(version=VERSION, stored_at=utcnow().isoformat(), filename=checked.filename,
        input_sha256=hashlib.sha256(checked.original).hexdigest(), suffix=checked.suffix,
        xml=base64.b64encode(checked.xml).decode() if checked.xml else None,
        metadata=checked.metadata, report=checked.report, kind=checked.kind, pdf_hints=checked.pdf_hints)
    return {'payload': payload, 'signature': signature(payload)}


def unpack(cache, content, filename):
    try:
        from datetime import datetime
        payload = cache['payload']
        if not hmac.compare_digest(cache['signature'], signature(payload)) or payload['version'] != VERSION:
            return None
        age = utcnow() - datetime.fromisoformat(payload['stored_at'])
        digest = hashlib.sha256(content).hexdigest()
        if (not timedelta(0) <= age <= MAX_AGE or digest != payload['input_sha256']
                or PurePath(filename.lower()).suffix != payload['suffix']):
            return None
        report = DokumentPruefbericht.model_validate(payload['report']).model_dump(mode='json')
        if report['input_sha256'] != digest or report['status'] == 'fehler':
            return None
        xml = base64.b64decode(payload['xml'], validate=True) if payload['xml'] else None
        return IncomingDocument(content, payload['filename'], payload['suffix'], xml,
                                payload['metadata'], report, payload['kind'], payload.get('pdf_hints'))
    except (ValueError, TypeError, KeyError):
        return None


def read(db, document_id, content, filename):
    from models.mailbox import InboxDocument
    row = db.get(InboxDocument, document_id)
    result = unpack(row.check_cache, content, filename) if row else None
    db.rollback()  # Never retain locks or snapshots across a document-service call.
    return result
