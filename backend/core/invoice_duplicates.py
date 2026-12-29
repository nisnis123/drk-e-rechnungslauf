"""Compare incoming invoices without fetching originals or trusting client decisions."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from email.utils import parseaddr
from hashlib import sha256
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import or_
from sqlalchemy.orm import load_only

from core.access import FINANCE_ROLES, finance_org_ids, roles_for
from core.audit_display import actor_label
from core.browser_sessions import utcnow
from core.budget_distribution import amounts, scope
from core.invoice_identity import digest, match_number, normalized, number_identity, IDENTITY_FIELDS
from core.invoice_ids import InvoiceId
from core.duplicate_lines import line_keys, overlap
from core.mailbox_cases import OPEN
from models.audit import AuditEvent
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus
from models.mailbox import InboxDocument, InboxMessage

FIELDS = ('invoice_number', 'supplier_name', 'supplier_address', 'supplier_zip_code',
          'supplier_city', 'supplier_country', 'vat_id', 'tax_number', 'amount', 'currency', 'invoice_date')


class DuplicateProbe(BaseModel):
    model_config = ConfigDict(extra='ignore', str_max_length=255)
    invoice_id: InvoiceId | None = None
    document_id: str | None = Field(None, max_length=36)
    hashes: list[str] = Field(default_factory=list, max_length=2)
    lines: list[str] = Field(default_factory=list, max_length=1000)
    order: str | None = None
    seller: str | None = None
    invoice_number: str | None = None
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_zip_code: str | None = None
    supplier_city: str | None = None
    supplier_country: str | None = None
    vat_id: str | None = None
    tax_number: str | None = None
    amount: str | float | None = None
    currency: str | None = None
    invoice_date: str | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    kind: Literal['retry', 'correction', 'independent', 'supplier', 'request']
    reason: str = Field(min_length=10, max_length=1000)

    @field_validator('reason')
    @classmethod
    def clean(cls, value):
        if any(ord(c) < 32 and c not in '\n\r\t' for c in value):
            raise ValueError('Unzulässige Steuerzeichen.')
        return value


def money(raw):
    try:
        value = Decimal(str(raw).replace(',', '.'))
        if not value.is_finite() or value.copy_abs() >= Decimal('1e18'):
            return None
        cents = value.quantize(Decimal('0.01'))
        if cents != value:
            return None  # Rounding must not create evidence that amounts match.
        return format(cents, '.2f') if cents else '0.00'
    except (InvalidOperation, ValueError):
        return None


def domain(sender):
    value = parseaddr(sender or '')[1].lower().rpartition('@')[2]
    return value if '.' in value else None


def source(values, hashes=(), *, invoice_id=None, sender=None, metadata=None):
    metadata = metadata or {}
    data = {field: values.get(field) for field in FIELDS}
    for field, value in data.items():
        if isinstance(value, str):
            data[field] = value.strip() or None
    data.update(amount=money(data['amount']), currency=(data['currency'] or '').upper(),
                invoice_date=str(data['invoice_date'] or '')[:10],
                lines=line_keys(metadata), order=normalized(metadata.get('bestellnummer')),
                seller=normalized(metadata.get('lieferant_id')),
                hashes=sorted({h for h in hashes if h and len(h) == 64}),
                id=invoice_id, domain=domain(sender))
    return data


def invoice_source(invoice):
    hashes = [getattr(invoice, key, None) for key in ('match_file', 'match_xml')]
    return source({k: getattr(invoice, k) for k in FIELDS}, hashes, invoice_id=invoice.id,
                  metadata=(invoice.document_data or {}).get('metadata'))


def mail_source(row, sender):
    from core.incoming_documents import suggested_fields
    metadata = (row.extracted or {}).get('metadata') or {}
    report = (row.extracted or {}).get('validation_report') or {}
    xml_hash = (report.get('embedded_xml_report') or {}).get('input_sha256')
    values = suggested_fields(metadata) or (row.extracted or {}).get('pdf_hints') or {}
    return source(values, [row.sha256, xml_hash, *((row.extracted or {}).get('original_hashes') or [])], invoice_id=row.invoice_id,
                  sender=sender, metadata=metadata)


def inbox_matches(visible, sources, roots):
    # Unconverted entries are informational: the first legitimate copy can
    # enter the workflow. Subsequent copies then match the saved invoice.
    numbers = {match_number(v['invoice_number']) for v in sources.values() if v['invoice_number']}
    hashes = {h for v in sources.values() for h in v['hashes']}
    if not numbers and not hashes:
        return {}
    rows = visible.join(InboxMessage, InboxDocument.message_id == InboxMessage.id).with_entities(
        InboxDocument.id, InboxDocument.related_to, InboxDocument.filename, InboxDocument.extracted,
        InboxDocument.sha256, InboxDocument.invoice_id, InboxDocument.created_at, InboxDocument.status,
        InboxMessage.sender).filter(InboxDocument.invoice_id.is_(None), InboxDocument.error_code.is_(None),
            InboxDocument.status.in_(OPEN),
            or_(InboxDocument.match_number.in_(numbers), InboxDocument.sha256.in_(hashes))).order_by(
                InboxDocument.created_at, InboxDocument.id)
    entries = defaultdict(list)
    for row in rows:
        if (row.extracted or {}).get('case_role') == 'supporting':
            continue
        other = mail_source(row, row.sender)
        root = row.related_to or row.id
        for key, current in sources.items():
            if roots.get(key) == root or any(d['id'] == root for d in entries[key]):
                continue
            kind = evidence(current, other)
            if kind:
                entries[key].append(dict(id=root, filename=row.filename, created_at=row.created_at,
                    status=row.status, evidence=kind, invoice_number=other['invoice_number'],
                    supplier_name=other['supplier_name'], amount=other['amount'], currency=other['currency'],
                    invoice_date=other['invoice_date'], order=other['order'], lines=len(other['lines']),
                    line_match=overlap(current['lines'], other['lines'], (row.extracted or {}).get('metadata'))))
    return entries


def from_intake(record, files, *, invoice_id=None, sender=None):
    return source(record.model_dump(), [digest(files['file_blob']), digest(files['xml_blob'])],
                  invoice_id=invoice_id, sender=sender, metadata=files['document_fields']['document_data'].get('metadata'))


def evidence(current, other):
    if set(current['hashes']).intersection(other['hashes']):
        return 'file'
    same_number = bool(current['invoice_number'] and match_number(current['invoice_number']) == match_number(other['invoice_number']))
    same_supplier = False
    # A conflict in the same kind of fiscal identifier outranks a name or mail domain.
    for field in ('vat_id', 'tax_number'):
        left, right = (''.join(normalized(row[field]).split()) for row in (current, other))
        if left and right:
            if left != right:
                return None
            same_supplier = True
            break
    left, right = (normalized(item['supplier_name']) for item in (current, other))
    left, right = (''.join(c for c in text if c.isalnum()) for text in (left, right))
    same_supplier |= bool(left and left == right)
    same_order = bool(current['order'] and current['order'] == other['order'])
    if same_number and same_supplier:
        return 'supplier'
    if same_number and same_order and current['seller'] and current['seller'] == other['seller']:
        return 'reference'
    if not same_number:
        if same_supplier and same_order and current['invoice_date'] and current['invoice_date'] == other['invoice_date']:
            counts = overlap(current['lines'], other['lines'])
            if counts and counts['common'] >= 2 and counts['common'] * 3 >= 2 * max(counts['current'], counts['other']):
                return 'positions'
        return None
    if (current['domain'] and current['domain'] == other['domain'] and current['amount'] is not None and current['currency']
            and current['amount'] == other['amount'] and current['currency'] == other['currency']):
        return 'domain'
    return None


def public_review(review, restricted):
    if not review:
        return None
    return {k: review[k] for k in ('kind', 'at', 'actor')} | {
        'reason': None if restricted else review['reason']}


def readable_reviews(db, token, events):
    """Resolve rights again for historical reasons that may identify another invoice."""
    ids = {i for event in events for i in ((event.data or {}).get('duplicate_review') or {}).get('ids', [])}
    if not ids or roles_for(token) & FINANCE_ROLES:
        return ids
    budgets = [i for i, in db.query(Budget.id).filter(Budget.org_unit_id.in_(finance_org_ids(db, token)))]
    return {i for i, in db.query(Invoice.id).filter(Invoice.id.in_(ids), scope(budgets))}


def state(invoice):
    if invoice.status == InvoiceStatus.REJECTED:
        return 'rejected'
    if invoice.is_paid or invoice.status == InvoiceStatus.ARCHIVED:
        return 'paid'
    return 'open'


def identity(item):
    return number_identity(is_outgoing=False, **{k: item[k] for k in IDENTITY_FIELDS if k in item})


def reports(db, token, sources, reviews=None):
    """One bounded set of queries per inbox page. No invoice or message blobs."""
    reviews = reviews or {}
    numbers = {match_number(v['invoice_number']) for v in sources.values() if v['invoice_number']}
    hashes = {h for v in sources.values() for h in v['hashes']}
    linked = {i for review in reviews.values() if review for i in review.get('ids', [])}
    dates = set()
    for item in sources.values():
        if item['order'] and item['lines'] and item['invoice_date']:
            try:
                dates.add(datetime.strptime(item['invoice_date'], '%Y-%m-%d'))
            except ValueError:
                pass
    if not (numbers or hashes or linked or dates):
        return {}
    candidates = db.query(Invoice).options(load_only(
        *(getattr(Invoice, key) for key in FIELDS), Invoice.id, Invoice.match_number,
        Invoice.match_file, Invoice.match_xml, Invoice.status, Invoice.payment_date, Invoice.budget_id,
        Invoice.created_at, Invoice.payment_amount, Invoice.cash_paid_amount, Invoice.number_identity,
        Invoice.document_data)).filter(Invoice.is_outgoing.is_(False), Invoice.is_self_billed.is_(False),
            or_(Invoice.match_number.in_(numbers), Invoice.match_file.in_(hashes),
                Invoice.match_xml.in_(hashes), Invoice.id.in_(linked), Invoice.invoice_date.in_(dates))).all()
    if not candidates:
        return {}
    ids = {c.id for c in candidates} | {v['id'] for v in sources.values() if v['id']}
    domains = {key: domain(sender) for key, sender in db.query(InboxDocument.invoice_id, InboxMessage.sender)
               .join(InboxMessage, InboxDocument.message_id == InboxMessage.id).filter(InboxDocument.invoice_id.in_(ids))}
    # Background review checks the same fingerprint without disclosing any matches.
    global_access = token is not None and bool(roles_for(token) & FINANCE_ROLES)
    visible = set() if global_access or token is None else {b for b, in db.query(Budget.id).filter(
        Budget.org_unit_id.in_(finance_org_ids(db, token)))}
    accessible = {c.id for c in candidates if global_access or visible.intersection(amounts(c))}
    rejected = [c.id for c in candidates if c.id in accessible and state(c) == 'rejected']
    declines = {}
    if rejected:
        for event in db.query(AuditEvent).filter(AuditEvent.entity_type == 'invoice',
                AuditEvent.entity_id.in_(rejected), AuditEvent.action.in_(
                ['workflow.declined', 'invoice.delete_invoice'])).order_by(AuditEvent.id):
            declines[event.entity_id] = (event.data.get('action_comment') or event.data.get('reason') or
                ('Zurückgezogen' if event.action == 'invoice.delete_invoice' else None), event.created_at)
    index = defaultdict(set)
    by_id = {}
    for c in candidates:
        other = invoice_source(c)
        other['domain'] = domains.get(c.id)
        by_id[c.id] = (c, other)
        for key in (c.match_number, c.match_file, c.match_xml, other['invoice_date']):
            if key:
                index[key].add(c.id)
    result = {}
    for key, current in sources.items():
        current['domain'] = current['domain'] or domains.get(current['id'])
        saved = reviews.get(key) or {}
        prior = set(saved.get('ids', []))
        nearby = prior.union(index[match_number(current['invoice_number'])], *(index[h] for h in current['hashes']))
        if current['order'] and current['lines']:
            nearby.update(index[current['invoice_date']])
        hits = []
        for candidate in sorted(nearby.intersection(by_id) - {current['id']}):
            c, other = by_id[candidate]
            kind = evidence(current, other)
            if kind or c.id in prior:
                hits.append((c, other, kind or 'history'))
        if not hits:
            continue
        hits.sort(key=lambda hit: {'paid': 0, 'open': 1, 'rejected': 2}[state(hit[0])])
        matches, signature, restricted, hard = [], [], False, False
        for c, other, kind in hits:
            signature.append((other, state(c), c.payment_date, money(c.payment_amount), money(c.cash_paid_amount)))
            if c.id not in accessible:
                restricted = True
                continue
            hard |= state(c) != 'rejected' and (kind == 'file' or bool(c.number_identity and c.number_identity == identity(current)))
            reason, declined_at = declines.get(c.id, (None, None))
            matches.append(dict(id=c.id, status=state(c), evidence=kind,
                invoice_number=c.invoice_number, supplier_name=c.supplier_name, amount=other['amount'],
                currency=other['currency'], invoice_date=other['invoice_date'], created_at=c.created_at,
                payment_date=c.payment_date, paid_amount=money(c.cash_paid_amount if c.cash_paid_amount is not None
                    else c.payment_amount if c.payment_amount is not None else c.amount) if state(c) == 'paid' else None,
                declined_at=declined_at, reason=reason,
                order=other['order'], lines=len(other['lines']),
                line_match=overlap(current['lines'], other['lines'], (c.document_data or {}).get('metadata')),
                same_seller=bool(current['seller'] and current['seller'] == other['seller']),
                same_domain=bool(current['domain'] and current['domain'] == other['domain'])))
        # Do not include an unsaved invoice's future primary key. Compare the full
        # reviewed input and every match, including its current settlement status.
        payload = [{k: v for k, v in current.items() if k != 'id'}, signature]
        fingerprint = sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
        valid = saved.get('fingerprint') == fingerprint and saved.get('kind') != 'request'
        allowed = [] if hard or restricted else ['independent']
        if allowed and all(m['evidence'] == 'domain' for m in matches):
            allowed = ['supplier'] if current['supplier_name'] else []
        elif allowed and all(m['status'] == 'rejected' for m in matches):
            allowed = ['retry', 'correction'] + ([] if any(m['evidence'] == 'file' for m in matches) else allowed)
        result[key] = dict(matches=matches, restricted=restricted, hard=hard, fingerprint=fingerprint,
            choices=allowed, blocked=not valid, review=public_review(saved, restricted),
            current={k: current[k] for k in ('invoice_number','supplier_name','amount','currency','invoice_date','order')}
                    | {'lines': len(current['lines'])})
    return result


def check(db, token, data, invoice=None):
    return reports(db, token, {0: data}, {0: invoice.duplicate_review if invoice else None}).get(0)


def for_invoice(db, token, invoice):
    if invoice.is_outgoing or invoice.is_self_billed:
        return None
    return check(db, token, invoice_source(invoice), invoice)


def can_review(db, token, invoice, actor):
    from core.access import responsible_org_ids
    from models.workflows import Workflows
    from workflows.action_validaton_utils import ActionValidationUtils
    if invoice.is_archived or invoice.is_paid or invoice.status == InvoiceStatus.REJECTED:
        return False
    if roles_for(token) & FINANCE_ROLES:
        return True
    if (invoice.duplicate_review or {}).get('kind') == 'request':
        return False
    if db.query(Budget.id).filter(Budget.id.in_(list(amounts(invoice))),
            Budget.org_unit_id.in_(responsible_org_ids(db, actor))).first():
        return True
    from processes.rules import current_step
    step = current_step(db, invoice.id)
    if not step:
        return False
    return ActionValidationUtils(db=db, user_id=actor, invoice=invoice, workflow_step=step,
        treasurer=False, roles=roles_for(token)).validate_step_permissions(approving=False)[0]


def review_value(db, actor, report, decision, *, allow_request=False):
    if not report or decision.fingerprint != report['fingerprint']:
        raise HTTPException(409, 'Die Dublettentreffer haben sich geändert. Bitte erneut vergleichen.')
    if decision.kind not in report['choices'] and not (allow_request and decision.kind == 'request'):
        raise HTTPException(409, 'Diese Entscheidung ist für den Dublettentreffer nicht zulässig.')
    return dict(**decision.model_dump(), actor=actor_label(db, actor), actor_id=actor, at=utcnow().isoformat(),
                ids=[m['id'] for m in report['matches']])


def intake(db, token, actor, data, decision, invoice=None):
    if (invoice and (invoice.duplicate_review or {}).get('kind') == 'request'
            and not roles_for(token) & FINANCE_ROLES):
        raise HTTPException(409, 'Bitte erst die Klärung durch Sekretariat oder Kasse abwarten.')
    report = check(db, token, data, invoice)
    if decision:
        return review_value(db, actor, report, decision)
    if report and report['blocked']:
        if report['hard']:
            raise HTTPException(409, 'Die Rechnung ist für diesen Lieferanten bereits erfasst oder das Original liegt bereits vor. Bitte den vorhandenen Vorgang verwenden.')
        raise HTTPException(409, 'Mögliche Dublette. Bitte vor der Übernahme die Treffer prüfen und die Entscheidung begründen.')
    return invoice.duplicate_review if invoice else None


def require_cleared(db, token, invoice):
    report = for_invoice(db, token, invoice)
    if report and report['blocked']:
        raise HTTPException(409, 'Mögliche Dublette. Bitte die Rechnung neu laden und den Treffer vor der Freigabe oder Zahlung klären.')
