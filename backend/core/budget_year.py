"""Calendar-year budgets. All mutations run in the caller's transaction."""
from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, select

from models.audit import AuditEvent
from models.budget import Budget, BudgetYearPolicy
from models.mailbox import InboxRule
from models.organizational_unit import OrganizationalUnit


def today():
    return datetime.now(ZoneInfo('Europe/Berlin')).date()


def period(year):
    return datetime(year, 1, 1), datetime(year, 12, 31, 23, 59, 59)


def in_year(year):
    return and_(Budget.start_date >= datetime(year, 1, 1), Budget.start_date < datetime(year + 1, 1, 1))


def linked_journal_budgets(rows, selected):
    """Follow explicit transfers in both directions, only through visible budgets."""
    edges = defaultdict(set)
    year_by_id = {}
    for key, previous, year in rows:
        year_by_id[key] = int(year)
        if previous is not None:
            edges[previous].add(key)
            edges[key].add(previous)
    if selected not in year_by_id:
        raise HTTPException(404, 'Budget für die Buchungsübersicht nicht gefunden.')

    # A source can be copied to multiple years. Prefer the shortest path and
    # leave the choice to the user if there are equally close copies in a year.
    linked = {}
    seen = set()
    level = {selected}
    while level:
        candidates = defaultdict(list)
        following = set()
        for key in level:
            candidates[year_by_id[key]].append(key)
            following.update(edges[key])
        for year, keys in candidates.items():
            linked.setdefault(year, keys[0] if len(keys) == 1 else None)
        seen.update(level)
        level = {key for key in following if key not in seen and key in year_by_id}
    return {year: key for year, key in linked.items() if key is not None}


def available():
    day = today()
    return and_(in_year(day.year), Budget.is_archived.is_(False), Budget.retention_purged_at.is_(None),
                Budget.plan_status.in_(('released', 'provisional')),
                Budget.start_date <= datetime.combine(day, time.max),
                Budget.end_date >= datetime.combine(day, time.min))


def bookable(budget):
    day = today()
    return bool(budget and not budget.is_archived and not budget.retention_purged_at
                and budget.plan_status in ('released', 'provisional')
                and budget.start_date and budget.end_date and budget.start_date.year == day.year
                and budget.start_date.date() <= day <= budget.end_date.date())


def require_available(budget):
    if not bookable(budget):
        raise HTTPException(409, 'Bitte ein buchbares Budget des laufenden Geschäftsjahres wählen. '
                            'Budgets „Aus Vorjahr“ benötigen zuerst die Freigabe der Kasse.')


def editable(year):
    if year < today().year:
        raise HTTPException(409, 'Budgets vergangener Geschäftsjahre sind schreibgeschützt.')


def require_editable(budget):
    if not budget.start_date or budget.retention_purged_at:
        raise HTTPException(409, 'Das Budget ist abgeschlossen oder hat kein Geschäftsjahr.')
    editable(budget.start_date.year)


def year_policy(db, *, lock=False):
    query = db.query(BudgetYearPolicy).filter_by(id=1)
    if lock:
        query = query.populate_existing().with_for_update()
    return query.one()


def assign_donation_budget(db, rules, target_id, actor):
    """The locked singleton also serializes switches with year rollover."""
    previous = rules.donation_budget_id
    if previous == target_id:
        return
    rules.donation_budget_id = target_id
    db.add(AuditEvent(actor_id=actor, entity_type='budget', entity_id=str(target_id or previous),
                      action='budget.donation_default',
                      data={'previous_budget_id': previous, 'donation_budget_id': target_id}))
    db.flush()


def update_donation_budget(db, rules, budget, request, actor):
    selected = request.is_donation_default
    if selected is None or 'is_donation_default' not in request.model_fields_set:
        return
    if selected:
        if not bookable(budget):
            raise HTTPException(409, 'Bitte ein aktives Budget des laufenden Geschäftsjahres wählen.')
        if rules.donation_budget_id == budget.id:
            return
        if db.query(Budget.id).filter_by(previous_budget_id=budget.id, target_year=budget.start_date.year + 1,
                                         is_archived=True).first():
            raise HTTPException(409, 'Bitte zuerst das verknüpfte Spendenbudget des Folgejahres reaktivieren.')
        if rules.donation_budget_id != request.expected_donation_budget_id:
            raise HTTPException(409, 'Das Spendenbudget hat sich geändert. Bitte neu laden und den Wechsel prüfen.')
    elif rules.donation_budget_id != budget.id:
        if request.expected_donation_budget_id == budget.id:
            raise HTTPException(409, 'Das Spendenbudget wurde inzwischen geändert. Bitte neu laden.')
        return
    assign_donation_budget(db, rules, budget.id if selected else None, actor)


