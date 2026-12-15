"""Attach immutable action comments to the approvals in the current process."""
from datetime import datetime, timezone

from models.audit import AuditEvent
from core.audit_display import actor_label


def utc(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def action_step(action):
    if action in {'workflow.cancelled', 'workflow.cancelled_with_storno'}:
        return 'CANCELLED'
    return {'workflow.paid':'PAID', 'workflow.declined':'DECLINED'}.get(
        action, action.removeprefix('workflow.').removesuffix('.MANUAL'))


def comments_for_steps(db, invoice, steps):
    if not steps:
        return {}
    # Project only comment/evidence fields, never invoice documents or snapshots.
    events = db.query(AuditEvent.id, AuditEvent.action, AuditEvent.actor_id, AuditEvent.actor_name,
        AuditEvent.created_at, AuditEvent.data['action_comment'].as_string().label('comment'),
        AuditEvent.data['workflow_step'].label('step'),
        AuditEvent.data['budget_approvals'].label('approvals')).filter(
            AuditEvent.entity_type == 'invoice', AuditEvent.entity_id == str(invoice.id),
            AuditEvent.action.like('workflow.%')).order_by(AuditEvent.id).all()
    result = {}
    for step in steps:
        key = (step.step_id, step.step_position)
        completed_at = utc(step.completed_at) if step.completed else None
        final_legacy_found = False
        for event in events:
            if action_step(event.action) != step.step_id:
                continue
            metadata = event.step if isinstance(event.step, dict) else None
            if metadata and (metadata.get('id'), metadata.get('position')) != key:
                continue
            # Full completion is bound to its actual timestamp. The fallback
            # also supports comments recorded before step metadata was added.
            final = bool(completed_at and event.actor_id == step.completed_by and (
                utc(metadata.get('completed_at')) == completed_at if metadata else
                not final_legacy_found and utc(event.created_at) >= completed_at))
            if not metadata and final:
                final_legacy_found = True
            partial = False
            if step.step_id in {'BUDGET_APPROVAL', 'LEAD_APPROVAL'}:
                actor_key, date_key = ('approved_by', 'approved_at') if step.step_id == 'BUDGET_APPROVAL' else ('lead_approved_by', 'lead_approved_at')
                recorded = {row.get('budget_id'):row for row in (event.approvals or []) if isinstance(row, dict)}
                partial = any(
                    getattr(row, actor_key) == event.actor_id and utc(getattr(row, date_key)) is not None and
                    recorded.get(row.budget_id, {}).get(actor_key) == event.actor_id and
                    utc(recorded[row.budget_id].get(date_key)) == utc(getattr(row, date_key))
                    for row in invoice.budget_allocations)
            if (final or partial) and isinstance(event.comment, str) and event.comment.strip():
                result.setdefault(key, []).append(dict(id=event.id, actor_id=event.actor_id,
                    actor_name=actor_label(db, event.actor_id, event.actor_name), created_at=event.created_at,
                    completed_at=step.completed_at if final else None, comment=event.comment))
    return result
