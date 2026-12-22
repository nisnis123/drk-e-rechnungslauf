"""One accounting amount per invoice and budget, including legacy single budgets."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import or_, select, union_all
from core.invoice_document import rounded
from models.invoice import Invoice, InvoiceBudgetAllocation
from models.budget import Budget
from schema.budget_distribution import DistributionLine

APPROVAL = dict(id='BUDGET_ALLOCATION_APPROVAL', description='Alle betroffenen Budgetverantwortlichen geben ihre Anteile frei',
                action='Budgetanteile freigeben', role_ids=[], relations=['budget_owner'])


def distributed(invoice):
    # An explicitly enabled distribution retains scoped approval evidence even
    # when all current shares happen to land in the same budget.
    return bool(getattr(invoice, 'budget_allocations', []))


def amounts(invoice):
    return ({a.budget_id: a.amount for a in invoice.budget_allocations} if invoice.budget_allocations
            else {invoice.budget_id: invoice.amount} if invoice.budget_id else {})


def target_budget_ids(lines):
    return {share.budget_id if hasattr(share, 'budget_id') else share['budget_id']
            for line in lines or [] for share in (line.shares if hasattr(line, 'shares') else line['shares'])}


def scope(budget_ids):
    return or_((~Invoice.budget_allocations.any()) & Invoice.budget_id.in_(budget_ids),
        Invoice.budget_allocations.any(InvoiceBudgetAllocation.budget_id.in_(budget_ids)))


def accounting_rows():
    return union_all(select(Invoice.id.label('invoice_id'), Invoice.budget_id, Invoice.amount).where(
        ~Invoice.budget_allocations.any()), select(InvoiceBudgetAllocation.invoice_id,
        InvoiceBudgetAllocation.budget_id, InvoiceBudgetAllocation.amount)).subquery()


def source_lines(metadata):
    result, groups = {}, defaultdict(list)
    for index, item in enumerate((metadata or {}).get('posten') or [], 1):
        net = item.get('positions_gesamtpreis_netto')
        if net is None:
            continue
        net = Decimal(str(net))
        key, rate = str(item.get('positionsnummer') or index), Decimal(str(item.get('umsatzsteuersatz') or 0))
        result[key] = dict(amount=net,
            quantity=Decimal(str(item['menge'])) if item.get('menge') is not None else None)
        groups[(item.get('steuerkategorie'), rate)].append(key)
    for (_, rate), keys in groups.items():
        base, previous_tax = Decimal(0), Decimal(0)
        for key in keys:
            base += result[key]['amount']
            tax = rounded(base * rate / 100)
            result[key]['amount'] += tax - previous_tax
            previous_tax = tax
    # Keep one cent of VAT rounding on the last distributable line, including returns.
    gross = (metadata or {}).get('gesamtbetrag_brutto')
    if result and gross is not None:
        delta = Decimal(str(gross)) - sum(v['amount'] for v in result.values())
        last = next((row for row in reversed(result.values()) if row['amount']), None)
        if last and abs(delta) <= Decimal('0.01') and last['amount'] + delta != 0:
            last['amount'] += delta
    return result


def document_lines(document):
    result = {p.positionsnummer: dict(amount=p.net, quantity=p.menge) for p in document.posten}
    for group in document.tax_groups:
        lines = [p for p in document.posten if p.steuerkategorie == group['category'] and p.umsatzsteuersatz == group['rate']]
        base, previous_tax = Decimal(0), Decimal(0)
        for item in lines:
            base += item.net
            tax = rounded(base * group['rate'] / 100)
            result[item.positionsnummer]['amount'] += tax - previous_tax
            previous_tax = tax
    return result


def validate_sources(lines, sources):
    for line in lines or []:
        source = sources.get(line.position)
        if not source or source['amount'] != line.amount or (line.quantity is not None and source['quantity'] != line.quantity):
            raise HTTPException(422, 'Die zu verteilende Position oder Menge weicht vom Rechnungsoriginal ab.')


def replace(db, invoice, lines, actor, global_finance, *, previous=None, unchanged_assignment=False):
    from api.invoices import can_access_budget, lock_budgets, update_budget_remaining_amount, update_budget_outgoing_amount
    lines = [DistributionLine.model_validate(line) for line in lines] if lines else []
    if len({line.position for line in lines}) != len(lines):
        raise HTTPException(422, 'Jede Rechnungsposition darf nur einmal verteilt werden.')
    # Negative values must come from the incoming original, even for a manually
    # reviewed XML. Never let a free-form entry create a credit against a budget.
    signed = [line for line in lines if line.amount < 0 or (line.quantity or 0) < 0]
    if signed:
        if invoice.is_outgoing or invoice.document_format != 'incoming':
            raise HTTPException(422, 'Negative Positionen sind nur aus einer Eingangsrechnung zulässig.')
        validate_sources(signed, source_lines((invoice.document_data or {}).get('metadata')))
    allocated = sum((line.amount for line in lines), Decimal(0))
    if allocated > invoice.amount:
        raise HTTPException(422, 'Die verteilten Positionen überschreiten den Rechnungsbetrag.')
    target = defaultdict(Decimal)
    for line in lines:
        for share in line.shares:
            target[share.budget_id] += share.amount
    target[invoice.budget_id] += invoice.amount - allocated
    for budget_id, amount in target.items():
        if amount < 0:
            raise HTTPException(422, f'Die Abzüge für Budget B{budget_id} übersteigen die zugeordneten Beträge.')
    target = {key: value for key, value in target.items() if value > 0}
    if invoice.amount == 0:
        target = {invoice.budget_id: Decimal(0)}
    old = amounts(invoice) if previous is None else previous
    requested = set(target) | {invoice.budget_id} | target_budget_ids(lines)
    budgets = {b.id: b for b in lock_budgets(db, *old, *requested)}
    from core.budget_year import record_provisional, require_available
    for budget_id in requested:
        budget = budgets.get(budget_id)
        if not can_access_budget(db, budget_id, actor, global_finance):
            raise HTTPException(403, 'Kein Zugriff auf eines der ausgewählten Budgets.')
        if not budget or budget.is_archived or budget.retention_purged_at:
            raise HTTPException(409, 'Ein ausgewähltes Budget ist nicht mehr verfügbar.')
        if not unchanged_assignment or old != target:
            require_available(budget)
    if any(not can_access_budget(db, bid, actor, global_finance) for bid in old):
        raise HTTPException(403, 'Für Änderungen an der Verteilung ist Zugriff auf alle betroffenen Budgets erforderlich.')
    if any(a.approved_by is not None for a in invoice.budget_allocations):
        raise HTTPException(409, 'Nach Beginn der Budgetfreigabe kann die Verteilung nicht mehr geändert werden.')
    # A description-only correction keeps the existing reservation, scope and
    # approvals even if new bookings in that fiscal year are no longer allowed.
    if unchanged_assignment and old == target:
        return False
    record_provisional(invoice, [budgets[k] for k in target])
    invoice.budget_distribution = [line.model_dump(mode='json') for line in lines] or None
    # Delete and reinsert under the parent invoice lock; no stale approved rows.
    invoice.budget_allocations.clear()
    db.flush()
    if lines:
        invoice.budget_allocations = [InvoiceBudgetAllocation(budget_id=k, amount=v) for k, v in target.items() if v > 0]
    db.flush()
    from core.customer_refunds import reference
    if reference(invoice) or invoice.is_supplier_credit:
        from models.audit import BudgetEntry
        # Retain the link to each budget's journal without reserving expense funds.
        for budget_id in sorted(set(target) - set(old)):
            db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice.id, incoming_delta=0,
                               outgoing_delta=0, reason='invoice.credit_reference' if invoice.is_supplier_credit else 'invoice.customer_refund_reference'))
        return old != target
    adjust = update_budget_outgoing_amount if invoice.is_outgoing else update_budget_remaining_amount
    for budget_id in sorted(set(old) | set(target)):
        delta = target.get(budget_id, Decimal(0)) - old.get(budget_id, Decimal(0))
        if delta:
            adjust(db, budget_id, delta, invoice.id)
    return old != target


def release(db, invoice):
    from core.customer_refunds import reference
    if reference(invoice) or invoice.is_supplier_credit:
        return
    from api.invoices import lock_budgets, update_budget_remaining_amount, update_budget_outgoing_amount
    totals = amounts(invoice)
    if invoice.is_outgoing:
        from core.invoice_balance import balance, outgoing_credits, proportional
        from models.invoice_correction import OutgoingCredit
        if (invoice.return_review or {}).get('decision') == 'stop':
            # A returned instalment doesn't invalidate the other receipts. A retained
            # discount has already reduced the reservation in the budget journal.
            from core.payment_discount import reduced_income_shares
            value = balance(db, invoice)
            totals = reduced_income_shares(invoice, value.reduction)
            received = proportional(value.paid + value.offset_in, totals)
            totals = {key: amount - received.get(key, 0) for key, amount in totals.items()}
        for inputs, in outgoing_credits(db, invoice).filter_by(state='issued').with_entities(OutgoingCredit.inputs):
            for key, value in inputs['budget_shares'].items():
                totals[int(key)] -= Decimal(value)
    else:
        from core.invoice_balance import incoming_cases
        for credit in incoming_cases(db, invoice).filter_by(kind='partial'):
            for key, value in (credit.budget_released or {}).items():
                totals[int(key)] -= Decimal(value)
    lock_budgets(db, *totals)
    adjust = update_budget_outgoing_amount if invoice.is_outgoing else update_budget_remaining_amount
    for budget_id, amount in sorted(totals.items()):
        adjust(db, budget_id, -amount, invoice.id)


def expected_steps(invoice, steps):
    steps = deepcopy(steps)
    if distributed(invoice) and not any(s['id'] == 'BUDGET_APPROVAL' for s in steps):
        steps.insert(0, deepcopy(APPROVAL))
    if distributed(invoice) and invoice.currency == 'EUR':
        from processes.thresholds import amounts as thresholds
        from processes.standard_v2 import LEAD
        version = getattr(invoice, 'process_version', None)
        approval_above = thresholds(version.document if version else {}, outgoing=invoice.is_outgoing)[1]
        if invoice.amount > approval_above and not any(s['id'] == 'LEAD_APPROVAL' for s in steps):
            budget_position = next(i for i, s in enumerate(steps) if s['id'] in {'BUDGET_APPROVAL', APPROVAL['id']})
            steps.insert(budget_position + 1, deepcopy(LEAD))
    return steps


def covered(db, invoice, user_id, *, direct_only=False, direct_org_ids=None, leadership=False, staffed=None):
    from core.access import responsible_org_ids
    from core.org_memberships import assignments_for, elected_units, responsibility_unit
    direct = direct_org_ids if direct_org_ids is not None else {a.org_unit_id for a in assignments_for(db, user_id) if a.responsible}
    if not leadership:
        if not direct_only:
            org_ids = set(responsible_org_ids(db, user_id))
            return [a for a in invoice.budget_allocations if a.approved_by is None and a.budget.org_unit_id in org_ids]
        return [a for a in invoice.budget_allocations if a.approved_by is None
                and (unit := responsibility_unit(db, a.budget.org_unit, staffed=staffed)) and unit.id in direct]
    pending = [a for a in invoice.budget_allocations if a.lead_approved_by is None]
    if direct_only:
        return [a for a in pending if (unit := responsibility_unit(db, a.budget.org_unit, elected_only=True,
                                                                  staffed=staffed)) and unit.id in direct]
    return [a for a in pending if any(unit.id in direct for unit in elected_units(a.budget.org_unit))]


def is_budget_step(invoice, step):
    return distributed(invoice) and step is not None and step.step_id in {'BUDGET_APPROVAL', APPROVAL['id']}


def is_scoped_step(invoice, step):
    return is_budget_step(invoice, step) or (distributed(invoice) and step is not None and step.step_id == 'LEAD_APPROVAL')