def require_replaceable(rules, budget):
    if rules.donation_budget_id and rules.donation_budget_id in (budget.id, budget.previous_budget_id):
        raise HTTPException(409, 'Bitte zuerst das Standardbudget für Spenden ändern oder die Zuordnung entfernen.')


def same_name(name):
    return name.strip().casefold()


def successor(db, source, year, status):
    """Lock predecessor before matching a legacy copy or reserving its unique successor."""
    from core.budget_monitoring import schedule
    source = db.query(Budget).filter_by(id=source.id).with_for_update().one()
    found = db.query(Budget).filter_by(previous_budget_id=source.id, target_year=year).with_for_update().first()
    if not found:
        candidates = db.query(Budget).filter(in_year(year), Budget.org_unit_id == source.org_unit_id,
            Budget.previous_budget_id.is_(None)).order_by(Budget.id).with_for_update().all()
        matches = [b for b in candidates if same_name(b.name) == same_name(source.name)]
        if status == 'provisional' and source.id == year_policy(db).donation_budget_id:
            matches = [b for b in matches if not b.is_archived and not b.retention_purged_at]
        if len(matches) > 1:
            raise HTTPException(409, f'„{source.name}“ ist für {year} nicht eindeutig zuordenbar.')
        found = matches[0] if matches else None
    if found:
        found.previous_budget_id, found.target_year = source.id, year
        if status == 'provisional' and found.plan_status == 'carried' and not found.is_archived:
            found.plan_status = 'provisional'
            schedule(db, found.id)
        db.flush()
        return found, False
    start, end = period(year)
    planned = status == 'released'
    if planned and source.start_date and source.end_date and source.start_date.year == source.end_date.year:
        # Keep the original duration of manually transferred sub-year budgets.
        from calendar import monthrange
        def in_target(value):
            day = min(value.day, monthrange(year, value.month)[1])
            return value.replace(year=year, day=day)
        start, end = in_target(source.start_date), in_target(source.end_date)
    amount = source.total_amount if planned else Decimal(0)
    copy = Budget(name=source.name, description=source.description, org_unit_id=source.org_unit_id,
        start_date=start, end_date=end, previous_budget_id=source.id, target_year=year,
        total_amount=amount, remaining_amount=amount, outgoing_target=source.outgoing_target if planned else 0,
        outgoing_amount=0, plan_status=status, color=source.color, notes=source.notes)
    db.add(copy)
    db.flush()
    db.add(AuditEvent(entity_type='budget', entity_id=str(copy.id), action='budget.carried',
        data={'previous_budget_id': source.id, 'year': year, 'status': status}))
    schedule(db, copy.id)
    return copy, True


def follow_rules(db, year):
    """Rules follow linked successors only once they may receive new invoices."""
    if year != today().year:
        return
    matches = db.query(InboxRule, Budget.id).join(Budget, Budget.previous_budget_id == InboxRule.budget_id).filter(
        Budget.target_year == year, available()).order_by(InboxRule.id).with_for_update(of=InboxRule)
    for rule, budget_id in matches:
        rule.budget_id, rule.version = budget_id, rule.version + 1
    db.flush()


