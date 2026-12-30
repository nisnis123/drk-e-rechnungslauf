"""Read-only, permission-scoped work queues; never load or validate document bytes.

Assignment is not permission to execute: detail views and commands still check
originals, signatures, current roles and the invoice revision independently.
"""
from core.board import board_name
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, null, or_, select
from sqlalchemy.orm import joinedload, load_only, selectinload

from core.access import roles_for, responsible_org_ids
from core import failed_delivery
from core.invoice_balance import balance
from core.payment_returns import TASKS as RETURN_TASKS, permitted_tasks
from core.org_memberships import assignments_for
from models.budget import Budget
from models.invoice import Invoice, InvoiceStatus, PAID_INVOICE_STATUSES
from models.invoice_correction import InvoiceSettlement
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.process import AppRole
from models.user import User
from models.workflows import Workflows
from processes.store import require_verified, validate_invoice_flow
from workflows.action_validaton_utils import ActionValidationUtils
from workflows.approval_policy import approval_evidence, independent_review_permission, modern
from core.budget_distribution import scope as invoice_scope
from core.payment_detection import block_pending, collection_step
from core.customer_refunds import delivery_action
from core.self_billing import delivery, delivery_role

PAID = PAID_INVOICE_STATUSES | {InvoiceStatus.ARCHIVED}
CLOSED = PAID | {InvoiceStatus.REJECTED}
WAITING = {InvoiceStatus.OUT_SENT_AWAITING_PAYMENT, InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT,
           InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT, InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE}
