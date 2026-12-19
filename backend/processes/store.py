"""Transactional draft editing, immutable signatures and verified execution."""
from copy import deepcopy
from uuid import uuid4
from fastapi import HTTPException
from core.browser_sessions import utcnow
from models.process import AppRole, ProcessHead, ProcessRoleBinding, ProcessVersion
from processes.contract import POLICY, RELATIONS, validated, document_policy
from processes.signing import digest, key_id, sign, verify
from processes.standard import standard_document
from processes.thresholds import amounts


def catalog(db):
    # Audit access is deliberately not a financial approval role. Excluding it
    # preserves the exact role catalog anchored by existing process signatures.
    return [{'id': r.id, 'code': r.code, 'name': r.name} for r in db.query(AppRole).filter(AppRole.code != 'auditor').order_by(AppRole.id)]


def head(db):
    row = db.query(ProcessHead).filter_by(id=1).with_for_update().one_or_none()
    if row is None:
        # Called only under the existing application-configuration mutex.
        row = ProcessHead(id=1, revision=1, next_number=1)
        db.add(row)
        db.flush()
    return row


def role_bindings(document):
    return sorted((b['key'], p, rid) for b in document['branches']
                  for p, s in enumerate(b['steps'], 1) for rid in s['role_ids'])


def store_bindings(db, version):
    db.query(ProcessRoleBinding).filter_by(version_id=version.id).delete()
    db.add_all([ProcessRoleBinding(version_id=version.id, branch=b, position=p, role_id=r)
                for b, p, r in role_bindings(version.document)])
    db.flush()


def content_identity(db, version):
    roles = catalog(db)
    document = validated(version.document, [r['id'] for r in roles])
    rows = sorted((r.branch, r.position, r.role_id) for r in db.query(ProcessRoleBinding).filter_by(version_id=version.id))
    if rows != role_bindings(document):
        raise ValueError('Die Rollenverknüpfungen entsprechen nicht der Prozessversion.')
    return {'version_id': version.id, 'number': version.number, 'revision': version.revision,
            'editor_id': version.editor_id, 'created_at': version.created_at.isoformat(),
            'modified_at': version.modified_at.isoformat(), 'document_sha256': digest(document),
            'roles_sha256': digest(roles), 'bindings_sha256': digest(rows), 'policy': document_policy(document)}


def require_verified(db, version):
    try:
        if not version or version.state != 'signed' or not version.signature or not version.attestation:
            raise ValueError('Ein signierter Prozess ist erforderlich.')
        identity = content_identity(db, version)
        if any(version.attestation.get(k) != v for k,v in identity.items()) or not verify(version.attestation, version.signature):
            raise ValueError('Die Prozesssignatur ist ungültig.')
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(409, 'Die Prozessversion ist nicht signiert oder ihre Integrität ist verletzt. Bitte die Administration informieren.') from exc
    return version


def create_draft(db, editor_id, *, fresh_standard=False):
    current = head(db)
    if current.draft_id:
        raise HTTPException(409, 'Es gibt bereits einen gemeinsamen Entwurf. Bitte diesen öffnen.')
    source = require_verified(db, db.get(ProcessVersion, current.active_id)) if current.active_id else None
    now = utcnow()
    version = ProcessVersion(id=str(uuid4()), number=current.next_number, revision=1,
        document=deepcopy(source.document) if source and not fresh_standard else standard_document(), editor_id=editor_id,
        state='draft', created_at=now, modified_at=now)
    db.add(version); db.flush()
    store_bindings(db, version)
    current.draft_id = version.id
    current.next_number += 1
    current.revision += 1
    return version


def draft(db, version_id, revision, *, actor_id=None):
    current = head(db)
    version = db.get(ProcessVersion, version_id, populate_existing=True)
    if (not version or current.draft_id != version.id or version.state != 'draft'
            or version.revision != revision):
        raise HTTPException(409, 'Der Entwurf wurde geändert. Bitte neu laden und erneut prüfen.')
    if actor_id is not None and version.editor_id != actor_id:
        raise HTTPException(409, 'Signieren darf nur die zuletzt bearbeitende Person. Bitte den Entwurf selbst prüfen und speichern.')
    return version


def save_draft(db, version, document, editor_id):
    try:
        from processes.rules import check_positions, check_references
        if document.get('policy_version') in (3, 4):
            check_positions(document)
            check_references(db, document)
        version.document = validated(document, [r['id'] for r in catalog(db)])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    version.revision += 1
    version.editor_id = editor_id
    version.modified_at = utcnow()
    store_bindings(db, version)
    head(db).revision += 1


def activate(db, version, identity, auth_time):
    current = head(db)
    if current.draft_id != version.id or version.state != 'draft':
        raise HTTPException(409, 'Dieser Entwurf ist nicht mehr aktuell.')
    if version.document.get('policy_version') in (3, 4):
        from processes.rules import check_positions, check_references
        try:
            check_positions(version.document)
            check_references(db, version.document)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    attestation = {**content_identity(db, version), 'key_id': key_id(),
        'signed_at': utcnow().isoformat(), 'signer_id': identity.user_id,
        'identity_id': identity.id, 'provider_key': identity.provider_key,
        'subject': identity.subject, 'auth_time': auth_time,
        'statement': 'Ich habe diese Prozessversion geprüft und gebe sie verbindlich für die Anwendung frei.'}
    if identity.user_id != version.editor_id:
        raise HTTPException(403, 'Bearbeiter und Unterzeichner müssen identisch sein.')
    version.signature, version.attestation, version.state = sign(attestation), attestation, 'signed'
    current.active_id, current.draft_id = version.id, None
    current.revision += 1
    db.flush()
    return require_verified(db, version)


