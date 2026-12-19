"""Resolve signed review rules once for capture, preview and integrity checks."""
from decimal import Decimal
from fastapi import HTTPException

OPTIONAL = {'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING'}


def current(steps):
    """Old signed plans may contain reviews between *optional* reminders.

    Offer a required review without first forcing a customer mail. Keep its
    original signed position and require the same approval before settlement.
    """
    pending = [s for s in steps if not s.completed]
    if pending and pending[0].step_id in OPTIONAL:
        for step in pending:
            if step.step_id.startswith('REVIEW_'):
                return step
            if step.step_id not in OPTIONAL:
                break
    return pending[0] if pending else None


def current_step(db, invoice_id):
    from models.workflows import Workflows
    return current(db.query(Workflows).filter_by(
        invoice_id=invoice_id, completed=False).order_by(Workflows.step_position).all())


def check_positions(document):
    for branch in document['branches']:
        optional = False
        for step in branch['steps']:
            if step['id'].startswith('REVIEW_') and set(step['role_ids']) & {4, 5}:
                raise ValueError('Organisationsrechte sind keine Prüferrollen. Bitte die Zuständigkeit ersetzen.')
            optional |= step['id'] in OPTIONAL
            if optional and step['id'].startswith('REVIEW_'):
                raise ValueError(f"{branch['name']} · Zusätzliche Prüfungen müssen vor der ersten Erinnerung liegen.")


def check_references(db, document):
    from models.budget import Budget
    from models.organizational_unit import OrganizationalUnit
    rules = [s.get('review') or {} for b in document['branches'] for s in b['steps']]
    from core.board import root
    board = root(db) if any(r.get('board') for r in rules) else None
    ids = {i for rule in rules for i in rule.get('approvers', [])}
    ids.update(r['unit'] for r in document.get('amount_rules', []))
    if ids and db.query(OrganizationalUnit).filter(OrganizationalUnit.id.in_(ids),
            OrganizationalUnit.is_archived.is_(False)).count() != len(ids):
        raise ValueError('Eine zuständige Einheit fehlt oder wurde archiviert.')
    for rule in rules:
        if rule.get('board') and (not board or board.id in rule.get('approvers', [])):
            raise ValueError('Die oberste Einheit fehlt, ist mehrdeutig oder wurde doppelt ausgewählt.')
    for key, model in [('budgets', Budget), ('units', OrganizationalUnit)]:
        ids = {i for rule in rules for i in rule.get(key, [])}
        if ids and db.query(model.id).filter(model.id.in_(ids)).count() != len(ids):
            raise ValueError('Ein Budget oder eine Organisationseinheit wurde entfernt. Bitte die Bedingung prüfen.')


def capture_context(db, invoice):
    from models.budget import Budget
    from core.budget_distribution import amounts
    ids = sorted(amounts(invoice))
    return budget_context(db, [db.get(Budget, bid) for bid in ids])


def budget_context(db, budgets):
    from models.budget import Budget
    from core.board import root
    board = root(db)
    context = {'units': {}, 'ancestors': {}, 'board': board.id if board else None}
    for budget in budgets:
        key = str(budget.id)
        context['units'][key] = budget.org_unit_id
        chain = []
        previous = budget.previous_budget_id
        while previous and previous != budget.id and previous not in chain:
            chain.append(previous)
            parent = db.get(Budget, previous)
            previous = parent.previous_budget_id if parent else None
        if chain:
            context['ancestors'][key] = chain
    return context


def targets(invoice, rule):
    if rule.get('currency') and invoice.currency != rule['currency']:
        return []
    if rule.get('minimum') and invoice.amount < Decimal(rule['minimum']):
        return []
    if rule.get('maximum') and invoice.amount > Decimal(rule['maximum']):
        return []
    units = invoice.process_context['units']
    selected = [int(bid) for bid, unit in units.items()
                if (not rule.get('budgets') or int(bid) in rule['budgets']
                    or set(invoice.process_context.get('ancestors', {}).get(bid, [])) & set(rule['budgets']))
                and (not rule.get('units') or unit in rule['units'])]
    if not selected and (rule.get('budgets') or rule.get('units')):
        return []
    return sorted(selected) if rule.get('per_budget') else [None]


def amount_steps(invoice, document):
    from workflows.escalation import _euro
    if invoice.currency != 'EUR':
        return
    for item in document.get('amount_rules', []):
        if item['outgoing'] != invoice.is_outgoing:
            continue
        amount = Decimal(item['amount'])
        if invoice.amount < amount or (invoice.amount == amount and not item['inclusive']):
            continue
        label = 'Information per E-Mail' if item['inform'] else 'Zusätzliche Freigabe'
        condition = ('ab ' if item['inclusive'] else 'über ') + _euro(amount)
        yield dict(id=item['id'], description=f'{label} {condition}', action='Informieren' if item['inform'] else 'Freigeben',
                   role_ids=[], relations=[], review=dict(approvers=[item['unit']], inform=item['inform']))


