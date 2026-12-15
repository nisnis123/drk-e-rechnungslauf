"""Idempotent synthetic fixture for compose.local.yml; never run on a real realm."""
from datetime import datetime
from decimal import Decimal
from core.config import settings
from database import SessionLocal
from models.user import User
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.budget import Budget
from models.invoice import Invoice
from workflows.workflows import Workflow
from models.process import ProcessHead


def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Synthetic fixtures are only allowed in DRK-local.')
    with SessionLocal() as db:
        users = {}
        for i, name in enumerate(['admin', 'treasurer', 'secretary', 'member', 'outsider'], 1):
            user = db.query(User).filter_by(username=name).first()
            if user is None:
                user = User(username=name, keycloak_id=f'00000000-0000-4000-8000-{i:012d}',
                            email=f'{name}@example.org', first_name='Lokal', last_name=name.title())
                db.add(user)
                db.flush()
            users[name] = user
        orgs = []
        for name in ['Lokaler Testverein', 'Test-Bereitschaft', 'Test-Jugend']:
            org = db.query(OrganizationalUnit).filter_by(name=name).first()
            if org is None:
                # The sole treasurer needs an independent elected leadership.
                org = OrganizationalUnit(name=name, parent_id=orgs[0].id if orgs else None,
                                         voted=not orgs)
                db.add(org)
                db.flush()
            orgs.append(org)
        for name, index, responsible in [('admin', 0, True), ('treasurer', 0, True),
                                          ('secretary', 0, False), ('member', 1, False), ('outsider', 2, False)]:
            if not db.query(UserOrgUnit).filter_by(user_id=users[name].id, org_unit_id=orgs[index].id).first():
                db.add(UserOrgUnit(user_id=users[name].id, org_unit_id=orgs[index].id, responsible=responsible))
        budgets = []
        for org in orgs[1:]:
            budget = db.query(Budget).filter_by(name=f'Testbudget {org.name} 2026').first()
            if budget is None:
                budget = Budget(name=f'Testbudget {org.name} 2026', org_unit_id=org.id,
                                total_amount=10000, remaining_amount=10000, outgoing_amount=0,
                                outgoing_target=5000, start_date=datetime(2026, 1, 1), end_date=datetime(2026, 12, 31))
                db.add(budget)
                db.flush()
            budgets.append(budget)
        current = db.get(ProcessHead, 1)
        process_ready = bool(current and current.active_id)
        for number, amount, outgoing, index in [
            ('DEMO-IN-001', Decimal('119.00'), False, 0),
            ('DEMO-OUT-001', Decimal('238.00'), True, 0),
            ('DEMO-OTHER-001', Decimal('59.50'), False, 1),
        ]:
            if db.query(Invoice).filter_by(invoice_number=number).first():
                continue
            if not process_ready:
                # Even demo invoices require an administrator's actual login
                # and signature. Startup must never fabricate that evidence.
                continue
            invoice = Invoice(invoice_number=number, description='Synthetische Testrechnung – keine echte Forderung',
                              amount=amount, is_outgoing=outgoing, budget_id=budgets[index].id,
                              creator_id=users['treasurer'].id, invoice_date=datetime(2026, 10, 12),
                              due_date=datetime(2026, 11, 1), currency='EUR',
                              supplier_name='Testlieferant', customer_name='Testkunde', customer_email='customer@example.org')
            db.add(invoice)
            db.flush()
            if outgoing:
                budgets[index].outgoing_amount += amount
            else:
                budgets[index].remaining_amount -= amount
            Workflow(invoice, db).init()
        db.commit()
    from app.identity_bootstrap import initialize
    initialize()
    print('Lokale Benutzer, Organisationseinheiten und Budgets sind eingerichtet.')
    if process_ready:
        print('Die drei Demorechnungen stehen bereit.')
    else:
        print('Bitte als Admin den Standardprozess aktivieren und danach app.seed_local erneut ausführen.')


if __name__ == '__main__':
    seed()
