import hashlib
from datetime import date, datetime
from decimal import Decimal

from models.audit import AuditEvent


def serializable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def record_invoice_change(db, invoice, actor_id, action, *, increment=True, routing=None, cancellation=None, incoming_cancellation=None, budget_control=None, comment=None, workflow_step=None, correction=None, sent_mail=None):
    if increment:
        invoice.version += 1
        if (action.startswith('invoice.') and action not in {'invoice.settlement_payment', 'invoice.settlement_offset_received', 'invoice.balance_settled'}
                and not (invoice.is_supplier_credit and action == 'invoice.settlement_offset')):
            invoice.budget_control_revision += 1
    db.flush()
    db.expire(invoice, ["items"])
    data = {}
    for column in invoice.__table__.columns:
        if column.name in {'match_file', 'match_xml', 'match_number', 'duplicate_review'}:
            continue  # Match ids and review notes require a fresh access check.
        value = getattr(invoice, column.name)
        if column.name in {"file_blob", "xml_blob"}:
            data[column.name + "_sha256"] = hashlib.sha256(value).hexdigest() if value else None
        else:
            data[column.name] = serializable(value)
    data["items"] = [
        {column.name: serializable(getattr(item, column.name))
         for column in item.__table__.columns}
        for item in invoice.items
    ]
    data['budget_approvals'] = [
        {column.name: serializable(getattr(row, column.name)) for column in row.__table__.columns}
        for row in invoice.budget_allocations]
    if sent_mail is not None:
        from core.invoice_attachments import sent_files
        data['sent_attachments'] = sent_files(sent_mail)
    if routing is not None:
        data["routing"] = routing
    if invoice.duplicate_review and action in {'invoice.created', 'invoice.incoming_reviewed', 'duplicate.review', 'invoice.update_invoice'}:
        data['duplicate_review'] = invoice.duplicate_review
    if cancellation is not None:
        data["cancellation"] = cancellation
    if incoming_cancellation is not None:
        data['incoming_cancellation'] = incoming_cancellation
    if correction is not None:
        data['correction'] = correction
    if budget_control is not None:
        data['budget_control'] = budget_control
        data['reason'] = budget_control['reason']
    if comment and comment.strip():
        data['action_comment'] = comment.strip()
    if workflow_step is not None:
        data['workflow_step'] = dict(id=workflow_step.step_id, position=workflow_step.step_position,
            completed_at=serializable(workflow_step.completed_at) if workflow_step.completed else None)
        if getattr(workflow_step, 'review_evidence', None):
            data['workflow_step']['review_evidence'] = workflow_step.review_evidence
    db.add(AuditEvent(actor_id=actor_id, entity_type="invoice",
                      entity_id=str(invoice.id), action=action, data=data))
    from workflows.notification_dispatch import queue_completion
    queue_completion(db, invoice, action, actor_id=actor_id)
    from core.budget_monitoring import schedule
    from core.budget_distribution import amounts
    if not invoice.is_outgoing and action != 'payment.method_changed':
        schedule(db, *amounts(invoice), actor_id=actor_id)