def planned_steps(invoice, branch, document, *, include_info=False):
    from core.budget_distribution import amounts
    from processes.standard import LEAD
    from processes.thresholds import amounts as limits
    if document.get('policy_version') != 4:
        return branch['steps']
    context = invoice.process_context
    if not isinstance(context, dict) or not isinstance(context.get('units'), dict):
        raise HTTPException(409, 'Die Budgetzuordnung des Prüfplans fehlt.')
    posted = context.get('posted')
    if posted is not None and (not isinstance(posted, dict) or posted.keys() != context['units'].keys()
            or any(type(v) is not int for v in posted.values()) or len(set(posted.values())) != len(posted)):
        raise HTTPException(409, 'Der Übertrag der Prozessbudgets ist nicht eindeutig.')
    keys = posted.values() if posted else context['units']
    if {str(k) for k in keys} != {str(k) for k in amounts(invoice)}:
        raise HTTPException(409, 'Die Budgetzuordnung des Prüfplans fehlt oder hat sich geändert.')
    path = []
    strict = {'OUTGOING_ELECTED': 'elected_limit', 'OUTGOING_TREASURY': 'treasury_limit'}
    extra_lead = (document.get(strict.get(branch['key'], '')) and
                  invoice.amount > limits(document, outgoing=True)[1])
    source = []
    for step in branch['steps']:
        if step['id'] in {'MARK_AS_PAID', 'SENT2CUSTOMER'}:
            source.extend(amount_steps(invoice, document))
        source.append(step)
    for step in source:
        if step['id'] == 'SENT2CUSTOMER' and extra_lead:
            path.append(LEAD)
        rule = step.get('review')
        if not rule:
            path.append(step)
            continue
        if rule.get('inform') and not include_info:
            continue
        mode = rule.get('mode', 'any')
        units = list(rule.get('approvers', []))
        if rule.get('board'):
            if not context.get('board') or context['board'] in units:
                raise HTTPException(409, 'Bitte die oberste Organisationseinheit eindeutig zuordnen.')
            units.append(context['board'])
        if mode == 'all':
            assignments = ([([r], [], []) for r in step['role_ids']] + [([], [r], []) for r in step['relations']]
                           + [([], [], [u]) for u in units])
        else:
            assignments = [(step['role_ids'], step['relations'], units)] * (2 if mode == 'two' else 1)
        for bid in targets(invoice, rule):
            group = step['id'] + (f'_B{bid}' if bid is not None else '')
            for n, (roles, relations, assigned) in enumerate(assignments, 1):
                resolved = {**rule, 'assigned': assigned} if units else rule
                suffix = f' · {n}/{len(assignments)}' if len(assignments) > 1 else ''
                if bid is not None:
                    suffix += f' · Budget {bid}'
                path.append({**step, 'id': group + (f'_{n}' if len(assignments) > 1 else ''),
                    'role_ids': roles, 'relations': relations, 'description': step['description'] + suffix,
                    'review': {**resolved, 'group': group, 'budget_id': bid, 'sequence': n}})
    return path


def exclusions(invoice, step, steps):
    rule = (step.auth_rules or {}).get('review')
    if not rule:
        return set()
    excluded = {invoice.creator_id} if rule.get('exclude_creator') else set()
    for previous in steps:
        if previous.step_position >= step.step_position or not previous.completed:
            continue
        other = (previous.auth_rules or {}).get('review') or {}
        if rule.get('exclude_previous') or (rule.get('mode') == 'two' and other.get('group') == rule['group']):
            excluded.add(previous.completed_by)
        if rule.get('exclude_previous') and previous.step_id in {
                'BUDGET_APPROVAL', 'BUDGET_ALLOCATION_APPROVAL', 'LEAD_APPROVAL'}:
            for allocation in invoice.budget_allocations:
                excluded.add(allocation.lead_approved_by if previous.step_id == 'LEAD_APPROVAL' else allocation.approved_by)
    return excluded - {None}


def validate_evidence(invoice, steps):
    for step in steps:
        rule = (step.auth_rules or {}).get('review')
        if not rule or not step.completed:
            continue
        if question(step) or not step.completed_by or not step.completed_at or step.completed_by in exclusions(invoice, step, steps):
            raise HTTPException(409, 'Die unabhängige Zusatzprüfung ist nicht vollständig nachgewiesen.')
        if rule.get('checklist') or rule.get('comment_required'):
            proof = step.review_evidence or {}
            if (proof.get('items') != rule.get('checklist', []) or
                (rule.get('comment_required') and not proof.get('comment'))):
                raise HTTPException(409, 'Der Nachweis zur Zusatzprüfung fehlt.')


def question(step):
    history = (getattr(step, 'review_evidence', None) or {}).get('exchange', [])
    return history[-1] if history and history[-1]['kind'] == 'ask' else None


def record_evidence(step, command):
    if question(step):
        raise HTTPException(409, 'Bitte zuerst die offene Rückfrage klären.')
    rule = (step.auth_rules or {}).get('review', {})
    if rule.get('comment_required') and not command.comment:
        raise HTTPException(422, 'Bitte die Zusatzprüfung im Kommentar begründen.')
    if command.review_items != rule.get('checklist', []):
        raise HTTPException(422, 'Bitte alle Punkte der aktuellen Prüfliste bestätigen.')
    if rule:
        step.review_evidence = {**(step.review_evidence or {}), 'items': command.review_items, 'comment': command.comment}
