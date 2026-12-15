"""Concurrent manual bookings and immutable journal on real PostgreSQL, disposable DB only."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import datetime, timezone
from uuid import uuid4
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def verify():
    import database
    from app.app import app
    from core.browser_sessions import create_session, new_identity
    from core.config import settings
    from models.identity import AppConfiguration
    from models.user import User
    from models.budget import Budget
    from models.budget_booking import BudgetBooking
    from models.audit import BudgetEntry
    with database.SessionLocal() as db:
        config = db.get(AppConfiguration, 1)
        identity = new_identity(db, config.active_provider, str(uuid4()), db.get(User, 1), roles=['treasurer'])
        response = Response()
        create_session(db, identity, config.active_provider, {'roles': []}, {'refresh_token': 'test-only', 'expires_in': 300}, response)
        db.commit()
        cookie = response.headers['set-cookie'].split(';')[0]
        budget = Budget(name='Synthetic manual booking race', org_unit_id=1, total_amount=1000,
                        remaining_amount=1000, outgoing_amount=0, start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31))
        db.add(budget)
        db.commit()
        budget_id = budget.id
    with TestClient(app, base_url=settings.APP_PUBLIC_URL, headers={'Origin': settings.APP_PUBLIC_URL, 'Cookie': cookie}) as client:
        root = f'/api/v1/budgets/{budget_id}/bookings'
        value = dict(request_id=str(uuid4()), kind='expense', amount='10.01', booking_date='2026-01-15',
                     payment_method='direct_debit', description='Synthetic test', counterparty='Test',
                     reference='Test statement', authorization_reference='Test approval', confirmed=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: client.post(root, json=value), range(4)))
        assert all(r.status_code == 201 for r in results), [(r.status_code, r.text) for r in results]
        assert len({r.json()['id'] for r in results}) == 1
        original_id = results[0].json()['id']
        # Independent requests, same budget: no lost balance updates.
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: client.post(root, json=value | {'request_id': str(uuid4())}), range(4)))
        assert all(r.status_code == 201 for r in results), [(r.status_code, r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(Budget, budget_id).remaining_amount == Decimal('949.95')
            assert db.query(BudgetBooking).filter_by(budget_id=budget_id).count() == 5
            assert db.query(BudgetEntry).filter_by(budget_id=budget_id).count() == 5
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: client.post(root + f'/{original_id}/reverse', json={
                'request_id': str(uuid4()), 'reason': 'Synthetic correction'}), range(4)))
        assert sorted(r.status_code for r in results) == [201, 409, 409, 409], [(r.status_code, r.text) for r in results]
        with database.SessionLocal() as db:
            assert db.get(Budget, budget_id).remaining_amount == Decimal('959.96')
            assert db.query(BudgetBooking).filter_by(budget_id=budget_id).count() == 6
            for sql in ['UPDATE budget_bookings SET amount=0 WHERE id=:id', 'DELETE FROM budget_bookings WHERE id=:id']:
                try:
                    db.execute(text(sql), {'id': original_id})
                    db.commit()
                except DBAPIError:
                    db.rollback()
                else:
                    raise AssertionError('Immutable journal was changed through SQL')
        print('PASS: Parallel retry booked once; independent bookings retained all balances; one reversal; SQL updates/deletes rejected.')
