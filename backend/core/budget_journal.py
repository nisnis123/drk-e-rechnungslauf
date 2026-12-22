"""Read-only journal of manual payments and invoices; no duplicate ledger writes."""
from sqlalchemy import Date, Integer, case, func, literal, or_, select, union_all
from sqlalchemy.orm import load_only, selectinload

from core.budget_income import budget_income_totals, corrected_income_shares, invoice_paid_condition, outgoing_sent_condition
from core.customer_refunds import is_linked_refund
from core.invoice_balance import has_balance_changes
from models.budget_booking import BudgetBooking
from models.audit import BudgetEntry
from core.payment_discount import REASON as DISCOUNT_REASON
from models.invoice import Invoice, InvoiceStatus, InvoiceYearShare
from models.incoming_cancellation import IncomingCancellation
from models.user import User
from schema.budget_booking import BudgetJournalItem


def journal_queries(budget_id, search='', kind=None):
    from core.budget_distribution import accounting_rows
    rows = accounting_rows()
    prior = InvoiceYearShare
    retained = select(prior.invoice_id, prior.target_id, func.sum(prior.amount).label('amount')).group_by(
        prior.invoice_id, prior.target_id).subquery()
    discount = select(func.sum(BudgetEntry.incoming_delta)).where(
        BudgetEntry.invoice_id == rows.c.invoice_id, BudgetEntry.budget_id == rows.c.budget_id,
        BudgetEntry.reason == DISCOUNT_REASON).correlate(rows).scalar_subquery()
    ordinary = union_all(
        select(rows.c.invoice_id, rows.c.budget_id, (rows.c.amount - func.coalesce(retained.c.amount, 0)
               + func.coalesce(discount, 0)).label('amount'),
               literal(None, type_=Date).label('paid_on')).outerjoin(retained,
            (retained.c.invoice_id == rows.c.invoice_id) & (retained.c.target_id == rows.c.budget_id)),
        select(prior.invoice_id, prior.budget_id, prior.amount, prior.booking_date)).subquery()
    budget_ids = [budget_id] if isinstance(budget_id, int) else budget_id
    from core.supplier_credit import projection
    credits = projection(budget_ids)
    # Paid reductions are negative expenses. Never release an unconfirmed remainder.
    allocations = union_all(
        select(ordinary).join(Invoice, Invoice.id == ordinary.c.invoice_id).where(~Invoice.is_supplier_credit),
        select(credits.c.invoice_id, credits.c.budget_id,
               case((Invoice.expense_reduction, -credits.c.paid), else_=credits.c.paid + credits.c.outstanding),
               credits.c.paid_on).join(Invoice, Invoice.id == credits.c.invoice_id)).subquery()
    income = Invoice.is_outgoing.is_(True) | (Invoice.is_supplier_credit & ~Invoice.expense_reduction)
    paid = invoice_paid_condition()
    invoice_state = case(
        (Invoice.status == InvoiceStatus.REJECTED, 'rejected'),
        (paid | (Invoice.expense_reduction & (allocations.c.amount < 0)), 'paid'),
        (Invoice.status == InvoiceStatus.ARCHIVED, 'unknown'),
        (or_(Invoice.is_outgoing == False, outgoing_sent_condition()), 'open'),
        else_='draft',
    )
    manual = select(
        literal('manual').label('source'), BudgetBooking.id.label('booking_id'),
        literal(None, type_=Invoice.id.type).label('record_id'),
        BudgetBooking.kind, literal('EUR').label('currency'),
        case((BudgetBooking.reversal_of_id.is_not(None), -BudgetBooking.amount), else_=BudgetBooking.amount).label('amount'),
        case((BudgetBooking.reversal_of_id.is_not(None), 'reversal'), else_='paid').label('payment_state'),
        BudgetBooking.booking_date.label('sort_date'), BudgetBooking.created_at, BudgetBooking.budget_id,
    ).where(BudgetBooking.budget_id.in_(budget_ids))
    invoices = select(
        literal('invoice').label('source'), literal(None, type_=Integer), Invoice.id,
        case((income, 'income'), else_='expense').label('kind'),
        func.coalesce(func.nullif(Invoice.currency, ''), 'EUR').label('currency'),
        allocations.c.amount, invoice_state.label('payment_state'),
        func.coalesce(allocations.c.paid_on, Invoice.payment_date, func.date(func.coalesce(Invoice.invoice_date, Invoice.created_at))).label('sort_date'), Invoice.created_at, allocations.c.budget_id,
    ).select_from(Invoice).join(allocations, allocations.c.invoice_id == Invoice.id).where(
        allocations.c.budget_id.in_(budget_ids), ~is_linked_refund())
    refunds = select(literal('refund').label('source'), literal(None, type_=Integer), IncomingCancellation.id,literal('expense').label('kind'),
        IncomingCancellation.currency,(-allocations.c.amount).label('amount'),literal('reversal').label('payment_state'),
        IncomingCancellation.booking_date.label('sort_date'),IncomingCancellation.confirmed_at.label('created_at'),
        allocations.c.budget_id).select_from(IncomingCancellation).join(allocations, allocations.c.invoice_id == IncomingCancellation.original_invoice_id).where(allocations.c.budget_id.in_(budget_ids),IncomingCancellation.state == 'refunded')
    all_entries = union_all(manual, invoices, refunds).subquery()
    if search.strip():
        term = '%' + search.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        manual = manual.where(or_(*(column.ilike(term, escape='\\') for column in [
            BudgetBooking.description, BudgetBooking.counterparty, BudgetBooking.reference,
            BudgetBooking.authorization_reference, BudgetBooking.reversal_reason,
        ])))
        invoices = invoices.where(or_(*(column.ilike(term, escape='\\') for column in [
            Invoice.description, Invoice.invoice_number, Invoice.customer_name, Invoice.supplier_name,
        ])))
        refunds = refunds.join(Invoice,Invoice.id == IncomingCancellation.original_invoice_id).where(or_(
            IncomingCancellation.invoice_number.ilike(term,escape='\\'),Invoice.invoice_number.ilike(term,escape='\\'),
            Invoice.supplier_name.ilike(term,escape='\\')))
    if kind:
        manual = manual.where(BudgetBooking.kind == kind)
        invoices = invoices.where(income if kind == 'income' else ~income)
        if kind == 'income':
            refunds = refunds.where(literal(False))
    return all_entries, union_all(manual, invoices, refunds).subquery()


