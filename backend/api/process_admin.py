"""Process editor with scoped treasurer threshold access and fresh OIDC activation."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from api.provisioning_admin import admin
from core.invoice_ids import InvoiceId
from core.access import roles_for
from core.browser_sessions import cookie_options, login_cookie_name
from core.provisioning import security_event
from core.self_billing import SelfBillingMode, mode as self_billing_mode
from models.process import ProcessVersion, ProcessRoleBinding
from models.user import User
from processes import reauth, store
from processes.contract import Document, FlexibleDocument, POLICY, RELATIONS, Strict, document_policy
from processes.access import editor, require_edit_scope, thresholds_only
from processes.fields import OPTIONAL_FIELDS, FIXED_FIELDS
from processes.preview import Preview, simulate

router = APIRouter(prefix='/admin/processes', tags=['Prozessverwaltung'])


class Revision(Strict):
    revision: int = Field(ge=1)


class NewDraft(Revision):
    fresh_standard: bool = False
    source_version_id: str | None = None


class SelfBillingSetting(Revision):
    mode: SelfBillingMode


@router.get('/self-billing', response_model=SelfBillingSetting)
def read_self_billing(context=Depends(editor)):
    db, config, _ = context
    result = SelfBillingSetting(revision=config.revision, mode=self_billing_mode(config))
    db.commit()
    return result


@router.put('/self-billing', response_model=SelfBillingSetting)
def update_self_billing(value: SelfBillingSetting, context=Depends(editor)):
    db, config, claims = context
    if value.revision != config.revision:
        raise HTTPException(409, 'Die Einstellungen wurden geändert. Bitte neu laden.')
    before = self_billing_mode(config)
    if before != value.mode:
        config.organization = {**config.organization, 'self_billing_mode': value.mode}
        config.revision += 1
        security_event(db, 'self_billing.mode_updated', actor_id=claims['_user_id'],
                       details={'before': before, 'after': value.mode})
    result = SelfBillingSetting(revision=config.revision, mode=value.mode)
    db.commit()
    return result


class Edit(Revision):
    document: FlexibleDocument | Document


class Signature(Revision):
    confirm: bool


class Adoption(Strict):
    version_id: str
    invoice_ids: list[InvoiceId] = Field(min_length=1, max_length=100)
    confirm: bool


def public(db, version):
    if not version:
        return None
    valid = False
    if version.state == 'signed':
        try:
            store.require_verified(db, version)
            valid = True
        except HTTPException:
            pass
    editor = db.get(User, version.editor_id)
    return {'id': version.id, 'number': version.number, 'revision': version.revision,
        'state': version.state, 'document': version.document, 'integrity_valid': valid,
        'editor_id': version.editor_id, 'editor_name': editor.username if editor else str(version.editor_id),
        'modified_at': version.modified_at, 'attestation': version.attestation}


@router.get('')
def read(request: Request, context=Depends(editor)):
    db, config, claims = context
    current = store.head(db)
    active = db.get(ProcessVersion, current.active_id) if current.active_id else None
    draft = db.get(ProcessVersion, current.draft_id) if current.draft_id else None
    ready = False
    if draft:
        try:
            reauth.verified_attempt(db, config, draft, claims, request)
            ready = draft.editor_id == claims['_user_id']
        except HTTPException:
            pass
    history = db.query(ProcessVersion).filter_by(state='signed').order_by(ProcessVersion.number.desc()).limit(50).all()
    active_view = public(db, active)
    active_valid = bool(active_view and active_view['integrity_valid'])
    result = {'revision': current.revision, 'active': active_view, 'draft': public(db, draft),
        'history': [{'id': v.id, 'number': v.number, 'title': v.document['title'],
                     'signed_at': v.attestation.get('signed_at') if v.attestation else None} for v in history],
        'roles': store.catalog(db), 'relations': RELATIONS, 'policy': document_policy(active.document) if active_valid else POLICY,
        'can_edit_process': 'admin' in roles_for(claims),
        'can_edit_thresholds': bool(active_valid and active.document.get('policy_version') in {3, 4}
                                    and (not draft or thresholds_only(draft.document, active))),
        'incoming_fields': OPTIONAL_FIELDS, 'fixed_incoming_fields': FIXED_FIELDS,
        'current_user_id': claims['_user_id'], 'reauthenticated': ready}
    from processes.preview import choices
    result.update(choices(db))
    from models.workflows import Workflows
    from models.invoice import Invoice, InvoiceStatus
    from sqlalchemy.orm import aliased
    reminder = aliased(Workflows)
    result['late_reviews'] = [r[0] for r in db.query(Invoice.id).join(Workflows, Workflows.invoice_id == Invoice.id)
        .join(reminder, reminder.invoice_id == Invoice.id).filter(
            Workflows.step_id.startswith('REVIEW_'), Workflows.completed.is_(False),
            reminder.step_id == 'REMINDER_1_SENT', reminder.step_position < Workflows.step_position,
            Invoice.is_archived.is_(False), Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.REJECTED,
                InvoiceStatus.ARCHIVED, InvoiceStatus.OUT_PROCESS_CLOSED])).distinct().limit(100)]
    result['can_delete_draft'] = bool(draft and (result['can_edit_process'] or (
        result['can_edit_thresholds'] and draft.editor_id == claims['_user_id'])))
    from processes.legacy import summary
    result['legacy'] = summary(db, active.document if active_valid else None)
    db.commit()
    return result


@router.get('/versions/{version_id}')
def read_version(version_id: str, context=Depends(editor)):
    db, _, _ = context
    version = db.get(ProcessVersion, version_id)
    if not version:
        raise HTTPException(404, 'Prozessversion nicht gefunden.')
    result = public(db, version)
    db.commit()
    return result


@router.post('/draft', status_code=201)
def create(value: NewDraft, context=Depends(editor)):
    db, _, claims = context
    current = store.head(db)
    if current.revision != value.revision:
        raise HTTPException(409, 'Die Prozessverwaltung wurde geändert. Bitte neu laden.')
    active = db.get(ProcessVersion, current.active_id) if current.active_id else None
    require_edit_scope(db, claims, {} if value.fresh_standard or not active else active.document)
    source = None
    if value.source_version_id is not None:
        if value.fresh_standard or 'admin' not in roles_for(claims):
            raise HTTPException(403, 'Nur die Administration kann eine signierte Vorlage wählen.')
        source = store.require_verified(db, db.get(ProcessVersion, value.source_version_id))
        if source.document.get('policy_version') not in {3, 4}:
            raise HTTPException(422, 'Diese historische Fassung benötigt einen neuen Standard.')
    version = store.create_draft(db, claims['_user_id'], fresh_standard=value.fresh_standard)
    if source:
        store.save_draft(db, version, source.document, claims['_user_id'])
    if value.fresh_standard and current.active_id:
        active = db.get(ProcessVersion, current.active_id)
        document = {**version.document, 'incoming_required_fields':active.document.get('incoming_required_fields', [])}
        if 'bank_require_allocation' in active.document:
            document['bank_require_allocation'] = active.document['bank_require_allocation']
        store.save_draft(db, version, document, claims['_user_id'])
    security_event(db, 'process.draft_created', actor_id=claims['_user_id'], target_id=version.id,
                   details={'number': version.number})
    db.commit()
    return public(db, version)


@router.delete('/draft/{version_id}')
def discard(version_id: str, revision: int, confirm: bool, context=Depends(editor)):
    db, _, claims = context
    if not confirm:
        raise HTTPException(422, 'Bitte das Löschen des gemeinsamen Entwurfs bestätigen.')
    version = store.draft(db, version_id, revision)
    require_edit_scope(db, claims, version.document)
    if 'admin' not in roles_for(claims) and version.editor_id != claims['_user_id']:
        raise HTTPException(403, 'Kassiere dürfen nur eigene Wertgrenzenentwürfe löschen.')
    current = store.head(db)
    if current.active_id == version.id or version.signature or version.attestation:
        raise HTTPException(409, 'Signierte Fassungen bleiben erhalten.')
    security_event(db, 'process.draft_deleted', actor_id=claims['_user_id'], target_id=version.id,
                   details={'revision': revision, 'number': version.number, 'document_sha256': store.digest(version.document)})
    current.draft_id = None
    current.revision += 1
    db.flush()
    db.query(ProcessRoleBinding).filter_by(version_id=version.id).delete()
    db.delete(version)
    db.commit()
    return {'deleted': True}


@router.post('/preview')
def preview(value: Preview, context=Depends(editor)):
    db, _, claims = context
    return simulate(db, value)


@router.post('/draft/{version_id}/standard')
def reset_standard(version_id: str, value: Signature, context=Depends(admin)):
    db, _, claims = context
    if not value.confirm:
        raise HTTPException(422, 'Den Ersatz des Entwurfs durch den neuen Standard bitte bestätigen.')
    version = store.draft(db, version_id, value.revision)
    from processes.standard import standard_document
    document = standard_document()
    document['incoming_required_fields'] = version.document.get('incoming_required_fields', [])
    if version.document.get('policy_version') == 3 and 'thresholds' in version.document:
        document['thresholds'] = version.document['thresholds']
    if 'bank_statement_closure' in version.document:
        document['bank_statement_closure'] = version.document['bank_statement_closure']
    if 'bank_require_allocation' in version.document:
        document['bank_require_allocation'] = version.document['bank_require_allocation']
    if 'waiver_limit_eur' in version.document:
        document['waiver_limit_eur'] = version.document['waiver_limit_eur']
    store.save_draft(db, version, document, claims['_user_id'])
    security_event(db, 'process.standard_prepared', actor_id=claims['_user_id'], target_id=version.id,
                   details={'policy_version':POLICY['version']})
    db.commit()
    return public(db, version)


@router.post('/adopt-legacy')
def adopt_legacy(value: Adoption, context=Depends(admin)):
    db, _, claims = context
    current = store.head(db)
    if current.active_id != value.version_id or not value.confirm or len(set(value.invoice_ids)) != len(value.invoice_ids):
        raise HTTPException(409, 'Bitte die aktuelle signierte Version und eindeutige Bestandsprozesse bestätigen.')
    version = store.require_verified(db, db.get(ProcessVersion, current.active_id))
    from processes.legacy import adopt
    count = adopt(db, version, value.invoice_ids, claims['_user_id'])
    security_event(db, 'process.legacy_adopted', actor_id=claims['_user_id'], target_id=version.id,
                   details={'invoice_ids': value.invoice_ids})
    db.commit()
    return {'adopted': count}


@router.put('/draft/{version_id}')
def edit(version_id: str, value: Edit, context=Depends(editor)):
    db, _, claims = context
    version = store.draft(db, version_id, value.revision)
    document = value.document.model_dump(exclude_unset=True)
    require_edit_scope(db, claims, version.document)
    require_edit_scope(db, claims, document)
    store.save_draft(db, version, document, claims['_user_id'])
    security_event(db, 'process.draft_updated', actor_id=claims['_user_id'], target_id=version.id,
                   details={'revision': version.revision, 'document_sha256': store.digest(version.document)})
    db.commit()
    return public(db, version)


@router.post('/draft/{version_id}/reauthenticate')
def authenticate(version_id: str, value: Revision, request: Request, response: Response, context=Depends(editor)):
    db, config, claims = context
    version = store.draft(db, version_id, value.revision, actor_id=claims['_user_id'])
    require_edit_scope(db, claims, version.document)
    return reauth.begin(db, config, claims, version, request, response)


@router.post('/draft/{version_id}/sign')
def sign(version_id: str, value: Signature, request: Request, response: Response, context=Depends(editor)):
    db, config, claims = context
    if value.confirm is not True:
        raise HTTPException(422, 'Bitte die geprüfte Prozessversion ausdrücklich zur Verwendung freigeben.')
    version = store.draft(db, version_id, value.revision, actor_id=claims['_user_id'])
    require_edit_scope(db, claims, version.document)
    if version.document.get('policy_version', 1) not in {3, 4}:
        raise HTTPException(409, 'Bitte zuerst den neuen Standardprozess vorbereiten und zusätzliche Prüfungen übernehmen.')
    attempt, identity = reauth.verified_attempt(db, config, version, claims, request)
    store.activate(db, version, identity, attempt.proof['auth_time'])
    attempt.proof = {**attempt.proof, 'used': True}
    security_event(db, 'process.signed_activated', actor_id=claims['_user_id'], target_id=version.id,
                   details={'number': version.number, 'attestation': version.attestation, 'signature': version.signature})
    db.commit()
    response.delete_cookie(login_cookie_name(), **cookie_options())
    return public(db, version)
