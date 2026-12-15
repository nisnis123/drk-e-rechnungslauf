"""Read-only audit workspace and bounded, injection-safe exports."""
import csv
import io
import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import String, and_, cast, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, aliased

from core.invoice_ids import InvoiceId
from core.audit_display import FIELDS, changed_fields
from core.security import require_permission, valid_access_token
from core.provisioning import security_event
from database import get_db
from models.audit import AuditEvent
from models.provisioning import SecurityEvent
from models.user import User

router = APIRouter(prefix='/audit', tags=['Auditprotokoll'], dependencies=[Depends(require_permission('audit.read'))])


def sources():
    previous = aliased(AuditEvent)
    before = select(previous.data).where(previous.entity_type == AuditEvent.entity_type,
        previous.entity_id == AuditEvent.entity_id, previous.id < AuditEvent.id).order_by(previous.id.desc()).limit(1).scalar_subquery()
    financial = select(literal('financial').label('source'), AuditEvent.id, AuditEvent.created_at.label('at'),
        cast(AuditEvent.actor_id, String).label('actor_id'), AuditEvent.actor_name,
        literal('user').label('actor_type'), AuditEvent.entity_type, AuditEvent.entity_id,
        AuditEvent.action, AuditEvent.data, before.label('before'))
    security = select(literal('security'), SecurityEvent.id, SecurityEvent.occurred_at,
        SecurityEvent.actor_id, SecurityEvent.actor_name, SecurityEvent.actor_type,
        literal('security'), SecurityEvent.target_id, SecurityEvent.action, SecurityEvent.details,
        literal(None, type_=AuditEvent.data.type))
    return union_all(financial, security).subquery('audit_stream')


def filtered(db, q, category, actor, action, since, until, invoice_id):
    since = since.astimezone(timezone.utc).replace(tzinfo=None) if since and since.tzinfo else since
    until = until.astimezone(timezone.utc).replace(tzinfo=None) if until and until.tzinfo else until
    if since and until and since >= until:
        raise HTTPException(422, 'Das Ende muss nach dem Beginn des Zeitraums liegen.')
    stream = sources()
    name = func.coalesce(stream.c.actor_name, func.nullif(func.trim(
        func.coalesce(User.first_name, '') + literal(' ') + func.coalesce(User.last_name, '')), ''), User.username,
        stream.c.actor_type)
    query = db.query(stream, name.label('display_name')).outerjoin(User,
        and_(stream.c.actor_type == 'user', stream.c.actor_id == cast(User.id, String)))
    if category != 'all':
        query = query.filter(stream.c.entity_type == category)
    if invoice_id is not None:
        query = query.filter(stream.c.entity_type == 'invoice', stream.c.entity_id == str(invoice_id))
    if q:
        query = query.filter(or_(stream.c.action.icontains(q, autoescape=True),
            stream.c.entity_id.icontains(q, autoescape=True),
            stream.c.data['invoice_number'].as_string().icontains(q, autoescape=True),
            name.icontains(q, autoescape=True)))
    if actor:
        query = query.filter(or_(name.icontains(actor, autoescape=True), stream.c.actor_id == actor))
    if action:
        query = query.filter(stream.c.action.icontains(action, autoescape=True))
    if since:
        query = query.filter(stream.c.at >= since)
    if until:
        query = query.filter(stream.c.at < until)
    return query, stream


