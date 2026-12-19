"""Dry run of an unsaved plan. No invoice, workflow, ledger or mail is created."""
from decimal import Decimal
from types import SimpleNamespace
from fastapi import HTTPException
from pydantic import Field
from core.org_memberships import responsibility_unit, responsible_users, staffed_org_ids, elected_units
from models.budget import Budget
from models.organizational_unit import OrganizationalUnit
from processes import store
from processes.contract import FlexibleDocument, Document, Strict, Amount, Reference, validated
from processes.rules import check_references, OPTIONAL, budget_context
from core import budget_monitoring
from core.board import root, board_name
from processes.thresholds import amounts
from workflows.treasury_review import expected_steps


class Preview(Strict):
    document: FlexibleDocument | Document
    amount: Amount
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    outgoing: bool = False
    voted: bool = False
    treasury: bool = False
    top: bool = False
    sole: bool = False
    blocked: bool = False
    distributed: bool = False
    budgets: list[Reference] = Field(default_factory=list, max_length=50)


def choices(db):
    board = root(db)
    return {'board': dict(id=board.id, name=board.name) if board else None,
            'budgets': [dict(id=b.id, name=b.name, year=b.target_year or (b.start_date and b.start_date.year), unit=b.org_unit_id,
                             voted=bool(b.org_unit and b.org_unit.voted))
                        for b in db.query(Budget).filter_by(is_archived=False).order_by(Budget.name)],
            'units': [dict(id=u.id, name=u.name) for u in db.query(OrganizationalUnit)
                      .filter_by(is_archived=False).order_by(OrganizationalUnit.name)]}


