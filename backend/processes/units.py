"""Named-unit assignments scoped to the current signed review."""
import json
from fastapi import HTTPException
from core.org_memberships import responsible_in, responsible_users
from models.organizational_unit import OrganizationalUnit
from processes.rules import current_step, exclusions, question


def assigned_units(step):
    return ((step.auth_rules or {}).get('review') or {}).get('assigned', []) if step else []


def assigned(db, actor, step):
    ids = assigned_units(step)
    if not ids or not actor:
        return False
    active = [u.id for u in db.query(OrganizationalUnit.id).filter(
        OrganizationalUnit.id.in_(ids), OrganizationalUnit.is_archived.is_(False))]
    return bool(active and responsible_in(db, actor, active))


def review_access(db, invoice, actor):
    from workflows.notification_dispatch import CLOSED
    from processes.store import invoice_version
    if not actor or invoice.is_archived or invoice.status in CLOSED:
        return False
    step = current_step(db, invoice.id)
    if not assigned(db, actor, step) or actor in exclusions(invoice, step, invoice.workflows):
        return False
    if question(step) and question(step)['actor'] != actor:
        return False
    try:
        invoice_version(db, invoice)
    except HTTPException:
        return False
    return True


def pending_ids(db, direct):
    """Candidates only. The caller still checks the current step and signature."""
    from models.workflows import Workflows
    if not direct:
        return set()
    rows = db.query(Workflows.invoice_id, Workflows.auth_rules).filter(
        Workflows.completed.is_(False), Workflows.step_id.startswith('REVIEW_'))
    return {row.invoice_id for row in rows if direct.intersection(assigned_units(row))}


def information_steps(invoice):
    from workflows.treasury_review import expected_steps
    doc = invoice.process_version.document
    if doc.get('policy_version') != 4:
        return
    branch = next(b for b in doc['branches'] if b['key'] == invoice.process_branch)
    previous = None
    for step in expected_steps(invoice, branch, doc, include_info=True):
        if (step.get('review') or {}).get('inform'):
            yield previous, step
        else:
            previous = step['id']


def notify_units(db, invoice, after=None):
    """Info steps do not block settlement or become synthetic approval evidence."""
    from workflows.notifications import internal_mail
    if not invoice.process_version_id or not invoice.process_context:
        return
    for previous, step in information_steps(invoice):
        if previous != after:
            continue
        addresses = set()
        for uid in step['review']['assigned']:
            unit = db.get(OrganizationalUnit, uid)
            emails = {u.email for u in responsible_users(db, uid) if u.email} if unit and not unit.is_archived else set()
            if not emails:
                raise HTTPException(422, f'Für die Information an {unit.name if unit else uid} fehlt eine aktive Zuständigkeit mit E-Mail-Adresse.')
            addresses.update(emails)
        mail = internal_mail(db=db, invoice=invoice, subject='Rechnungsinformation',
                             text_body=json.dumps({'step': step['id'], 'text': step['description']}),
                             kind='process_info')
        mail.add_address('to', sorted(addresses))
        mail.send()


def information_text(db, invoice, event, person):
    """Recheck the signed target and live membership before mailing."""
    from processes.store import invoice_version
    if not invoice or not person or not person.user_id or not invoice.process_context:
        return None
    try:
        invoice_version(db, invoice)
        data = json.loads(event.detail)
        for _, step in information_steps(invoice):
            if step['id'] != data['step'] or step['description'] != data['text']:
                continue
            for uid in step['review']['assigned']:
                unit = db.get(OrganizationalUnit, uid)
                if unit and not unit.is_archived and responsible_in(db, person.user_id, [uid]):
                    return f"{step['description']} · {invoice.amount:.2f} {invoice.currency} · Nur zur Information. Keine Zustimmung erforderlich."
    except (HTTPException, ValueError, KeyError, TypeError):
        return None
    return None
