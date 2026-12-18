"""Race checks for the disposable database used by verify_database_integrity."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch


def verify():
    import database
    from core import budget_year
    from core.budget_journal import budget_payment_totals
    from core.invoice_balance import record_settlement
    from models.budget import Budget
    from models.invoice import Invoice, InvoiceStatus

    def seed(db, year, name):
        start, end = budget_year.period(year)
        budget = Budget(name=name, start_date=start, end_date=end, org_unit_id=1,
                        total_amount=100, remaining_amount=0, outgoing_amount=0)
        db.add(budget)
        db.flush()
        return budget.id

    # Use distinct future calendar years to avoid copying other suites' fixtures.
    with patch.object(budget_year, 'today', return_value=date(2031, 1, 1)):
        with database.SessionLocal() as db:
            source = seed(db, 2030, 'Synthetic rollover')
            policy = budget_year.year_policy(db, lock=True)
            policy.enabled, policy.last_year = True, 2030
            db.commit()
        start = Barrier(4)

        def roll(_):
            with database.SessionLocal() as db:
                start.wait(timeout=10)
                changed = budget_year.ensure_year(db)
                db.commit()
                return changed

        with ThreadPoolExecutor(4) as pool:
            assert sum(pool.map(roll, range(4))) == 1
        with database.SessionLocal() as db:
            target = db.query(Budget).filter_by(previous_budget_id=source).one()
            assert (target.remaining_amount, target.total_amount, target.plan_status) == (0, 0, 'provisional')
            budget_year.year_policy(db, lock=True).enabled = False
            db.commit()

    # Two treasurers see the same old default. Only one switch may commit.
    with patch.object(budget_year, 'today', return_value=date(2031, 1, 1)):
        from fastapi import HTTPException
        from schema.budget import BudgetUpdate
        with database.SessionLocal() as db:
            candidates = [seed(db, 2031, f'Synthetic donations {i}') for i in range(2)]
            db.commit()
        start = Barrier(2)

        def choose(key):
            with database.SessionLocal() as db:
                start.wait(timeout=10)
                policy = budget_year.year_policy(db, lock=True)
                try:
                    budget_year.update_donation_budget(db, policy, db.get(Budget,key),
                        BudgetUpdate(is_donation_default=True,expected_donation_budget_id=None), 1)
                    db.commit()
                    return key
                except HTTPException as error:
                    assert error.status_code == 409
                    return None

        with ThreadPoolExecutor(2) as pool:
            selected, = filter(None, pool.map(choose, candidates))
    with patch.object(budget_year, 'today', return_value=date(2032, 1, 1)):
        start = Barrier(4)
        with ThreadPoolExecutor(4) as pool:
            assert sum(pool.map(roll, range(4))) == 1
        with database.SessionLocal() as db:
            policy = budget_year.year_policy(db, lock=True)
            carried = db.query(Budget).filter(Budget.previous_budget_id.in_(candidates)).one()
            assert (carried.id, carried.previous_budget_id, carried.plan_status) == (policy.donation_budget_id, selected, 'provisional')
            policy.donation_budget_id = None
            db.commit()

    with patch.object(budget_year, 'today', return_value=date(2033, 1, 1)):
        with database.SessionLocal() as db:
            source = seed(db, 2032, 'Synthetic payments')
            bills = [Invoice(invoice_number=f'ROLLOVER-{i}', budget_id=source, creator_id=1, currency='EUR',
                             amount=Decimal('25.00'), cash_paid_amount=Decimal('25.00')) for i in range(4)]
            db.add_all(bills)
            db.flush()
            ids = [bill.id for bill in bills]
            record_settlement(db, bills[0], 1, 'payment', Decimal('8.17'), date(2032, 12, 30), 'Teilzahlung')
            db.commit()
        start = Barrier(4)

        def pay(key):
            with database.SessionLocal() as db:
                invoice = db.query(Invoice).filter_by(id=key).with_for_update().one()
                start.wait(timeout=10)
                budget_year.confirm_payment(db, invoice, 1, None)
                invoice.status, invoice.is_archived = InvoiceStatus.PAID, True
                db.commit()

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(pay, ids))
        with database.SessionLocal() as db:
            target = db.query(Budget).filter_by(previous_budget_id=source).one()
            assert target.plan_status == 'carried'
            assert target.remaining_amount == Decimal('-91.83')
            assert db.get(Budget, source).remaining_amount == Decimal('91.83')
            totals = budget_payment_totals(db, [source, target.id])
            assert totals[source]['paid_expense_total'] == Decimal('8.17')
            assert totals[target.id]['paid_expense_total'] == Decimal('91.83')
            assert db.query(Invoice).filter_by(budget_id=target.id).count() == 4
    print('PASS: Parallele Übernahme und vier Abschlüsse verwenden je ein Folgebudget. Teilzahlungen bleiben centgenau im Zahlungsjahr.')
