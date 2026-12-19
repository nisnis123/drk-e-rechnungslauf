"""One decimal-based policy for UI, notifications and payment authorization."""
from decimal import Decimal
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, object_session
from core.browser_sessions import utcnow
from models.budget import Budget
from models.budget_monitoring import BudgetMonitoringPolicy, BudgetLimitApproval
from models.audit import AuditEvent

LABELS = dict(provisional='Vorläufig · zusätzliche Freigabe erforderlich', carried='Aus Vorjahr', green='Im Rahmen', yellow='Vorwarnung', orange='Warnstufe', red='Gesperrt',
              purple='Ausgenommen · überschritten', exempt='Ausgenommen',
              unplanned='Unter Freigabegrenze', archived='Archiviert', disabled='Budgetampel deaktiviert')
PAYMENT_STEPS = {'MARK_AS_PAID', 'PAID'}


def validate_exemption(enabled, reason, reference):
    from fastapi import HTTPException
    if not enabled and (not (reason or '').strip() or not (reference or '').strip()):
        raise HTTPException(422, 'Für eine Ausnahme sind Begründung und Beschlussreferenz erforderlich.')


def notice_current(db, event, budget):
    if not budget:
        return False
    view = statuses(db, [budget])[budget.id]
    return (view['locked'] if event.kind == 'budget_locked' else
            view['state'] in {'yellow', 'orange'} and view['label'] in event.detail)


def policy(db, *, locked=False):
    query = db.query(BudgetMonitoringPolicy).filter_by(id=1)
    return (query.populate_existing().with_for_update() if locked else query).one()


def policy_view(value):
    return {k: getattr(value, k) for k in ('revision', 'enabled', 'yellow_enabled', 'orange_enabled',
                                         'red_enabled', 'yellow', 'orange', 'red', 'zero_limit')}


def foreign_totals(db, ids):
    if not ids:
        return {}
    from core.budget_journal import journal_queries
    entries, _ = journal_queries(ids)
    return {r.budget_id: (r.amount or Decimal(0), r._mapping['count']) for r in db.execute(
        select(entries.c.budget_id, func.sum(entries.c.amount).label('amount'), func.count().label('count'))
        .where(entries.c.kind == 'expense', entries.c.currency != 'EUR',
               entries.c.payment_state != 'rejected').group_by(entries.c.budget_id))}


def status(budget, rules, *, foreign=(Decimal(0), 0), delta=Decimal(0)):
    # The reservation balance includes nominal foreign amounts. Remove them;
    # unvalued foreign invoices retain their existing currency controls.
    used = max(Decimal(0), Decimal(budget.total_amount or 0) - Decimal(budget.remaining_amount or 0) - foreign[0] + delta)
    total = Decimal(budget.total_amount or 0)
    percent = used * 100 / total if total > 0 else None
    active = rules.enabled is not False and any(getattr(rules, k) is not False for k in
                                              ('yellow_enabled', 'orange_enabled', 'red_enabled'))
    active = active and (total > 0 or rules.red_enabled is not False)
    enabled = active and budget.monitoring_enabled is not False
    limit = total * rules.red / 100 if total > 0 else rules.zero_limit
    if budget.is_archived or budget.retention_purged_at:
        state = 'archived'
    elif budget.plan_status in ('provisional', 'carried'):
        state = budget.plan_status
    elif not active:
        state = 'disabled'
    elif not enabled:
        state = 'purple' if used > total else 'exempt'
    elif total == 0:
        state = 'red' if rules.red_enabled is not False and used >= rules.zero_limit else 'unplanned'
    else:
        state = ('red' if rules.red_enabled is not False and percent >= rules.red else
                 'orange' if rules.orange_enabled is not False and percent >= rules.orange else
                 'yellow' if rules.yellow_enabled is not False and percent >= rules.yellow else 'green')
    return dict(state=state, label=LABELS[state], locked=state in ('red', 'provisional'),
                enabled=enabled or state == 'provisional',
                used_amount=used, percentage=percent, limit_eur=limit, zero_plan=total == 0,
                unconverted_count=foreign[1], policy_revision=rules.revision)