def simulate(db, value):
    from workflows.escalation import _euro
    try:
        names = {r['id']: r['name'] for r in store.catalog(db)}
        doc = validated(value.document.model_dump(exclude_unset=True), list(names))
        check_references(db, doc)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    selected = [db.get(Budget, i) for i in value.budgets]
    if (len(set(value.budgets)) != len(selected) or (not value.distributed and len(selected) > 1)
            or any(not b or b.is_archived for b in selected)):
        raise HTTPException(422, 'Bitte die gewählten Budgets prüfen.')
    warnings = []
    context = budget_context(db, selected)
    units = context['units']
    if not units:
        # Distinct synthetic keys cannot match an actual condition.
        context['units'] = units = {'-1': None, '-2': None} if value.distributed else {'-1': None}
        warnings.append('Ohne Budget bleiben Besetzung und budgetbezogene Bedingungen ungeprüft.')
    amount = Decimal(value.amount)
    cents, remainder = divmod(int(amount * 100), len(units))
    shares = {int(k): Decimal(cents + int(i < remainder)) / 100 for i, k in enumerate(units)}
    own = selected[0].org_unit if selected else None
    highest = own and own.voted and not own.is_archived and not next(elected_units(own.parent), None)
    top = bool(value.top or highest) and value.currency == 'EUR' and not value.distributed
    voted = value.voted or top or bool(selected and selected[0].org_unit and selected[0].org_unit.voted)
    scenario = SimpleNamespace(is_outgoing=value.outgoing, amount=amount, currency=value.currency,
        process_version=SimpleNamespace(document=doc), budget_id=int(next(iter(units))) or None,
        budget_allocations=[SimpleNamespace(budget_id=int(k), amount=shares[int(k)]) for k in units] if value.distributed else [],
        process_context=context,
        top_level_approval=top and not value.outgoing, treasury_review_required=value.sole and not value.outgoing)
    branch = store.selected_branch(doc, scenario, voted, treasurer=value.treasury)
    steps = expected_steps(scenario, branch, doc, include_info=True)
    low, high = amounts(doc, outgoing=value.outgoing)
    lead = any(s['id'] == 'LEAD_APPROVAL' for s in steps)
    info = (value.currency == 'EUR' and amount >= low and not scenario.top_level_approval
            and branch['key'] != 'OUTGOING_TREASURY'
            and not (branch['key'] == 'OUTGOING_ELECTED' and top)
            and (value.outgoing or not lead))
    reasons = []
    if value.distributed:
        if len(selected) > 1:
            reasons.append('Für die Budgetampel wird der Betrag gleichmäßig auf die gewählten Budgets verteilt.')
        reasons.append('Der Gesamtbetrag zählt. Jeder Anteil braucht eine Zustimmung. Direktversand-Ausnahmen entfallen.')
    if value.currency != 'EUR':
        reasons.append('Fremdwährung ohne Umrechnung. Die EUR-Grenzen greifen hier nicht.')
    elif branch['key'] in ('OUTGOING_TREASURY', 'OUTGOING_ELECTED'):
        reasons.append(('Erstellung durch die Kasse hat Vorrang.' if branch['key'] == 'OUTGOING_TREASURY'
                        else 'Das Budget gehört einem gewählten Gremium.') +
                       (' Die zusätzliche Freigabe greift.' if lead else ' Direktversand ist zulässig.'))
    elif scenario.top_level_approval:
        reasons.append('Das höchste gewählte Gremium braucht keine übergeordnete Leitung.')
    else:
        limits = []
        if low.is_finite():
            limits.append(f'Information ab {_euro(low)}')
        if high.is_finite():
            limits.append(f'Freigabe über {_euro(high)}')
        reasons.append(' · '.join(limits) or 'Keine EUR-Wertgrenze für die Leitung.')
    if scenario.treasury_review_required:
        reasons.append('Die einzige Kassenperson gibt das Budget frei. Eine andere Leitungsperson muss zustimmen.')
        separate = doc.get('manual_separation')
        if separate is True or (separate is None and doc.get('bank_statement_closure') is False):
            warnings.append('Manueller Abschluss blockiert. Eine zweite Kassenperson wird benötigt.')
    if info:
        reasons.append('Die Leitung erhält beim Versand eine Information.' if value.outgoing
                       else 'Die Leitung wird nach der Budgetfreigabe informiert. Sie muss nicht zustimmen.')
    # Only use current local assignments. An OIDC directory lookup must
    # never be required for a simulation, nor should it leak personal data.
    staffing = []
    staffed = staffed_org_ids(db) if selected else set()
    for b in selected:
        own = b.org_unit
        owner = responsibility_unit(db, own, staffed=staffed)
        if not owner:
            warnings.append(f'{b.name} · Keine besetzte Budgetverantwortung.')
        else:
            count = len(responsible_users(db, owner.id))
            staffing.append(f'{b.name} · Budgetaufgabe an {owner.name} ({count} zuständig)')
            if count < 2 and any((s.get('review') or {}).get('mode') == 'two' and
                    s['relations'] == ['budget_owner'] and not s['role_ids'] for s in steps):
                warnings.append(f'{b.name} · Nur eine direkte Budgetverantwortung. Zweite berechtigte Person der übergeordneten Ebene prüfen.')
        if lead or info or any('elected_owner' in s['relations'] for s in steps):
            start = own if value.distributed else own.parent if own else None
            target = responsibility_unit(db, start, elected_only=True, staffed=staffed)
            if not target and scenario.treasury_review_required and own and own.voted:
                target = own
            people = responsible_users(db, target.id) if target else []
            if target:
                staffing.append(f'{b.name} · Leitung {target.name} ({len(people)} zuständig)')
            if not any(u.email for u in people):
                warnings.append(f'{b.name} · Besetzung der Leitung und E-Mail-Adresse prüfen.')
            if scenario.treasury_review_required and len(people) < 2:
                warnings.append(f'{b.name} · Prüfen, ob eine andere Leitungsperson als die einzige Kassenperson freigeben kann.')
    if any((s.get('review') or {}).get('mode') == 'two' or s['id'].startswith('REVIEW_') and s['role_ids'] for s in steps):
        warnings.append('App-Rollen, Rechnungszugriff und unabhängige Personen bei Ausführung prüfen.')
    locked = []
    if selected and not value.outgoing:
        policy = budget_monitoring.policy(db)
        foreign = budget_monitoring.foreign_totals(db, list(shares))
        for budget in selected:
            delta = shares[budget.id] if value.currency == 'EUR' else Decimal(0)
            view = budget_monitoring.status(budget, policy, delta=delta,
                foreign=foreign.get(budget.id, (Decimal(0), 0)))
            if view['locked'] and (shares[budget.id] > 0 or budget.plan_status == 'provisional'):
                board = budget_monitoring.board_unit(budget)
                detail = ('Vorläufiger Haushalt' if budget.plan_status == 'provisional' else
                          f"Belastung {_euro(view['used_amount'])} · Sperre ab {_euro(view['limit_eur'])}")
                locked.append((budget.name, board.name if board else board_name(db), detail))
                if not budget_monitoring.board_users(db, budget):
                    warnings.append(f'{budget.name} · Die oberste Einheit hat keine aktive Zuständigkeit.')
    if value.blocked and not locked:
        locked.append(('Beispielbudget', board_name(db), 'Sperre manuell simuliert'))
    effective = []
    for step in steps:
        if step['id'] == 'MARK_AS_PAID':
            for index, (name, board, detail) in enumerate(locked):
                effective.append(dict(id='BOARD' if not index else f'BOARD_{index}', special=True,
                    description=f'Zusätzliche Freigabe · {name}', responsible=board, detail=detail, optional=False))
        review = step.get('review') or {}
        for uid in review.get('assigned', []):
            unit = db.get(OrganizationalUnit, uid)
            people = responsible_users(db, uid)
            if not people or (review.get('inform') and not any(u.email for u in people)):
                warnings.append(f'{unit.name} · Zuständigkeit und E-Mail-Adresse prüfen.')
            else:
                staffing.append(f'{unit.name} · {len(people)} zuständig')
        description = step['description']
        bid = (step.get('review') or {}).get('budget_id')
        if bid is not None:
            label = next((b.name for b in selected if b.id == bid), 'Beispielbudget ' + str(abs(bid)))
            description = description.removesuffix(f' · Budget {bid}') + f' · {label}'
        effective.append(dict(id=step['id'], description=description, responsible=store.responsible_label(db, step, names),
                              optional=step['id'] in OPTIONAL, inform=bool(review.get('inform')), source=(step.get('review') or {}).get('group', step['id']).split('_B')[0]))
    for item in effective:
        if not any(s['id'] == item.get('source') for s in branch['steps']):
            item.pop('source', None)
    skipped = [s['description'] for s in branch['steps'] if s['id'].startswith('REVIEW_')
               and not any(e.get('source') == s['id'] for e in effective)]
    return dict(branch=branch['key'], steps=effective, information=info, reasons=reasons, staffing=staffing, warnings=warnings, skipped=skipped)
