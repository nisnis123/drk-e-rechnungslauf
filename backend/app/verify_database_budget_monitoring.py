"""Real PostgreSQL row-lock and outbox tests in an allocated drk_test database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
import os
import re
import database
from models.budget import Budget
from models.user_org_unit import UserOrgUnit
from models.notifications import NotificationEvent
from api.invoices import update_budget_remaining_amount
from core.budget_monitoring import reconcile, schedule


def verify():
    if not re.fullmatch(r'drk_test_[a-f0-9]{16}', os.environ.get('INTEGRITY_TEST_DB', '')):
        raise RuntimeError('Nur ausdrücklich zugewiesene Testdatenbanken erlaubt.')
    with database.SessionLocal() as db:
        if not db.query(UserOrgUnit).filter_by(user_id=1,org_unit_id=1).first():
            db.add(UserOrgUnit(user_id=1,org_unit_id=1,responsible=True))
        budget=Budget(name='Synthetic concurrent budget monitor',org_unit_id=1,total_amount=100,
            remaining_amount=-9,outgoing_amount=0,start_date=datetime(2026,1,1),end_date=datetime(2026,12,31))
        db.add(budget);db.flush()
        budget_id=budget.id
        reconcile(db,[budget_id],actor_id=1)
        db.commit()

    def reserve(_):
        with database.SessionLocal() as db:
            update_budget_remaining_amount(db,budget_id,Decimal('1.00'))
            schedule(db,budget_id,actor_id=1)
            db.commit()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(reserve,range(2)))
    with database.SessionLocal() as db:
        budget=db.get(Budget,budget_id)
        assert budget.remaining_amount == Decimal('-11.00')
        assert budget.monitoring_state == 'red' and budget.monitoring_generation == 1
        count=db.query(NotificationEvent).filter_by(kind='budget_locked',budget_id=budget_id).count()
        assert count == 1, count
        update_budget_remaining_amount(db,budget_id,50)
        db.rollback()
    with database.SessionLocal() as db:
        assert db.get(Budget,budget_id).remaining_amount == Decimal('-11.00')
        assert db.query(NotificationEvent).filter_by(kind='budget_locked',budget_id=budget_id).count() == 1
    print('PASS: Gleichzeitige Grenzüberschreitungen sperren das Budget einmal, erhalten beide Beträge und erzeugen genau eine Sperrmail. Rollback erzeugt keine Meldung.')