def expense_total_columns(c):
    """Income uses the shared balance projection, including partial payments."""
    euro = c.currency == 'EUR'
    paid = c.payment_state.in_(['paid', 'reversal'])
    return [
        func.coalesce(func.sum(case((euro & paid & (c.kind == 'expense'), c.amount), else_=0)), 0).label('paid_expense_total'),
        func.coalesce(func.sum(case((euro & (c.payment_state == 'open') & (c.kind == 'expense'), c.amount), else_=0)), 0).label('open_expense_total'),
        func.coalesce(func.sum(case((c.source.in_(['invoice','refund']) & ~euro, 1), else_=0)), 0).label('unconverted_invoice_count'),
    ]


def budget_payment_totals(db, budget_ids, *, income=None):
    """Aggregate authorized budgets without loading invoice files."""
    if not budget_ids:
        return {}
    entries, _ = journal_queries(budget_ids)
    rows = db.execute(select(entries.c.budget_id, *expense_total_columns(entries.c)).group_by(entries.c.budget_id)).mappings()
    totals = {row['budget_id']: dict(row) for row in rows}
    if income is None:
        income = budget_income_totals(db, budget_ids)
    for key, value in income.items():
        totals.setdefault(key, {}).update(paid_income_total=value.paid, open_income_total=value.outstanding)
    return totals


