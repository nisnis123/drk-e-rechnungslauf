"""Explicit attachment decisions and revision-bound selection of invoice originals."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, defer
from starlette.concurrency import run_in_threadpool

from api.inbox import Mutation, document, documents, info, secretariat
from api.invoices import validate_invoice_access
from core.invoice_ids import InvoiceId
from core.access import FINANCE_ROLES, roles_for
from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.financial_access import locked_financial_context
from core.incoming_documents import check_incoming, FIELD_MAP, require_intact_incoming
from core.incoming_policy import validate_intake
from core.invoice_integrity import check_revision, require_open
from core.mailbox_cases import (OPEN, auto_group, can_choose_source, kind, match, members,
                                message_documents, money, normalized, root_id, structured, unresolved)
from core.mailbox_rules import apply_document_rules, invoice_values
from core.provisioning import security_event
from core.security import require_permission, valid_access_token
from database import get_db
from models.budget import Budget
from models.invoice import InvoiceItem, InvoiceStatus
from models.mailbox import InboxDocument, InboxMessage
from models.workflows import Workflows
from schema.invoice import InvoiceCreate

router = APIRouter(prefix='/inbox', tags=['Posteingang'], dependencies=[Depends(require_permission('invoice.read'))])


def summary(row):
    return {'id': row.id, 'version': row.version, 'filename': row.filename, 'media_type': row.media_type,
            'kind': kind(row), 'related_to': row.related_to, 'invoice_id': row.invoice_id,
            'role': (row.extracted or {}).get('case_role', 'primary'),
            'evidence': (row.extracted or {}).get('case_evidence', []),
            'validation_report': (row.extracted or {}).get('validation_report'),
            'metadata': (row.extracted or {}).get('metadata') or {}}


def attachment_target(row):
    # A failed conformance check prevents trusting the data, not keeping
    # another PDF alongside the original for manual review.
    data = row.extracted or {}
    return (not row.related_to and row.status in OPEN and not row.error_code
            and row.media_type in {'application/pdf', 'application/xml'}
            and not data.get('validation_error'))


PDFA_DEFECTS = {'PDF_A_NONCOMPLIANT', 'PDF_A_FONT_NOT_EMBEDDED', 'PDF_A_LINK_FLAGS_MISSING'}


def suggested_invoice(row):
    if structured(row):
        return True
    # A PDF/A defect alone does not disqualify an invoice as a suggested
    # destination. Keep it untrusted for identity matching and intake.
    data = row.extracted or {}
    report = data.get('validation_report') or {}
    errors = [issue for issue in report.get('issues', []) if issue.get('severity') not in {'information', 'warning'}]
    return bool(attachment_target(row) and row.media_type == 'application/pdf' and data.get('metadata')
                and report.get('input_sha256') == row.sha256 and report.get('scope') == 'hybrid_pdf'
                and report.get('status') == 'ungueltig' and report.get('xml_valid') is True
                and report.get('pdfa_valid') is False and report.get('partial_profile') is False
                and not report.get('issues_truncated') and errors
                and all(issue.get('severity') == 'error' and issue.get('code') in PDFA_DEFECTS for issue in errors))


def pdf_conflicts(hints, metadata):
    """Hints can veto a default. They never establish the identity of an invoice."""
    for hint, key, label, normalize in (
            ('invoice_number', 'rechnungsnummer', 'Rechnungsnummer', lambda v: str(v or '').strip()),
            ('supplier_name', 'lieferant_name', 'Lieferant', normalized),
            ('vat_id', 'ust_idnr', 'USt-IdNr.', lambda v: ''.join(normalized(v).split())),
            ('amount', 'gesamtbetrag_brutto', 'Bruttobetrag', money),
            ('currency', 'waehrung', 'Währung', normalized),
            ('invoice_date', 'rechnungsdatum', 'Rechnungsdatum', normalized)):
        if hints.get(hint) not in (None, '') and (
                normalize(hints[hint]) is None or normalize(hints[hint]) != normalize(metadata.get(key))):
            yield label


def folder_summary(row):
    item = {**summary(row), 'budget_id': row.budget_id}
    if (row.extracted or {}).get('rule_conflict'):
        item['assignment_warning'] = 'Widersprüchliche Budgetregeln. Bitte Zuordnung prüfen.'
    return item


def pending_files(rows, pending):
    roots = [r for r in rows if not r.related_to and r.status in OPEN and not r.error_code]
    candidates = [r for r in roots if kind(r) != 'pdf']
    invoice = candidates[0] if len(candidates) == 1 and suggested_invoice(candidates[0]) else None
    result = []
    for row in pending:
        data = row.extracted or {}
        item = folder_summary(row)
        item['can_retry'] = bool(data.get('validation_error'))
        if invoice and item['kind'] == 'pdf':
            conflicts = list(pdf_conflicts(data.get('pdf_hints') or {}, invoice.extracted['metadata']))
            if conflicts:
                item['assignment_warning'] = 'Mögliche eigene Rechnung. Bitte prüfen (' + ', '.join(conflicts) + ').'
            elif row.budget_id and row.budget_id != invoice.budget_id:
                item['assignment_warning'] = f'Bisheriges Budget B{row.budget_id}.'
            elif not any(d.get('rule_conflict') or d.get('duplicate_request') for d in (data, invoice.extracted)):
                item['suggested_target_id'] = invoice.id
        result.append(item)
    return result


def detachable(group):
    # Matched originals stay together and financial cases must never be split here.
    if any(r.status not in OPEN or r.invoice_id or r.error_code or
           (r.extracted or {}).get('incoming_cancellation_id') or
           (r.extracted or {}).get('duplicate_request') for r in group):
        return []
    return [r for r in group if r.related_to and kind(r) == 'pdf' and
            (r.extracted or {}).get('case_role') == 'supporting' and
            (r.extracted.get('attachment_decision') or {}).get('target_id') == r.related_to]


def bundle(db, token, row):
    rows = message_documents(db, row.message_id)
    visible_ids = {r.id for r in documents(db, token).with_entities(InboxDocument.id).filter(InboxDocument.message_id == row.message_id).all()}
    pending = unresolved(rows)
    manager = 'secretary' in roles_for(token)
    targets = [r for r in rows if attachment_target(r)] if manager else []
    folder_ids = {r.id for r in targets + pending} if manager and pending else set()
    group = members(rows, row)
    removable = detachable(group) if manager and not pending else []
    return {'document': info(db, token, row), 'primary_id': root_id(row),
            'can_choose': can_choose_source(db, token, row.budget_id),
            'needs_review': bool(pending), 'can_resolve': manager,
            'originals': [{**summary(r), 'can_detach': r in removable} for r in group if r.id in visible_ids],
            'pending': pending_files(rows, pending) if manager else [],
            'targets': [folder_summary(r) for r in targets],
            'companions': [summary(r) for r in rows if r.related_to in folder_ids and r.id in visible_ids],
            'versions': {r.id: r.version for r in rows} if manager else {}}


@router.post('/documents/{document_id}/bundle/prepare')
def prepare(document_id: str, value: Mutation, request: Request, db: Session = Depends(get_db)):
    _, token, _ = locked_financial_context(db, request, 'invoice.write')
    row = document(db, token, document_id, value.version)
    rows = message_documents(db, row.message_id, locked=True)
    # This also reconciles open attachments imported before bundle support.
    auto_group(rows)
    primary = next(r for r in rows if r.id == root_id(row))
    db.commit()
    return bundle(db, token, primary)


@router.get('/documents/{document_id}/bundle')
def get_bundle(document_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    return bundle(db, token, document(db, token, document_id))


class AttachmentVersions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    versions: dict[str, int] = Field(max_length=30)


class AttachmentPlan(AttachmentVersions):
    assignments: dict[str, str] = Field(max_length=30)
    confirmed_budget_changes: dict[str, str] = Field(default_factory=dict, max_length=30)


class DetachAttachment(AttachmentVersions):
    attachment_id: str = Field(max_length=36)


@router.post('/documents/{document_id}/bundle/detach')
def detach(document_id: str, value: DetachAttachment, request: Request, db: Session = Depends(get_db)):
    from core.local_ai import candidate_budgets
    _, token, actor = locked_financial_context(db, request, 'inbox.manage')
    secretariat(token)
    row = document(db, token, document_id)
    rows = message_documents(db, row.message_id, locked=True)
    group = members(rows, row)
    parts = detachable(group)
    item = next((r for r in parts if r.id == value.attachment_id), None)
    if (not item or row in parts or unresolved(rows) or
            value.versions != {r.id: r.version for r in rows}):
        raise HTTPException(409, 'Die Anlage kann nicht mehr gelöst werden. Bitte neu laden.')
    # A byte-identical copy of a simple PDF was a companion before assignment.
    # Splitting off only one copy would expose two copies for separate intake.
    previous = item.extracted['attachment_decision']
    copies = [part for part in parts if part.sha256 == item.sha256 and
              part.extracted['attachment_decision'].get('previous_primary_id') == previous.get('previous_primary_id')]
    primary = next((p for p in copies if p.id == previous.get('previous_primary_id')), item)
    budget_id = previous.get('previous_budget_id')
    if budget_id and not candidate_budgets(db).filter(Budget.id == budget_id).with_for_update().first():
        budget_id = None
    now = utcnow()
    for part in copies:
        part.related_to = None if part == primary else primary.id
        part.budget_id, part.status = budget_id, 'assigned' if budget_id else 'new'
        part.assignment_rule_id = part.extracted['attachment_decision'].get('previous_rule_id') if budget_id else None
        part.extracted = {**part.extracted, 'case_role': 'primary' if part == primary else 'alternative',
                          'case_evidence': [] if part == primary else match(primary, part),
                          'attachment_decision': {'target_id': primary.id, 'actor_id': actor, 'at': now.isoformat()}}
    for part in group:
        part.version += 1
        part.modified_at = now
    security_event(db, 'inbox.attachment_detached', actor_id=actor, target_id=row.message_id,
                   details={'source': root_id(row), 'detached': [p.id for p in copies], 'budget_id': budget_id})
    db.commit()
    return bundle(db, token, row)


@router.post('/documents/{document_id}/bundle/recheck')
async def recheck(document_id: str, value: Mutation, request: Request, db: Session = Depends(get_db)):
    """Retry a technical import failure without treating an unchecked PDF as a supplement."""
    def current():
        _, token, actor = locked_financial_context(db, request, 'inbox.manage')
        secretariat(token)
        row = document(db, token, document_id, value.version)
        rows = message_documents(db, row.message_id, locked=True)
        if row not in unresolved(rows) or not (row.extracted or {}).get('validation_error'):
            raise HTTPException(409, 'Die Datei ist nicht mehr zur erneuten Prüfung vorgemerkt. Bitte neu laden.')
        return token, actor, row, rows

    def read():
        _, _, row, _ = current()
        content, filename = row.content, row.filename
        db.rollback()
        return content, filename

    content, filename = await run_in_threadpool(read)
    checked = await check_incoming(content, filename)

    def persist():
        from core.incoming_check_cache import pack
        token, actor, row, rows = current()
        if row.content != content or row.filename != filename or checked.report['input_sha256'] != row.sha256:
            raise HTTPException(409, 'Das Original wurde geändert. Bitte neu laden.')
        row.extracted = {**row.extracted, 'validation_error': None, 'validation_report': checked.report,
                         'metadata': checked.metadata, 'pdf_hints': checked.pdf_hints,
                         'original_hashes': checked.preview()['original_hashes']}
        row.check_cache = pack(checked)
        if checked.structured:
            sender = db.query(InboxMessage.sender).filter_by(id=row.message_id).scalar()
            apply_document_rules(db, row, invoice_values(sender, checked.metadata))
        row.version += 1
        row.modified_at = utcnow()
        auto_group(rows)
        security_event(db, 'inbox.attachment_rechecked', actor_id=actor, target_id=row.id)
        db.commit()
        return bundle(db, token, next(r for r in rows if r.id == root_id(row)))

    return await run_in_threadpool(persist)


@router.put('/documents/{document_id}/bundle')
def resolve(document_id: str, value: AttachmentPlan, request: Request, db: Session = Depends(get_db)):
    _, token, actor = locked_financial_context(db, request, 'inbox.manage')
    secretariat(token)
    row = document(db, token, document_id)
    rows = message_documents(db, row.message_id, locked=True)
    if value.versions != {r.id: r.version for r in rows}:
        raise HTTPException(409, 'Anhänge oder Zuordnungen wurden inzwischen geändert. Bitte neu laden.')
    pending = unresolved(rows)
    if set(value.assignments) != {r.id for r in pending}:
        raise HTTPException(422, 'Bitte für jeden ungeklärten Anhang einen Vorgang auswählen.')
    roots = {r.id: r for r in rows if not r.related_to and r.status in OPEN and not r.error_code}
    changes = {}
    groups = {}
    for item in pending:
        target_id = value.assignments[item.id]
        target = roots.get(target_id)
        if not target or value.assignments.get(target_id, target_id) != target_id:
            raise HTTPException(422, 'Bitte direkt einen eigenständigen Vorgang wählen; gegenseitige Zuordnungen sind nicht möglich.')
        if target_id != item.id and (kind(item) != 'pdf' or not attachment_target(target)):
            raise HTTPException(422, 'Ungeprüfte strukturierte Daten dürfen nicht als Beilage zusammengefasst werden.')
        groups[item.id] = members(rows, item)
        if item.budget_id and item.budget_id != target.budget_id:
            changes[item.id] = target_id
    if changes != value.confirmed_budget_changes:
        raise HTTPException(422, 'Bitte jede Änderung einer bestehenden Budgetzuordnung ausdrücklich bestätigen.')
    for item in pending:
        target = roots[value.assignments[item.id]]
        for part in groups[item.id]:
            decision = {'target_id': target.id, 'actor_id': actor, 'at': utcnow().isoformat()}
            if target.id != item.id:
                decision.update(previous_primary_id=item.id, previous_budget_id=part.budget_id,
                                previous_rule_id=part.assignment_rule_id)
                if part.budget_id != target.budget_id:
                    part.assignment_rule_id = None
                part.related_to, part.budget_id = target.id, target.budget_id
                part.status = 'assigned' if target.budget_id else 'new'
            part.extracted = {**(part.extracted or {}),
                'attachment_decision': decision,
                **({'case_role': 'supporting', 'case_evidence': ['Vom Sekretariat demselben Vorgang zugeordnet']}
                   if target.id != item.id else {})}
    # Every open source revision changes, invalidating concurrent previews/conversions.
    for item in rows:
        if item.status in OPEN:
            item.version += 1
            item.modified_at = utcnow()
    security_event(db, 'inbox.attachments_resolved', actor_id=actor, target_id=row.message_id,
                   details={'assignments': value.assignments, 'confirmed_budget_changes': changes})
    db.commit()
    return bundle(db, token, next(r for r in rows if r.id == root_id(row)))


# Initial checks may be repeated after a source change; an approval must never be reset.
PRE_APPROVAL = {'SEND2CHECK', 'SEND2CHECK51', 'ASSIGNED'}


def require_switchable(db, invoice):
    require_open(invoice)
    from core.invoice_balance import has_partial_credit
    if invoice.cash_paid_amount is not None or has_partial_credit(db, invoice):
        raise HTTPException(409, 'Nach erfassten Zahlungen oder Korrekturbelegen bleibt das verwendete Original erhalten.')
    if invoice.is_outgoing or invoice.is_self_billed or invoice.document_format != 'incoming':
        raise HTTPException(409, 'Nur eingelesene Eingangsrechnungen unterstützen den Quellenwechsel.')
    if invoice.status not in {InvoiceStatus.PENDING, InvoiceStatus.ASSIGNED, InvoiceStatus.CHECKED}:
        raise HTTPException(409, 'Der Rechnungsstatus lässt keinen Quellenwechsel vor der Genehmigung mehr zu.')
    completed = db.query(Workflows).filter_by(invoice_id=invoice.id, completed=True).all()
    if any(s.step_id not in PRE_APPROVAL and not s.step_id.startswith('REVIEW_') for s in completed):
        raise HTTPException(409, 'Die Rechnung wurde bereits genehmigt. Ein Quellenwechsel ist nicht mehr möglich.')
    from processes.store import invoice_version
    invoice_version(db, invoice)
    return completed


def accessible_invoice(db, token, invoice_id, *, locked=False):
    from models.user import User
    return validate_invoice_access(db, invoice_id, User.get_internal_id_by_keycloak_id(db, token['sub']),
                                   bool(roles_for(token) & FINANCE_ROLES), for_update=locked, review_read=not locked)


def invoice_rows(db, invoice_id):
    return db.query(InboxDocument).filter_by(invoice_id=invoice_id).options(defer(InboxDocument.content)).order_by(InboxDocument.id).all()


@router.get('/invoices/{invoice_id}/originals')
def originals(invoice_id: InvoiceId, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    invoice = accessible_invoice(db, token, invoice_id)
    rows = invoice_rows(db, invoice_id)
    active = (invoice.document_data or {}).get('mailbox_source_id')
    if not active:
        active = next((r.id for r in rows if r.sha256 == (invoice.validation_report or {}).get('input_sha256')), None)
    source = next((r for r in rows if r.id == active), None)
    reason = None
    try:
        require_switchable(db, invoice)
    except HTTPException as exc:
        reason = exc.detail
    allowed = can_choose_source(db, token, invoice.budget_id) and not reason
    return {'active_id': active, 'can_switch': bool(allowed), 'locked_reason': reason,
            'items': [{**summary(r), 'selectable': bool(source and structured(r) and match(source, r)
                      and (r.extracted or {}).get('case_role') != 'supporting')} for r in rows]}


@router.get('/invoices/{invoice_id}/originals/{document_id}/file')
def original_file(invoice_id: InvoiceId, document_id: str, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    accessible_invoice(db, token, invoice_id)
    row = db.query(InboxDocument).filter_by(id=document_id, invoice_id=invoice_id).first()
    if not row or row.error_code:
        raise HTTPException(404, 'Original nicht gefunden.')
    return Response(row.content, media_type=row.media_type, headers={
        'Content-Disposition': "attachment; filename*=UTF-8''" + quote(row.filename, safe=''),
        'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': 'sandbox'})


class SourceSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    document_id: str = Field(max_length=36)
    reason: str = Field(min_length=5, max_length=500)
    reviewed: bool


def prepare_switch(db, request, invoice_id, value):
    _, token, actor = locked_financial_context(db, request, 'invoice.write')
    invoice = accessible_invoice(db, token, invoice_id, locked=True)
    check_revision(invoice, request.headers.get('if-match'))
    require_switchable(db, invoice)
    if not can_choose_source(db, token, invoice.budget_id):
        raise HTTPException(403, 'Die Rechnungsquelle wählen das Sekretariat oder die zuständigen Budgetverantwortlichen.')
    if not value.reviewed or len(value.reason.strip()) < 5:
        raise HTTPException(422, 'Bitte das neue Original prüfen und den Wechsel begründen.')
    rows = invoice_rows(db, invoice_id)
    selected = next((r for r in rows if r.id == value.document_id), None)
    active = (invoice.document_data or {}).get('mailbox_source_id')
    current = next((r for r in rows if r.id == active), None)
    if current is None:
        current = next((r for r in rows if r.sha256 == (invoice.validation_report or {}).get('input_sha256')), None)
    if (not selected or not current or selected.id == current.id or not structured(selected)
            or not match(selected, current) or (selected.extracted or {}).get('case_role') == 'supporting'):
        raise HTTPException(409, 'Kein nachweislich übereinstimmendes alternatives Rechnungsoriginal verfügbar.')
    try:
        require_intact_incoming(invoice)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return invoice, selected, current, actor


@router.put('/invoices/{invoice_id}/source')
async def switch_source(invoice_id: InvoiceId, value: SourceSelection, request: Request, db: Session = Depends(get_db)):
    def prepare_check():
        _, selected, _, _ = prepare_switch(db, request, invoice_id, value)
        content, filename = selected.content, selected.filename
        db.rollback()
        return content, filename
    content, filename = await run_in_threadpool(prepare_check)
    checked = await check_incoming(content, filename)
    def persist():
        invoice, selected, current, actor = prepare_switch(db, request, invoice_id, value)
        if selected.content != content or not checked.structured:
            raise HTTPException(409, 'Das alternative Original konnte nicht erneut bestätigt werden.')
        # Revalidate identity with the freshly checked source, not a cached report.
        selected.extracted = {**(selected.extracted or {}), 'metadata': checked.metadata, 'validation_report': checked.report}
        if not match(selected, current):
            raise HTTPException(409, 'Die erneute Prüfung zeigt abweichende Rechnungsdaten. Quellenwechsel gesperrt.')
        values = {key: getattr(invoice, key) for key in InvoiceCreate.model_fields if key != 'items'}
        for key in FIELD_MAP.values():
            if key in values:
                values[key] = None
        values.update(checked.suggested())
        record = checked.record(InvoiceCreate.model_validate(values), None)
        if record.amount != invoice.amount or record.currency != invoice.currency or record.invoice_number != invoice.invoice_number:
            raise HTTPException(409, 'Die erfassten Kerndaten weichen ab. Bitte den Vorgang fachlich klären.')
        previous = [{'step_id': s.step_id, 'actor_id': s.completed_by, 'at': s.completed_at.isoformat() if s.completed_at else None}
                    for s in require_switchable(db, invoice)]
        files = checked.persistence(None)
        fields = files['document_fields']
        fields['document_data'].update(mailbox_source_id=selected.id, source_change={
            'from_id': current.id, 'to_id': selected.id, 'from_filename': current.filename,
            'to_filename': selected.filename, 'reason': value.reason.strip(), 'previous_checks': previous})
        for key, val in {**record.model_dump(exclude={'items'}), **fields,
                         'file_blob': files['file_blob'], 'xml_blob': files['xml_blob']}.items():
            setattr(invoice, key, val)
        validate_intake(db, invoice)
        db.query(InvoiceItem).filter_by(invoice_id=invoice.id).delete(synchronize_session=False)
        # Preserve the signed plan; repeated initial checks get fresh actor evidence.
        for step in db.query(Workflows).filter_by(invoice_id=invoice.id).all():
            step.completed, step.completed_at, step.completed_by = False, None, None
            step.review_evidence = None
        invoice.status = InvoiceStatus.PENDING
        selected.version += 1
        selected.modified_at = utcnow()
        record_invoice_change(db, invoice, actor, 'invoice.source_changed')
        db.commit()
        return {'invoice_id': invoice.id, 'version': invoice.version}
    return await run_in_threadpool(persist)