def statuses(db, budgets, *, rules=None):
    budgets = list(budgets)
    rules = rules or policy(db)
    foreign = foreign_totals(db, [b.id for b in budgets])
    return {b.id: status(b, rules, foreign=foreign.get(b.id, (Decimal(0), 0))) for b in budgets}


def model_status(budget):
    db = object_session(budget)
    return statuses(db, [budget])[budget.id] if db else None


def board_unit(budget):
    unit, seen = budget.org_unit, set()
    while unit and unit.id not in seen:
        seen.add(unit.id)
        if unit.parent is None:
            return unit if not unit.is_archived else None
        unit = unit.parent
    return None


def board_users(db, budget):
    from core.org_memberships import responsible_users, staffed_org_ids
    unit = board_unit(budget)
    return responsible_users(db, unit.id) if unit and unit.id in staffed_org_ids(db) else []


def schedule(db, *ids, actor_id=None):
    db.info.setdefault('budget_monitoring_pending', set()).update(i for i in ids if i)
    if actor_id is not None:
        db.info['budget_monitoring_actor'] = actor_id


def notify_exemption(db, budget, actor_id):
    from workflows.notifications import internal_mail
    emails = sorted({u.email for u in board_users(db, budget) if u.email})
    if not emails:
        return
    mail = internal_mail(db=db, budget=budget, actor_id=actor_id, kind='budget_updated',
        subject='Budgetüberwachung geändert: ' + budget.name,
        text_body=('Überwachung aktiv.' if budget.monitoring_enabled else
                   'Von der Ampelüberwachung ausgenommen.') +
                   '\nBegründung: ' + (budget.monitoring_reason or '–') +
                   '\nBeschlussreferenz: ' + (budget.monitoring_reference or '–'))
    mail.add_address('to', emails)
    mail.send()


def message(budget, view):
    from workflows.escalation import _euro
    measure = (_euro(view['used_amount']) + ' Belastung; absolute Sperrgrenze ' + _euro(view['limit_eur'])
               if view['zero_plan'] else f"{view['percentage']:.2f}".replace('.', ',') + ' % Belastung')
    return (f"Budget „{budget.name}“: {view['label']}.\n{measure}.\n"
            f"Ausgabenplan: {_euro(budget.total_amount)}. Belastung einschließlich offener Rechnungen: {_euro(view['used_amount'])}.\n"
            + (f"Das Budget ist um {_euro(view['used_amount'] - budget.total_amount)} überschritten.\n"
               if view['used_amount'] > budget.total_amount else '')
            + (f'Weitere Ausgaben benötigen die zusätzliche Freigabe durch {board_unit(budget).name if board_unit(budget) else "das oberste Gremium"}. Erfassung und sachliche Prüfung bleiben möglich. Eine Einzelfreigabe hebt die Budgetsperre nicht auf.'
               if view['locked'] else 'Bitte die Budgetentwicklung prüfen.'))