def selected_branch(document, invoice, voted, *, treasurer=False):
    from core.budget_distribution import distributed
    if distributed(invoice):
        # Multi-budget approvals always use the total; creator-role exceptions
        # must not bypass approvals for other organizational units.
        treasurer, voted = False, False
    if document.get('policy_version', 1) in {2, 3, 4}:
        information_from, approval_above = amounts(document, outgoing=invoice.is_outgoing)
        if invoice.is_outgoing:
            key = ('OUTGOING_FOREIGN' if invoice.currency != 'EUR' else 'OUTGOING_TREASURY' if treasurer
                   else 'OUTGOING_ELECTED' if document.get('policy_version') in {3, 4} and voted
                   else 'OUTGOING_HIGH' if invoice.amount > approval_above else 'OUTGOING_DIRECT')
        else:
            key = ('INCOMING_FOREIGN' if invoice.currency != 'EUR' else 'INCOMING_HIGH' if invoice.amount > approval_above
                   else 'INCOMING_MEDIUM' if invoice.amount >= information_from else 'INCOMING_LOW')
        return next(b for b in document['branches'] if b['key'] == key)
    if invoice.is_outgoing:
        key = 'OUTGOING_INVOICE'
    elif invoice.amount < 500 or (invoice.amount <= 1000 and voted):
        key = 'LESS500'
    elif invoice.amount <= 1000:
        key = 'BETWEEN500AND1000'
    else:
        key = 'MORE1000_VOTED' if voted else 'MORE1000_NOT_VOTED'
    return next(b for b in document['branches'] if b['key'] == key)


def step_rules(step):
    rules = {'role_ids': step['role_ids'], 'relations': step['relations']}
    if step.get('review'):
        rules['review'] = step['review']
    return rules


def responsible_label(db, step, names=None):
    if names is None:
        names = {r['id']: r['name'] for r in catalog(db)}
    from models.organizational_unit import OrganizationalUnit
    units = (step.get('review') or {}).get('assigned', [])
    labels = [unit.name if (unit := db.get(OrganizationalUnit, uid)) else f'Einheit {uid}' for uid in units]
    return ', '.join([names[r] for r in step['role_ids']] + [RELATIONS[r] for r in step['relations']] + labels)


def invoice_version(db, invoice):
    from models.workflows import Workflows
    version = require_verified(db, db.get(ProcessVersion, invoice.process_version_id)) if invoice.process_version_id else None
    steps = db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position).all()
    return validate_invoice_flow(invoice, version, steps)


def validate_invoice_flow(invoice, version, steps):
    """Check the invoice against an already verified version and ordered steps.

    The dashboard verifies each shared version once per request and loads steps
    in bulk. Commands still call invoice_version and verify fresh evidence.
    """
    if version is None:
        raise HTTPException(409, 'Der bisherige Rechnungsprozess muss zuerst von der Administration geprüft und signiert übernommen werden.')
    branch = next((b for b in version.document['branches'] if b['key'] == invoice.process_branch), None)
    if branch and version.document.get('policy_version', 1) in {2, 3, 4}:
        expected_branch = selected_branch(version.document, invoice, invoice.process_branch == 'OUTGOING_ELECTED',
                                          treasurer=invoice.process_branch == 'OUTGOING_TREASURY')
        if branch['key'] != expected_branch['key']:
            raise HTTPException(409, 'Betrag oder Währung passen nicht zum signierten Prozesspfad.')
    if not branch:
        raise HTTPException(409, 'Der Prozesspfad der Rechnung ist ungültig.')
    # Terminal audit markers appended by existing commands are not approvals.
    flow = [s for s in steps if s.step_id not in {'PAID', 'DECLINED'}]
    from workflows.treasury_review import expected_steps
    expected = expected_steps(invoice, branch, version.document)
    from core.budget_distribution import is_scoped_step
    for step in flow:
        if step.completed and is_scoped_step(invoice, step):
            leadership = step.step_id == 'LEAD_APPROVAL'
            if any((a.lead_approved_by is None or a.lead_approved_at is None) if leadership else
                   (a.approved_by is None or a.approved_at is None) for a in invoice.budget_allocations):
                raise HTTPException(409, 'Die dokumentierten Budgetfreigaben sind unvollständig. Bitte den Vorgang fachlich prüfen.')
    if len(flow) != len(expected) or any(
        s.step_id != e['id'] or s.step_position != p or s.auth_rules != step_rules(e)
        or s.description != e['description'] or s.action != e['action']
        for p, (s, e) in enumerate(zip(flow, expected), 1)):
        raise HTTPException(409, 'Der gespeicherte Rechnungsprozess weicht von der signierten Version ab.')
    if version.document.get('policy_version') == 4:
        from processes.rules import validate_evidence
        validate_evidence(invoice, flow)
    return version, branch