def ensure_year(db):
    current = today().year
    rules = year_policy(db)

    def pending(policy):
        if policy.enabled and (policy.last_year or 0) < current:
            return True
        selected = db.get(Budget, policy.donation_budget_id) if policy.donation_budget_id else None
        return bool(selected and selected.start_date.year < current)

    if not pending(rules):
        return False
    rules = year_policy(db, lock=True)
    if not pending(rules):
        return False
    start = (rules.last_year or current - 1) + 1 if rules.enabled else current + 1
    for year in range(start, current + 1):
        previous = db.query(Budget).join(OrganizationalUnit).filter(in_year(year - 1),
            Budget.is_archived.is_(False), Budget.retention_purged_at.is_(None),
            OrganizationalUnit.is_archived.is_(False)).order_by(Budget.id).with_for_update(of=Budget).all()
        for source in previous:
            successor(db, source, year, 'provisional')
        rules.last_year = year
        db.flush()
    if rules.donation_budget_id:
        source = db.get(Budget, rules.donation_budget_id)
        while source.start_date.year < current:
            target, _ = successor(db, source, source.start_date.year + 1, 'provisional')
            if target.is_archived or target.retention_purged_at:
                raise HTTPException(409, 'Das Spendenbudget des Folgejahres ist archiviert. Bitte die Zuordnung prüfen.')
            assign_donation_budget(db, rules, target.id, None)
            source = target
    follow_rules(db, current)
    return True


def record_provisional(invoice, budgets):
    if not invoice.is_outgoing:
        existing = set(invoice.provisional_budget_ids or [])
        # Routing through the unassigned inbox must never erase the board mandate.
        current = {b.id for b in budgets if b.plan_status == 'provisional'}
        if existing and not any(b.id in existing for b in budgets):
            current.update(b.id for b in budgets)
        invoice.provisional_budget_ids = sorted(existing | current) or None