def read_budget_journal(db, budget_id, *, page, page_size, search='', kind=None, source=None):
    all_entries, filtered = journal_queries(budget_id, search, kind)
    query = select(filtered)
    if source:
        query = query.where(filtered.c.source == source)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    # Paginate the combined result, never each source independently. IDs can overlap.
    keys = db.execute(query.order_by(
        filtered.c.sort_date.desc(), filtered.c.created_at.desc(),
        filtered.c.source, filtered.c.booking_id.desc(), filtered.c.record_id.desc(),
    ).offset((page - 1) * page_size).limit(page_size)).mappings().all()
    manual_ids = [row['booking_id'] for row in keys if row['source'] == 'manual']
    invoice_ids = [row['record_id'] for row in keys if row['source'] == 'invoice']
    refund_ids = [row['record_id'] for row in keys if row['source'] == 'refund']
    items = {}
    if manual_ids:
        rows = db.query(BudgetBooking).filter(BudgetBooking.budget_id == budget_id, BudgetBooking.id.in_(manual_ids)).all()
        reversals = dict(db.query(BudgetBooking.reversal_of_id, BudgetBooking.id).filter(
            BudgetBooking.budget_id == budget_id, BudgetBooking.reversal_of_id.in_(manual_ids)).all())
        for row in rows:
            items[('manual', row.id)] = BudgetJournalItem(
                id=row.id, source='manual', kind=row.kind, amount=row.amount, currency='EUR',
                booking_date=row.booking_date, created_at=row.created_at, description=row.description,
                counterparty=row.counterparty, reference=row.reference, actor_name=row.actor_name,
                payment_state='reversal' if row.reversal_of_id else 'paid', payment_method=row.payment_method,
                authorization_reference=row.authorization_reference, reversal_of_id=row.reversal_of_id,
                reversed_by_id=reversals.get(row.id), reversal_reason=row.reversal_reason,
            )
    if invoice_ids:
        # Do not retrieve PDF/XML blobs or document payloads for journal rows.
        rows = db.query(Invoice, Invoice.is_outgoing.is_(True) & has_balance_changes()).options(load_only(
            Invoice.id, Invoice.is_outgoing, Invoice.is_supplier_credit, Invoice.expense_reduction, Invoice.amount, Invoice.currency, Invoice.invoice_date, Invoice.payment_date,
            Invoice.created_at, Invoice.description, Invoice.customer_name, Invoice.supplier_name,
            Invoice.invoice_number, Invoice.creator_id, Invoice.status, Invoice.is_archived, Invoice.due_date,
            Invoice.budget_id, Invoice.payment_amount, Invoice.cash_paid_amount,
        ), selectinload(Invoice.owner).load_only(User.first_name, User.last_name, User.username),
            selectinload(Invoice.budget_allocations)).filter(
            Invoice.id.in_(invoice_ids)).all()
        dates = {row['record_id']: row['sort_date'] for row in keys if row['source'] == 'invoice'}
        states = {row['record_id']: row['payment_state'] for row in keys if row['source'] == 'invoice'}
        allocated_amounts = {row['record_id']: row['amount'] for row in keys if row['source'] == 'invoice'}
        supplier_shares = {}
        if any(row.is_supplier_credit for row, _ in rows):
            from core.supplier_credit import projection
            supplier_shares = {c.invoice_id: c for c in db.execute(select(projection([budget_id]))).all()}
        for row, adjusted in rows:
            actor = row.owner
            actor_name = (' '.join(part for part in [actor.first_name, actor.last_name] if part) or actor.username) if actor else 'Nicht hinterlegt'
            original_amount = allocated_amounts[row.id]
            share = corrected_income_shares(db, row, open_invoice=states[row.id] == 'open').get(budget_id) if adjusted else None
            supplier = supplier_shares.get(row.id)
            if supplier and not row.expense_reduction:
                from core.budget_income import IncomeShare
                share = IncomeShare(original_amount, supplier.paid, supplier.outstanding, 0)
            invoice_date = row.invoice_date.date() if row.invoice_date else None
            items[('invoice', row.id)] = BudgetJournalItem(
                id=row.id, source='invoice', is_supplier_credit=row.is_supplier_credit,
                kind='income' if row.is_outgoing or (row.is_supplier_credit and not row.expense_reduction) else 'expense',
                amount=share.gross if share else original_amount, currency=row.currency or 'EUR',
                income_reduction=original_amount - share.gross if share else None,
                income_refunded=share.refunded if share else None,
                income_received=share.paid if share else None,
                income_outstanding=share.outstanding if share else None,
                invoice_date=invoice_date,
                booking_date=dates[row.id] if row.payment_date or (supplier and supplier.paid_on) else invoice_date,
                created_at=row.created_at, description=row.description or '',
                counterparty=(row.customer_name if row.is_outgoing else row.supplier_name) or 'Nicht hinterlegt',
                reference=row.invoice_number or '', actor_name=actor_name, payment_state=states[row.id],
                invoice_status=row.status.value if row.status else None, is_archived=bool(row.is_archived),
                due_date=row.due_date.date() if row.due_date else None,
            )

    if refund_ids:
        rows = db.query(IncomingCancellation,Invoice.invoice_number,Invoice.supplier_name,User.first_name,User.last_name,User.username).join(
            Invoice,Invoice.id == IncomingCancellation.original_invoice_id).join(User,User.id == IncomingCancellation.confirmed_by).options(
            load_only(IncomingCancellation.id,IncomingCancellation.amount,IncomingCancellation.currency,IncomingCancellation.booking_date,
                IncomingCancellation.confirmed_at,IncomingCancellation.invoice_number,IncomingCancellation.reason,IncomingCancellation.original_invoice_id)).filter(
            IncomingCancellation.id.in_(refund_ids)).all()
        refund_amounts = {row['record_id']: row['amount'] for row in keys if row['source'] == 'refund'}
        for row,number,supplier,first,last,username in rows:
            items[('refund',row.id)] = BudgetJournalItem(id=row.id,source='refund',kind='expense',amount=refund_amounts[row.id],currency=row.currency,
                booking_date=row.booking_date,created_at=row.confirmed_at,description='Bestätigte Rückzahlung aus Lieferantenstorno',
                counterparty=supplier or 'Nicht hinterlegt',reference=f'{row.invoice_number or "Storno"} zu {number}',
                actor_name=' '.join(filter(None,[first,last])) or username,payment_state='reversal',
                reversal_reason=row.reason,invoice_id=row.original_invoice_id)

    # Summaries describe the complete budget regardless of search, source or page.
    totals = db.execute(select(*expense_total_columns(all_entries.c))).mappings().one()
    income = budget_income_totals(db, [budget_id])[budget_id]
    return dict(items=[items[(row['source'], row['booking_id'] if row['source'] == 'manual' else row['record_id'])] for row in keys], total=total,
                page=page, page_size=page_size, paid_income_total=income.paid, open_income_total=income.outstanding, **totals)
