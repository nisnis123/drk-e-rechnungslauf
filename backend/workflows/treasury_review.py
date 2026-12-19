"""Mandatory independent leadership review for the sole treasurer's own approval.

This fixed security overlay strengthens the signed plan without changing any
signed document or historical approval. It survives subsequent role changes.
"""
from core.board import board_name
from copy import deepcopy
from fastapi import HTTPException
from sqlalchemy.orm import defer
from core.browser_sessions import get_configuration
from core.provisioning import group_roles
from models.identity import UserIdentity
from models.user import User
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows
from processes.standard_v2 import LEAD


def treasury_members(db):
    provider = get_configuration(db).active_provider
    if not provider:
        raise HTTPException(503, 'Die aktiven Kassierrollen konnten nicht ermittelt werden.')
    identities = db.query(UserIdentity, User).join(User, User.id == UserIdentity.user_id).filter(
        UserIdentity.provider_key == provider.get('key')).all()
    members = {('user', u.id) for i, u in identities if i.active and u.is_active
               and 'treasurer' in (set(i.local_roles or []) | group_roles(db, i))}
    if provider['kind'] == 'keycloak':
        from core.role_recipients import keycloak_treasurers
        local = {i.subject: (i, u) for i, u in identities}
        for remote in keycloak_treasurers(db, provider):
            binding = local.get(remote['id'])
            if binding and (not binding[0].active or not binding[1].is_active):
                continue
            user = binding[1] if binding else db.query(User).filter_by(keycloak_id=remote['id']).first()
            if user and not user.is_active:
                continue
            members.add(('user', user.id) if user else ('subject', remote['id']))
    return members


def expected_steps(invoice, branch, document=None, *, include_info=False):
    from processes.rules import planned_steps
    steps = deepcopy(planned_steps(invoice, branch, document or invoice.process_version.document, include_info=include_info))
    if invoice.top_level_approval:
        steps = [s for s in steps if s['id'] != 'LEAD_APPROVAL']
    if invoice.treasury_review_required:
        if invoice.is_outgoing or not any(s['id'] == 'BUDGET_APPROVAL' for s in steps):
            raise HTTPException(409, 'Ungültige zusätzliche Kassierprüfung.')
        if not any(s['id'] == 'LEAD_APPROVAL' for s in steps):
            steps.insert(next(i for i, s in enumerate(steps) if s['id'] == 'MARK_AS_PAID'), deepcopy(LEAD))
    from core.budget_distribution import expected_steps as distribution_steps
    return distribution_steps(invoice, steps)


def leadership_unit(invoice, *, db=None):
    from workflows.notifications import leadership_unit as parent_leadership
    parent = parent_leadership(invoice)
    unit = parent
    own = invoice.budget.org_unit if invoice.budget else None
    if db is not None:
        from core.org_memberships import responsibility_unit
        unit = responsibility_unit(db, own.parent if own else None, elected_only=True)
    return unit or (own if parent is None and own and own.voted and not own.is_archived else None)


def require_other_leader(db, invoice, actor_id):
    from core.org_memberships import elected_units, responsible_users
    unit = leadership_unit(invoice, db=db)
    if not any(u.id != actor_id for body in elected_units(unit) for u in responsible_users(db, body.id)):
        raise HTTPException(422, f'Als einziger Kassier benötigen Sie eine weitere verantwortliche Leitungsperson. Bitte die Zuordnung zur übergeordneten Leitung oder zu „{board_name(db, invoice.budget)}“ prüfen.')


def enable(db, invoice):
    from processes.store import invoice_version, step_rules, responsible_label
    if invoice.treasury_review_required:
        return False
    version, branch = invoice_version(db, invoice)
    if version.document.get('policy_version') not in {2, 3, 4} or invoice.is_outgoing:
        return False
    invoice.treasury_review_required = True
    if not any(s.step_id == 'LEAD_APPROVAL' for s in invoice.workflows):
        position = next(s.step_position for s in invoice.workflows if s.step_id == 'MARK_AS_PAID')
        # Move backwards to avoid transient primary-key collisions.
        for row in db.query(Workflows).filter(Workflows.invoice_id == invoice.id,
                Workflows.step_position >= position).order_by(Workflows.step_position.desc()):
            row.step_position += 1
            db.flush()
        db.add(Workflows(invoice_id=invoice.id, step_id=LEAD['id'], step_position=position,
            description=LEAD['description'], action=LEAD['action'], responsible=responsible_label(db, LEAD),
            auth_rules=step_rules(LEAD), completed=False))
    db.flush()
    invoice_version(db, invoice)
    return True


def prepare_budget_approval(db, invoice, actor_id, roles):
    if 'treasurer' not in roles:
        return
    members = treasury_members(db) | {('user', actor_id)}
    if members == {('user', actor_id)}:
        require_other_leader(db, invoice, actor_id)
        enable(db, invoice)


def reconcile(db):
    """Idempotent migration of open, previously approved cases; caller commits."""
    closed = {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
              InvoiceStatus.OUT_PROCESS_CLOSED}
    candidates = db.query(Invoice).join(Workflows, Workflows.invoice_id == Invoice.id).filter(
        Invoice.is_outgoing.is_(False), Invoice.is_archived.is_(False), Invoice.status.notin_(closed),
        Invoice.treasury_review_required.is_(False), Workflows.step_id == 'BUDGET_APPROVAL',
        Workflows.completed.is_(True), Workflows.completed_by.isnot(None)).options(
            defer(Invoice.file_blob), defer(Invoice.xml_blob)).all()
    if not candidates:
        return 0
    members = treasury_members(db)
    if len(members) != 1 or next(iter(members))[0] != 'user':
        return 0
    actor_id = next(iter(members))[1]
    count = 0
    for invoice in candidates:
        db.refresh(invoice, with_for_update=True)
        budget = db.query(Workflows).filter_by(invoice_id=invoice.id, step_id='BUDGET_APPROVAL', completed=True).first()
        if invoice.is_archived or invoice.status in closed or not budget or budget.completed_by != actor_id:
            continue
        if enable(db, invoice):
            from core.audit import record_invoice_change
            record_invoice_change(db, invoice, None, 'process.treasury_review_required')
            count += 1
    return count