def confirm_payment(db, invoice, actor, requested):
    """Apply the cash year once, after checking the approvals on the original budgets."""
    from copy import deepcopy
    from api.invoices import lock_budgets
    from core import budget_distribution as distribution
    from core.budget_monitoring import schedule
    from core.customer_refunds import reference
    from core.invoice_balance import adjust_budget, outgoing_credits, incoming_cases
    from models.invoice_correction import InvoiceSettlement

    day = today()
    paid = requested or day
    if paid > day or paid.year < day.year - 1 or (
            requested and invoice.invoice_date and paid < invoice.invoice_date.date()):
        raise HTTPException(422, 'Das Bezahldatum muss zwischen Rechnungsdatum und heute im laufenden Jahr oder Vorjahr liegen.')
    from core.invoice_balance import unreversed
    entries = db.query(InvoiceSettlement).filter(unreversed(),
        ((InvoiceSettlement.invoice_id == invoice.id) & InvoiceSettlement.kind.in_(['payment', 'offset'] if invoice.is_supplier_credit else ['payment']))
        | (InvoiceSettlement.offset_invoice_id == invoice.id))
    if entries.filter(InvoiceSettlement.booking_date > paid).first():
        raise HTTPException(422, 'Der Abschluss darf nicht vor einer bereits erfassten Zahlung liegen.')
    net = distribution.amounts(invoice)
    ids = set(net) | distribution.target_budget_ids(invoice.budget_distribution)
    if invoice.budget_id:
        ids.add(invoice.budget_id)
    budgets = lock_budgets(db, *ids)
    if paid.year < day.year and (not budgets or any(
            not b.start_date or b.start_date.year != paid.year for b in budgets)):
        raise HTTPException(409, 'Nur ein laufender Vorgang aus dem Vorjahr darf im Vorjahr abgeschlossen werden.')
    invoice.payment_date = paid
    if reference(invoice) or not any(b.start_date and b.start_date.year < paid.year for b in budgets):
        return
    mapping, chain = {}, {}
    for budget in budgets:
        if not budget.start_date or budget.retention_purged_at or budget.start_date.year > paid.year:
            raise HTTPException(409, 'Die Budgets des Vorgangs können nicht eindeutig zugeordnet werden.')
        target = budget
        chain[budget.id, budget.start_date.year] = budget.id
        for year in range(budget.start_date.year + 1, paid.year + 1):
            target, _ = successor(db, target, year, 'carried')
            chain[budget.id, year] = target.id
        mapping[budget.id] = target.id
    if len(set(mapping.values())) != len(ids):
        raise HTTPException(409, 'Die Budgetanteile lassen sich nicht eindeutig übertragen.')

    def remap(shares):
        return {str(mapping[int(k)]): value for k, value in shares.items()}

    if invoice.is_supplier_credit:
        # SupplierCreditShare already assigns each receipt to its own cash year.
        net.clear()
    elif invoice.is_outgoing:
        for credit in outgoing_credits(db, invoice).filter_by(state='issued'):
            inputs = deepcopy(credit.inputs)
            for key, value in inputs['budget_shares'].items():
                net[int(key)] -= Decimal(value)
            inputs['budget_shares'] = remap(inputs['budget_shares'])
            for pos in inputs.get('positions', []):
                pos['budget_shares'] = remap(pos['budget_shares'])
            credit.inputs = inputs
    else:
        for case in incoming_cases(db, invoice).filter_by(kind='partial'):
            for key, value in (case.budget_released or {}).items():
                net[int(key)] -= Decimal(value)
            if case.budget_id:
                case.budget_id = mapping[case.budget_id]
            if case.budget_credit:
                case.budget_credit = remap(case.budget_credit)
            if case.budget_released:
                case.budget_released = remap(case.budget_released)

    # Keep cash already received/paid before January in that ledger. Approval
    # allocations still describe the full invoice, separate from this projection.
    from core.invoice_balance import proportional
    from models.invoice import InvoiceYearShare
    earlier = {}
    # An offset on the payable side is already settled in the offset year.
    # Supplier credits keep their separate per-receipt shares instead.
    for entry in entries.filter(InvoiceSettlement.booking_date < paid.replace(month=1, day=1),
                                (InvoiceSettlement.kind == 'payment') |
                                (InvoiceSettlement.offset_invoice_id == invoice.id)).order_by(InvoiceSettlement.booking_date):
        year = entry.booking_date.year
        earlier[year] = (earlier.get(year, (Decimal(0),))[0] + entry.amount, entry.booking_date)
    for year, (total, booking_date) in earlier.items():
        for key, part in proportional(total, net).items():
            if not part:
                continue
            original = chain[key, year]
            db.add(InvoiceYearShare(invoice_id=invoice.id, budget_id=original, target_id=mapping[key],
                                    amount=part, booking_date=booking_date))
            if key != original:
                adjust_budget(db, invoice, key, part, 'invoice.year_release')
                adjust_budget(db, invoice, original, -part, 'invoice.year_reserve')
                schedule(db, original, actor_id=actor)
            net[key] -= part
    for key, amount in sorted(net.items()):
        if key != mapping[key]:
            adjust_budget(db, invoice, key, amount, 'invoice.year_release')
            adjust_budget(db, invoice, mapping[key], -amount, 'invoice.year_reserve')
    # Approval evidence stays bound to the capture-year budgets. A payment or
    # later return may instead refer to their successors in the cash ledger.
    if invoice.process_context and 'units' in invoice.process_context:
        context = invoice.process_context
        posted = context.get('posted', {})
        invoice.process_context = {**context, 'posted': {
            key: mapping[posted.get(key, int(key))] for key in context['units']}}
    if invoice.budget_id:
        invoice.budget_id = mapping[invoice.budget_id]
    for allocation in invoice.budget_allocations:
        allocation.budget_id = mapping[allocation.budget_id]
    if invoice.budget_distribution:
        lines = deepcopy(invoice.budget_distribution)
        for line in lines:
            for share in line['shares']:
                share['budget_id'] = mapping[share['budget_id']]
        invoice.budget_distribution = lines
    db.add(AuditEvent(actor_id=actor, entity_type='invoice', entity_id=str(invoice.id),
        action='invoice.budget_year', data={'payment_date': paid.isoformat(),
            'budgets': {str(key): target for key, target in mapping.items()}}))
    db.flush()
    db.expire(invoice, ['budget'])
    for allocation in invoice.budget_allocations:
        db.expire(allocation, ['budget'])
    schedule(db, *ids, *mapping.values(), actor_id=actor)


def referenced_ids(db, ids):
    """Account for bookings as well as other references which prevent a safe delete."""
    if not ids:
        return set()
    from models import registry  # ensure all foreign keys are registered
    from database import Base
    result = set()
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            if fk.target_fullname == 'budgets.id' and fk.ondelete != 'CASCADE':
                result.update(db.scalars(select(fk.parent).where(fk.parent.in_(ids)).distinct()))
    return result
