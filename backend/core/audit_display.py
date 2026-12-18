"""Shared, bounded audit presentation; never expose arbitrary snapshot secrets."""
from models.user import User
from models.audit import AuditEvent

FIELDS = {'invoice_number': 'Rechnungsnummer', 'description': 'Beschreibung', 'amount': 'Bruttobetrag',
    'currency': 'Währung', 'payment_amount': 'Zahlbetrag', 'status': 'Status', 'budget_id': 'Budget',
    'supplier_name': 'Lieferant', 'customer_name': 'Empfänger', 'invoice_date': 'Rechnungsdatum',
    'due_date': 'Zahlungsfrist', 'iban': 'IBAN', 'notes': 'Interne Notiz', 'is_archived': 'Archiviert',
    'payment_method': 'Zahlungsart', 'direct_debit_blocked_at': 'Lastschriftsperre bestätigt am',
    'treasury_review_required': 'Unabhängige Leitungsfreigabe', 'items': 'Rechnungspositionen',
    'top_level_approval': 'Freigabe durch das oberste gewählte Gremium',
    'file_blob_sha256': 'Originaldatei (SHA-256)', 'xml_blob_sha256': 'XML (SHA-256)',
    'reason': 'Begründung', 'incoming_delta': 'Ausgabenänderung', 'outgoing_delta': 'Einnahmenänderung'}



def changed_fields(before, after):
    from decimal import Decimal, InvalidOperation
    def same(key, left, right):
        if left in (None, '', []) and right in (None, '', []):
            return True
        if key in {'amount', 'payment_amount', 'incoming_delta', 'outgoing_delta'} and left is not None and right is not None:
            try:
                return Decimal(str(left)) == Decimal(str(right))
            except (InvalidOperation, ValueError):
                pass
        return left == right
    return [{'field': key, 'label': label, 'before': before.get(key), 'after': after.get(key)}
            for key, label in FIELDS.items() if (key in before or key in after)
            and not same(key, before.get(key), after.get(key))]


def actor_label(db, actor_id, snapshot=None, actor_type='user'):
    if snapshot:
        return snapshot
    if actor_id is not None and actor_type == 'user' and str(actor_id).isdecimal():
        user = db.get(User, int(actor_id))
        if user:
            return ' '.join(p for p in (user.first_name, user.last_name) if p) or user.username
        return f'Historisches Benutzerkonto #{actor_id}'
    return 'System' if actor_type in {'user', 'system'} else actor_type.upper()


def changes(db, event):
    previous = db.query(AuditEvent).filter(AuditEvent.entity_type == event.entity_type,
        AuditEvent.entity_id == event.entity_id, AuditEvent.id < event.id).order_by(AuditEvent.id.desc()).first()
    before, after = (previous.data or {}) if previous else {}, event.data or {}
    return changed_fields(before, after)


def history_entry(db, item, *, visible_duplicates=frozenset(), treasury=False):
    from copy import deepcopy
    # A snapshot contains all invoice columns, including earlier waiver requests
    # on unrelated later events. Expose only fields used by the history view.
    snapshot = item.data or {}
    data = {key: deepcopy(snapshot[key]) for key in (
        'version', 'invoice_number', 'amount', 'currency', 'budget_id', 'status',
        'sent_attachments', 'budget_control', 'routing') if key in snapshot}
    document = snapshot.get('document_data')
    if isinstance(document, dict):
        data['document_data'] = {key: document[key] for key in (
            'corrections', 'review_reason', 'source_change') if key in document}
    # Leadership receives reasons through the separately authorized decision
    # history. An invoice reader must not inherit treasury access here.
    private = item.action.startswith(('invoice.settlement_', 'invoice.waiver_', 'invoice.balance_settled', 'payment.return'))
    if snapshot.get('action_comment') and (treasury or not private):
        data['action_comment'] = snapshot['action_comment']
    review = snapshot.get('duplicate_review')
    if review:
        from core.invoice_duplicates import public_review
        ids = set(review.get('ids', []))
        data['duplicate_review'] = public_review(review, restricted=not ids or not ids <= visible_duplicates)
    routing = data.get('routing') or {}
    for step in routing.get('previous_workflow', []):
        step['completed_by_name'] = actor_label(db, step.get('completed_by')) if step.get('completed') else None
    return {'id': item.id, 'actor_id': item.actor_id,
            'actor_name': actor_label(db, item.actor_id, item.actor_name),
            'actor_name_source': 'snapshot' if item.actor_name else 'current_profile' if item.actor_id else 'system',
            'action': item.action, 'created_at': item.created_at, 'data': data, 'changes': changes(db, item)}