def reconcile(db, ids=None, *, actor_id=None):
    query = db.query(Budget).filter(Budget.retention_purged_at.is_(None)).order_by(Budget.id)
    if ids is not None:
        query = query.filter(Budget.id.in_(ids))
    budgets = query.populate_existing().with_for_update().all()
    views = statuses(db, budgets)
    from core.org_memberships import effective_responsible_users
    from workflows.notifications import internal_mail
    for budget in budgets:
        view, previous = views[budget.id], budget.monitoring_state
        if view['state'] == previous:
            continue
        if view['locked']:
            budget.monitoring_generation += 1
        budget.monitoring_state = view['state']
        db.add(AuditEvent(actor_id=actor_id, entity_type='budget', entity_id=str(budget.id),
                         action='budget.monitoring_state', data={'previous': previous, **{
                             k: str(v) if isinstance(v, Decimal) else v for k, v in view.items()}}))
        if view['state'] not in {'yellow', 'orange', 'red'}:
            continue
        users = board_users(db, budget)
        if view['locked']:
            users += effective_responsible_users(db, budget.org_unit)
        emails = sorted({u.email for u in users if u.email})
        if emails:
            mail = internal_mail(db=db, budget=budget, actor_id=actor_id,
                kind='budget_locked' if view['locked'] else 'budget_warning',
                subject=('Budget gesperrt: ' if view['locked'] else 'Budgethinweis: ') + budget.name,
                text_body=message(budget, view))
            mail.add_address('to', emails)
            mail.send()
    db.flush()
    return views


@event.listens_for(Session, 'before_commit')
def flush_monitoring(db):
    ids = db.info.pop('budget_monitoring_pending', set())
    actor = db.info.pop('budget_monitoring_actor', None)
    if ids:
        db.flush()
        reconcile(db, ids, actor_id=actor)


@event.listens_for(Session, 'after_rollback')
def clear_pending(db):
    db.info.pop('budget_monitoring_pending', None)
    db.info.pop('budget_monitoring_actor', None)


def requirements(db, invoice, actor_id=None):
    from core.budget_distribution import amounts
    from core.customer_refunds import reference
    from workflows.notification_dispatch import CLOSED
    if invoice.is_outgoing or invoice.is_archived or invoice.status in CLOSED or ((reference(invoice) or invoice.is_supplier_credit) and not invoice.provisional_budget_ids):
        return []
    shares = amounts(invoice)
    budgets = db.query(Budget).filter(Budget.id.in_(shares)).order_by(Budget.id).all()
    views, rules = statuses(db, budgets), policy(db)
    result = []
    for budget in budgets:
        view = views[budget.id]
        foreign = invoice.currency not in {None, '', 'EUR'}
        provisional = budget.id in (invoice.provisional_budget_ids or [])
        if not provisional and (invoice.is_supplier_credit or not view['enabled'] or not view['locked'] or shares[budget.id] <= 0):
            continue
        evidence = db.query(BudgetLimitApproval).filter_by(invoice_id=invoice.id, budget_id=budget.id,
            board_unit_id=board_unit(budget).id if board_unit(budget) else -1,
            content_revision=invoice.budget_control_revision, policy_revision=rules.revision,
            generation=budget.monitoring_generation, amount=shares[budget.id]).order_by(BudgetLimitApproval.id.desc()).first()
        approvers = {a.approved_by for a in invoice.budget_allocations if a.approved_by}
        approvers |= {s.completed_by for s in invoice.workflows if s.step_id == 'BUDGET_APPROVAL' and s.completed}
        users = board_users(db, budget)
        board = board_unit(budget)
        own_board = bool(board and board.id == budget.org_unit_id)
        can_approve = actor_id in {u.id for u in users} and (own_board or actor_id not in approvers)
        result.append(dict(budget_id=budget.id, budget_name=budget.name, amount=shares[budget.id],
            monitoring=view, provisional=provisional, required=evidence is None, can_approve=bool(can_approve),
            reason=('Vorläufige Haushaltsführung.' if provisional else
                    'EUR-Bewertung der Fremdwährung fehlt.' if foreign else 'Sperrgrenze erreicht.'),
            approved_by=evidence.actor_id if evidence else None,
            own_board=own_board,
            approved_at=evidence.created_at if evidence else None))
    return result


def pending(db, invoice):
    return any(r['required'] for r in requirements(db, invoice))


def board_task(db, invoice, step, actor_id=None):
    return bool(step and step.step_id in PAYMENT_STEPS and any(
        r['required'] and (actor_id is None or r['can_approve']) for r in requirements(db, invoice, actor_id)))
