"""Independent leadership decisions on an exact, version-bound residual receivable."""
from fastapi import HTTPException

from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.org_memberships import active_provider_key, responsibility_unit, responsible_users, staffed_org_ids
from models.audit import AuditEvent
from models.identity import UserIdentity


def current(invoice):
    request = getattr(invoice, 'waiver_request', None)
    if request and request['version'] == invoice.version and invoice.is_outgoing and not invoice.is_archived:
        return request
    return None


def pending(invoice):
    request = current(invoice)
    return request if request and request['state'] == 'pending' else None


def leadership(db, invoice, requester):
    """Match the process's elected leadership, requiring coverage for every budget."""
    staffed = staffed_org_ids(db)
    excluded = {user_id for user_id, in db.query(UserIdentity.user_id).filter_by(
        provider_key=active_provider_key(db), active=False)}
    excluded.add(requester)
    if invoice.budget_allocations:
        starts = [a.budget.org_unit for a in invoice.budget_allocations]
    else:
        own = invoice.budget.org_unit
        starts = [own.parent or own]
    units = {}
    for start in starts:
        unit = responsibility_unit(db, start, elected_only=True, staffed=staffed)
        if not unit:
            return {}
        if unit.id not in units:
            people = {u.id for u in responsible_users(db, unit.id) if u.id not in excluded}
            if not people:
                return {}
            units[unit.id] = (unit.name, people)
    return units


def open_units(db, invoice, request):
    units = leadership(db, invoice, request['requested_by'])
    return {key: pair for key, pair in units.items()
            if request['approvals'].get(str(key), {}).get('by') not in pair[1]}


def reviewers(db, invoice):
    request = pending(invoice)
    if not request:
        return set()
    return {user for _, people in open_units(db, invoice, request).values() for user in people}


def view(db, invoice, actor, treasury):
    request = current(invoice)
    if not request:
        return None
    units = open_units(db, invoice, request) if request['state'] == 'pending' else {}
    allowed = any(actor in people for _, people in units.values())
    if not (allowed or treasury):
        return None
    return dict(state=request['state'], amount=request['amount'], reason=request['reason'],
                limit=request['limit'], units=[name for name, _ in units.values()],
                can_review=allowed, can_withdraw=treasury and not allowed and request['state'] == 'pending')


def decision_history(db, invoice, actor, treasury):
    """Keep earlier rejections separate when a payment or a new request replaces the current one."""
    if not invoice.is_outgoing or not invoice.waiver_request:
        return [], []
    actions = ('requested', 'partially_approved', 'approved', 'rejected', 'withdrawn')
    request = AuditEvent.data['waiver_request']
    rows = db.query(AuditEvent.id, AuditEvent.action, AuditEvent.actor_id, AuditEvent.created_at,
        request['requested_at'].as_string().label('requested_at'), request['amount'].as_string().label('amount'),
        AuditEvent.data['action_comment'].as_string().label('comment')).filter(
        AuditEvent.entity_type == 'invoice', AuditEvent.entity_id == str(invoice.id),
        AuditEvent.action.in_(['invoice.waiver_' + action for action in actions])
    ).order_by(AuditEvent.id)
    groups, reasons, rejections = {}, {}, []
    for row in rows:
        action = row.action.removeprefix('invoice.waiver_')
        decisions = groups.setdefault(row.requested_at, [])
        entry = dict(action=action, actor_id=row.actor_id, recorded_at=row.created_at)
        decisions.append(entry)
        if action == 'requested':
            reasons[row.requested_at] = row.comment
        if action == 'rejected' and (treasury or row.actor_id == actor):
            if row.comment:
                entry['rejection_reason'] = row.comment
            rejections.append(dict(id=str(row.id), kind='waiver_rejected', date=row.created_at,
                recorded_at=row.created_at, actor_id=row.actor_id, amount=row.amount, number=None,
                waiver_reason=reasons.get(row.requested_at), decisions=decisions))
    return groups.get(invoice.waiver_request['requested_at'], []), rejections


def submit(db, invoice, actor, option, command):
    if not leadership(db, invoice, actor):
        raise HTTPException(422, 'Keine unabhängige Leitung für alle Budgets verfügbar. Bitte die Zahlung ohne Antrag erfassen.')
    invoice.waiver_request = dict(state='pending', version=invoice.version + 1,
        amount=option['deduction'], limit=option['waiver_limit_eur'], reason=command.evidence,
        requested_by=actor, requested_at=utcnow().isoformat(), booking_date=command.booking_date.isoformat(), approvals={})
    record_invoice_change(db, invoice, actor, 'invoice.waiver_requested', correction=option, comment=command.evidence)


def decide(db, invoice, actor, treasury, decision, reason=None):
    """Record each covered unit. Only the final independent approval may close the balance."""
    request = pending(invoice)
    if not request:
        raise HTTPException(409, 'Es gibt keinen aktuellen Antrag für diesen Rechnungsstand.')
    state = 'pending'
    approvals = dict(request['approvals'])
    if decision == 'withdraw':
        if not treasury or actor in reviewers(db, invoice):
            raise HTTPException(403, 'Der Antrag kann nur durch die antragstellende Kasse zurückgezogen werden.')
        state = 'withdrawn'
    else:
        units = open_units(db, invoice, request)
        covered = {key for key, (_, people) in units.items() if actor in people}
        if not covered:
            raise HTTPException(403, 'Über den Antrag darf nur die zuständige unabhängige Leitung entscheiden.')
        if decision == 'reject':
            state = 'rejected'
        else:
            for key in covered:
                approvals[str(key)] = dict(by=actor, at=utcnow().isoformat())
            if covered == set(units):
                state = 'approved'
    invoice.waiver_request = {**request, 'version': invoice.version + 1, 'state': state, 'approvals': approvals}
    action = 'partially_approved' if state == 'pending' else state
    record_invoice_change(db, invoice, actor, 'invoice.waiver_' + action,
                          comment=reason if state == 'rejected' else None)
    return state == 'approved'