FOLLOWUP = {'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED'}
PAYMENT_STEPS = {'PAID', 'MARK_AS_PAID', 'PROCESS_CLOSED', 'OUT_PAYMENT_RECEIVED_BOOKED'}
PAGE_SIZE = 8
PERSONAL_PAGE_SIZE = 3


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def page(items, number, *, size=PAGE_SIZE):
    total = len(items)
    pages = max(1, (total + size - 1) // size)
    number = min(number, pages)
    return {'items': items[(number - 1) * size:number * size],
            'total': total, 'page': number, 'pages': pages}


def step_display(step, outgoing):
    if not step:
        return 'review', 'Prozess prüfen', 'Öffnen'
    key = step.step_id
    if outgoing and key in FOLLOWUP:
        return 'payment', 'Zahlungseingang / Mahnung prüfen', 'Prüfen'
    if key in {'MARK_AS_PAID', 'PAID'}:
        return 'payment', 'Zahlung bestätigen', 'Zahlung prüfen'
    if key == 'SENT2CUSTOMER':
        return 'send', 'Rechnung prüfen und versenden', 'Versand prüfen'
    if key in {'LEAD_APPROVAL', 'PENDING_GL_APPROVAL'}:
        return 'approval', 'Leitungsfreigabe', 'Freigabe prüfen'
    if key in {'INVOICE_OK', 'INVOICE_OK_NOTIFY', 'CHECKED_BY_BUDGET_OWNER2GL'}:
        return 'approval', 'Rechnung freigeben', 'Freigabe prüfen'
    if key in {'SEND2CHECK', 'SEND2CHECK51', 'ASSIGNED', 'PENDIG', 'FOREIGN_REVIEW'}:
        return 'review', 'Rechnung prüfen' if outgoing else 'Sachlich prüfen', 'Prüfen'
    if key in {'CHECKED', 'APPROVED_BY_GL_INFO_SENT', 'SEND2PAY'}:
        return 'approval', 'Zur Zahlung weitergeben', 'Weitergabe prüfen'
    if key == 'BUDGET_APPROVAL':
        return 'review', 'Sachlich prüfen', 'Prüfen'
    return 'review', step.action or step.description, 'Prüfen'


def build_workspace(db, token, access, *, task_page=1, task_filter='all', info_page=1,
                    info_filter='all', debit_page=1, unit_id=None, unit_page=1, now=None, tasks_only=False):
    now = utc(now or datetime.now(timezone.utc))
    today = now.date()
    user_id = User.get_internal_id_by_keycloak_id(db, token['sub'])
    roles = roles_for(token)
    assignments = assignments_for(db, user_id) if user_id else []
    direct = {a.org_unit_id for a in assignments if a.responsible}
    member_units = {a.org_unit_id for a in assignments}
    finance_ids = set(access['finance_org_ids'])

    # Retain identity-map references for hierarchy traversal, without per-row
    # queries. Only financial scopes below are ever serialized to the client.
    units = {u.id: u for u in db.query(OrganizationalUnit).all()}
    from core.org_memberships import staffed_org_ids
    staffed = staffed_org_ids(db)
    leads = {u for u in direct if units[u].voted or any(c.parent_id == u for c in units.values())}
    leadership_ids = (set() if tasks_only else finance_ids if 'treasurer' in roles else
                      set(responsible_org_ids(db, user_id)) & finance_ids if leads else set())
    if unit_id is not None and (not leadership_ids or (unit_id != 0 and unit_id not in leadership_ids)):
        raise HTTPException(403, 'Kein Leitungszugriff auf diese Vorgänge.')

    recent_since = now - timedelta(days=7)
    workflow_payments = select(Workflows.invoice_id, Workflows.completed_at.label('recorded_at')).where(
        Workflows.completed.is_(True), Workflows.completed_by.is_not(None),
        Workflows.step_id.in_(PAYMENT_STEPS), Workflows.completed_at > recent_since)
    recorded_payments = select(InvoiceSettlement.invoice_id, InvoiceSettlement.created_at.label('recorded_at')).join(
        Invoice, Invoice.id == InvoiceSettlement.invoice_id).where(
        Invoice.is_outgoing.is_(True), Invoice.status.in_(PAID_INVOICE_STATUSES),
        InvoiceSettlement.kind == 'payment', InvoiceSettlement.created_at > recent_since)
    payments = workflow_payments.union_all(recorded_payments).subquery()
    paid_at = db.query(payments.c.invoice_id, func.max(payments.c.recorded_at).label('paid_at')).group_by(
        payments.c.invoice_id).subquery()
    # Treasury follows all receivables in its financial scope, including the
    # seven-day payment history, without needing a direct budget assignment.
    payment_scope = or_('treasurer' in roles, Invoice.creator_id == user_id,
        invoice_scope(db.query(Budget.id).filter(Budget.org_unit_id.in_(member_units)).statement))
    open_condition = and_(Invoice.is_archived.is_(False), Invoice.status.notin_(CLOSED))
    block_condition = and_(Invoice.is_outgoing.is_(False), Invoice.payment_method == 'direct_debit',
                           Invoice.status == InvoiceStatus.REJECTED, Invoice.direct_debit_blocked_at.is_(None))
    recent_condition = and_(Invoice.is_outgoing.is_(True), payment_scope, Invoice.status.in_(PAID),
                            paid_at.c.paid_at <= now)
    # Menu counts use the same assignment checks, without fetching payment history.
    invoices = db.query(Invoice, null() if tasks_only else paid_at.c.paid_at).join(Budget)
    follow_up = Invoice.return_review['pending'].as_boolean().is_(True)
    if tasks_only:
        invoices = invoices.filter(or_(open_condition, block_condition, follow_up))
    else:
        invoices = invoices.outerjoin(paid_at, paid_at.c.invoice_id == Invoice.id).filter(
            or_(open_condition, recent_condition, block_condition, follow_up))
    from processes.units import pending_ids, review_access
    candidates = pending_ids(db, direct)
    invoices = invoices.filter(or_(Invoice.id.in_(candidates),
        invoice_scope(db.query(Budget.id).filter(Budget.org_unit_id.in_(finance_ids)).statement))).options(
        load_only(Invoice.id, Invoice.version, Invoice.return_review, Invoice.bank_review, Invoice.waiver_request, Invoice.invoice_number, Invoice.description, Invoice.amount, Invoice.cash_paid_amount, Invoice.payment_amount,
                  Invoice.currency, Invoice.supplier_name, Invoice.customer_name, Invoice.due_date, Invoice.extraction_source,
                  Invoice.status, Invoice.is_archived, Invoice.is_outgoing, Invoice.is_supplier_credit, Invoice.expense_reduction, Invoice.creator_id, Invoice.dispatch_data,
                  Invoice.budget_id, Invoice.process_version_id, Invoice.process_branch,
                  Invoice.treasury_review_required, Invoice.top_level_approval, Invoice.payment_method, Invoice.direct_debit_blocked_at),
        joinedload(Invoice.budget).load_only(Budget.id, Budget.name, Budget.org_unit_id).joinedload(Budget.org_unit),
        joinedload(Invoice.process_version), selectinload(Invoice.workflows)).all()
    pending_mail = set(db.scalars(db.query(MailOutbox.invoice_id).join(
        Invoice, Invoice.id == MailOutbox.invoice_id).join(Budget).filter(
        invoice_scope(db.query(Budget.id).filter(Budget.org_unit_id.in_(finance_ids)).statement),
        MailOutbox.state.notin_(['sent', 'cancelled'])).statement))
    role_ids = {r.id for r in db.query(AppRole).filter(AppRole.code.in_(roles))}
    verified = {}
    tasks, information, portfolio, direct_debits = [], [], [], []
    for invoice, payment_time in invoices:
        if invoice.id in candidates:
            scope = {a.budget.org_unit_id for a in invoice.budget_allocations} or {invoice.budget.org_unit_id}
            if not scope.intersection(finance_ids) and not review_access(db, invoice, user_id):
                continue
        steps = sorted(invoice.workflows, key=lambda s: s.step_position)
        from processes.rules import current as current_review_step
        step = current_review_step(steps)
        issue = failed_delivery.pending(invoice)
        if issue:
            step = next((s for s in steps if s.step_id == 'SENT2CUSTOMER' and s.completed), None)
            category, next_action, button = 'send', failed_delivery.LABEL, 'Versand prüfen'
        else:
            category, next_action, button = step_display(step, invoice.is_outgoing)
        sending_refund = delivery_action(invoice, step)
        if sending_refund:
            category, next_action, button = 'send', sending_refund, 'Versand prüfen'
        paid = invoice.status in PAID and payment_time is not None
        waiting = invoice.is_outgoing and not issue and not invoice.is_archived and invoice.status not in CLOSED and (
            invoice.status in WAITING or (invoice.id not in pending_mail and any(
                s.step_id == 'SENT2CUSTOMER' and s.completed and s.completed_by is not None and s.completed_at
                for s in steps)))
        overdue = bool(not paid and (not invoice.is_outgoing or waiting) and invoice.due_date and utc(invoice.due_date).date() < today)
        if invoice.is_supplier_credit and category == 'payment':
            next_action, button = 'Gutschrift ausgleichen', 'Eingang bestätigen'
        amount = invoice.amount
        if not tasks_only and category == 'payment' and not paid and invoice.cash_paid_amount is not None:
            amount = balance(db, invoice).outstanding
        row = {'id': invoice.id, 'invoice_number': invoice.invoice_number,
               'is_supplier_credit': invoice.is_supplier_credit, 'expense_reduction': invoice.expense_reduction,
               'payment_method': invoice.payment_method,
               'description': invoice.description,
               'counterparty': invoice.customer_name if invoice.is_outgoing else invoice.supplier_name,
               'is_outgoing': invoice.is_outgoing, 'amount': str(amount),
               'currency': invoice.currency or 'EUR', 'budget_id': invoice.budget_id,
               'budget_name': invoice.budget.name, 'unit_id': invoice.budget.org_unit_id,
               'unit_name': invoice.budget.org_unit.name, 'due_date': invoice.due_date,
               'status': invoice.status.value, 'overdue': overdue, 'category': category,
               'next_action': next_action, 'action_label': button}
        related_units = {a.budget.org_unit_id for a in invoice.budget_allocations} or {invoice.budget.org_unit_id}
        personally_related = invoice.creator_id == user_id or bool(related_units & member_units)
        row['scope_units'] = [{'id': id, 'name': units[id].name} for id in sorted(related_units & leadership_ids)]
        if len(invoice.budget_allocations) > 1:
            row['budget_name'] = f'Mehrere Budgets ({len(invoice.budget_allocations)})'
        follow_ups = permitted_tasks(invoice, user_id, 'treasurer' in roles, direct, db=db, staffed=staffed)
        if follow_ups:
            tasks.append({**row, 'category':'payment', 'next_action':RETURN_TASKS['clarify'] if invoice.is_outgoing else ' · '.join(RETURN_TASKS[k] for k in follow_ups),
                          'action_label':'Rückgabe prüfen', 'overdue':False})
        from core import receipt_waiver
        if request := receipt_waiver.pending(invoice):
            row.update(category='approval', next_action='Verzicht auf Restbetrag prüfen',
                       action_label='Verzicht prüfen', amount=request['amount'], overdue=False)
            if user_id in receipt_waiver.reviewers(db, invoice):
                tasks.append(row)
            if related_units & leadership_ids:
                portfolio.append(row)
            continue
        if block_pending(invoice):
            row.update(category='payment', next_action='Lastschrift blockieren', action_label='Lastschrift blockieren', overdue=False)
            if 'treasurer' in roles:
                tasks.append(row)
            if related_units & leadership_ids:
                portfolio.append(row)
            continue
        if not tasks_only and invoice.is_outgoing and ('treasurer' in roles or personally_related) and (waiting or paid):
            information.append({**row, 'info_status': 'paid' if paid else 'waiting',
                                'paid_at': payment_time if paid else None})
        if invoice.is_archived or invoice.status in CLOSED:
            continue
        from core.budget_monitoring import board_task
        needs_board = board_task(db, invoice, step)
        if needs_board:
            next_action = f'Budget gesperrt · Freigabe durch {board_name(db, invoice.budget)} erforderlich'
            category = 'approval'
            row.update(category=category, next_action=next_action, action_label='Ausgabe prüfen')
        if invoice.bank_review and not needs_board:
            if category == 'payment':
                from workflows.approval_policy import statement_conflict
                from core.bank_review import admission
                if 'treasurer' in roles and not statement_conflict(invoice, steps, user_id) and admission(db, invoice, user_id) == (True, '', False):
                    tasks.append({**row, 'next_action':'Kontoauszug bestätigen · bereits bezahlt',
                                  'action_label':'Nachweis prüfen', 'overdue':False})
                continue
            next_action = 'Nachprüfung · Zahlung bereits erfasst · ' + next_action
            row.update(next_action=next_action, overdue=False)
        collecting = collection_step(invoice, step) and not needs_board
        if collecting:
            next_action = 'Automatischer Einzug – keine Überweisung tätigen'
            row.update(next_action=next_action, action_label='Ansehen', overdue=False)
        if related_units & leadership_ids:
            portfolio.append({**row, 'next_action': 'Versand ausstehend' if invoice.id in pending_mail else
                              'Zahlungseingang offen' if waiting else next_action,
                              'category': 'send' if invoice.id in pending_mail else 'payment' if waiting else category})
        if (not step or invoice.id in pending_mail or follow_ups or
                (waiting and (invoice.return_review or {}).get('pause_until', '') > today.isoformat())):
            continue
        if collecting:
            if 'treasurer' in roles:
                direct_debits.append(row)
            # Treasury can document the actual collection in the detail view;
            # an announced debit is not a payment task or evidence of payment.
            continue
        # Waiting for the customer is informational until the payment term has
        # elapsed, even for the treasurer. Never infer a deadline when absent.
        if invoice.is_outgoing and step.step_id in FOLLOWUP and not overdue:
            continue
        validator = ActionValidationUtils(db, user_id, invoice, step, 'treasurer' in roles, roles=roles)
        if needs_board:
            if board_task(db, invoice, step, user_id):
                tasks.append({**row, 'category':'approval', 'next_action':f'Budget gesperrt · Freigabe durch {board_name(db, invoice.budget)} erforderlich',
                              'action_label':'Ausgabe prüfen'})
            continue
        from processes.rules import question
        if question(step):
            if user_id == invoice.creator_id:
                tasks.append({**row, 'next_action': 'Rückfrage beantworten', 'action_label': 'Antworten'})
            continue
        if sending_refund:
            if delivery(invoice) or not delivery_role(db, invoice, user_id, roles, direct_only=True):
                continue
        elif not validator.assignment_permission(direct_responsibility=True, role_ids=role_ids,
                                                 direct_org_ids=direct, staffed=staffed)[0]:
            continue
        version_id = invoice.process_version_id
        if version_id not in verified:
            try:
                verified[version_id] = require_verified(db, invoice.process_version)
            except HTTPException:
                verified[version_id] = None
        try:
            validate_invoice_flow(invoice, verified[version_id], steps)
        except HTTPException:
            continue
        if not sending_refund and not independent_review_permission(db, invoice, step, user_id, steps=steps)[0]:
            continue
        if step.step_id in {'MARK_AS_PAID', 'PROCESS_CLOSED'}:
            if any(not s.completed for s in steps if s.step_position < step.step_position):
                continue
            if not modern(db, invoice) and not approval_evidence(db, invoice, steps=steps)[0]:
                continue
        tasks.append(row)

    from models.incoming_cancellation import IncomingCancellation
    refunds = db.query(IncomingCancellation.id.label('case_id'),IncomingCancellation.invoice_number.label('storno_number'),
        IncomingCancellation.amount,IncomingCancellation.currency,Invoice.id,Invoice.invoice_number,Invoice.description,
        Invoice.supplier_name,Invoice.status,Invoice.budget_id,Budget.name.label('budget_name'),
        Budget.org_unit_id,OrganizationalUnit.name.label('unit_name')).join(
            Invoice,Invoice.id == IncomingCancellation.original_invoice_id).join(Budget,Budget.id == IncomingCancellation.budget_id).join(
            OrganizationalUnit,OrganizationalUnit.id == Budget.org_unit_id).filter(
            IncomingCancellation.state == 'refund_pending',Budget.org_unit_id.in_(finance_ids))
    for refund in refunds:
        row = dict(id=refund.id,incoming_cancellation_id=refund.case_id,invoice_number=refund.invoice_number,
            description=f'Rückzahlung aus Stornobeleg {refund.storno_number or refund.case_id}',counterparty=refund.supplier_name,
            is_outgoing=False,amount=str(refund.amount),currency=refund.currency,budget_id=refund.budget_id,
            budget_name=refund.budget_name,unit_id=refund.org_unit_id,unit_name=refund.unit_name,due_date=None,
            status=refund.status.value,overdue=False,category='payment',next_action='Rückzahlung aus Lieferantenstorno prüfen',
            action_label='Rückzahlung prüfen')
        if 'treasurer' in roles:
            tasks.append(row)
        if refund.org_unit_id in leadership_ids:
            portfolio.append(row)

    if tasks_only:
        return {'tasks': {'counts': {'all': len(tasks)}}}

    def due_order(row):
        return (utc(row['due_date']) or datetime.max.replace(tzinfo=timezone.utc), row['id'])

    tasks.sort(key=due_order)
    information.sort(key=lambda row: (row['info_status'] == 'paid',
        -utc(row['paid_at']).timestamp() if row['paid_at'] else 0, due_order(row)))
    counts = dict(Counter(t['category'] for t in tasks))
    counts['all'] = len(tasks)
    info_counts = dict(Counter(t['info_status'] for t in information))
    info_counts['all'] = len(information)
    result = {'tasks': {**page([t for t in tasks if task_filter == 'all' or t['category'] == task_filter], task_page,
                              size=PERSONAL_PAGE_SIZE), 'counts': counts,
                        'direction_counts': {'incoming': sum(not t['is_outgoing'] for t in tasks),
                                             'outgoing': sum(bool(t['is_outgoing']) for t in tasks)}},
              'outgoing_info': {**page([t for t in information if info_filter == 'all' or t['info_status'] == info_filter], info_page,
                                      size=PERSONAL_PAGE_SIZE), 'counts': info_counts}}
    direct_debits.sort(key=due_order)
    if 'treasurer' in roles:
        result['direct_debit_info'] = page(direct_debits, debit_page, size=PERSONAL_PAGE_SIZE)
    if leadership_ids:
        grouped = {}
        for row in portfolio:
            for scope_unit in row.get('scope_units', [{'id': row['unit_id'], 'name': row['unit_name']}]):
                unit = grouped.setdefault(scope_unit['id'], {**scope_unit,
                    'open': 0, 'review': 0, 'approval': 0, 'send': 0, 'payment': 0, 'overdue': 0})
                unit['open'] += 1
                unit[row['category']] += 1
                unit['overdue'] += int(row['overdue'])
        portfolio.sort(key=due_order)
        result['leadership'] = {'open': len(portfolio), 'payment': sum(r['category'] == 'payment' for r in portfolio),
            'overdue': sum(r['overdue'] for r in portfolio), 'units': sorted(grouped.values(), key=lambda u: u['name'].casefold()),
            'selected_unit': unit_id,
            'invoices': page([r for r in portfolio if unit_id == 0 or unit_id in [u['id'] for u in r.get('scope_units', [{'id': r['unit_id']}])]], unit_page)}
    return result