def present(row):
    data, before = row.data or {}, row.before or {}
    # SQLite may leave the scalar JSON subquery untyped.
    if isinstance(before, str):
        before = json.loads(before)
    changes = changed_fields(before, data) if row.source == 'financial' else []
    details = ({key: data[key] for key in ('reason', 'invoice_id', 'budget_id', 'state', 'count', 'before', 'after', 'failure', 'exchange_step', 'oauth_error', 'http_status', 'stage', 'error_codes', 'trace_id', 'correlation_id', 'format') if key in data}
               if row.source == 'security' else {key: data[key] for key in FIELDS if key in data})
    if row.source == 'security' and row.action == 'mail.delivery_resolved':
        details.update({key: data[key] for key in ('attempt_id', 'attempt_count', 'resolution') if key in data})
    if row.entity_type in {'budget', 'budget_policy'}:
        allowed = {'reason', 'state', 'previous', 'used_amount', 'percentage', 'limit_eur', 'enabled',
                   'policy_revision', 'yellow', 'orange', 'red', 'zero_limit', 'revision',
                   'total_amount', 'monitoring_enabled', 'monitoring_reason', 'monitoring_reference'}
        details = {key: value for key, value in data.items() if key in allowed}
        for side in ('before', 'after'):
            if isinstance(data.get(side), dict):
                details[side] = {key: value for key, value in data[side].items() if key in allowed}
    user_actor = row.actor_type == 'user' and row.actor_id is not None
    actor_name = (row.display_name if row.display_name != 'user' else f'Historisches Benutzerkonto #{row.actor_id}') if user_actor else {
        'scim': 'Benutzersynchronisierung (SCIM)', 'operator': 'Serverbetrieb', 'setup': 'Ersteinrichtung'}.get(row.actor_type, 'System')
    return {'id': f'{row.source}:{row.id}', 'occurred_at': row.at.replace(tzinfo=timezone.utc).isoformat(),
        'actor_id': row.actor_id, 'actor_name': actor_name,
        'actor_name_source': 'snapshot' if row.actor_name else 'current_profile' if user_actor else 'system',
        'entity_type': row.entity_type, 'entity_id': row.entity_id, 'action': row.action,
        'invoice_number': data.get('invoice_number'), 'version': data.get('version'),
        'is_outgoing': data.get('is_outgoing'), 'changes': changes, 'details': details}


def csv_value(value):
    if value is None:
        return ''
    text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')) or text[:1] in {'\t', '\r', '\n'} else text


@router.get('')
def events(q: str = Query('', max_length=100), category: Literal['all', 'invoice', 'budget_booking', 'budget', 'budget_policy', 'security'] = 'all',
           actor: str = Query('', max_length=100), action: str = Query('', max_length=100),
           since: datetime | None = None, until: datetime | None = None, invoice_id: InvoiceId | None = None,
           skip: int = Query(0, ge=0, le=1000000), limit: int = Query(25, ge=1, le=100),
           export: Literal['csv', 'json'] | None = None, db: Session = Depends(get_db), token=Depends(valid_access_token)):
    query, stream = filtered(db, q, category, actor, action, since, until, invoice_id)
    total = query.count()
    if export and total > 10000:
        raise HTTPException(422, 'Der Export enthält mehr als 10.000 Einträge. Bitte den Zeitraum oder die Filter eingrenzen.')
    rows = query.order_by(stream.c.at.desc(), stream.c.source, stream.c.id.desc()).offset(0 if export else skip).limit(10000 if export else limit).all()
    items = [present(row) for row in rows]
    if not export:
        return {'total': total, 'items': items}
    actor_id = User.get_internal_id_by_keycloak_id(db, token['sub'])
    security_event(db, 'audit.exported', actor_id=actor_id, details={'count': len(items), 'format': export})
    db.commit()
    headers = {'Content-Disposition': f'attachment; filename="Auditprotokoll.{export}"', 'Cache-Control': 'no-store'}
    if export == 'json':
        return Response(json.dumps({'exported_at': datetime.now(timezone.utc).isoformat(), 'items': items}, ensure_ascii=False),
                        media_type='application/json', headers=headers)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['Ereignis-ID', 'Zeitpunkt (UTC)', 'Person', 'Benutzer-ID', 'Bereich', 'Vorgang', 'Rechnungsnummer', 'Aktion', 'Belegversion', 'Änderungen', 'Details'])
    for item in items:
        writer.writerow([csv_value(item[key]) for key in ('id', 'occurred_at', 'actor_name', 'actor_id',
            'entity_type', 'entity_id', 'invoice_number', 'action', 'version', 'changes', 'details')])
    return Response('\ufeff' + output.getvalue(), media_type='text/csv; charset=utf-8', headers=headers)
