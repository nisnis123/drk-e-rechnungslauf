"""Opt-in traffic-light examples, exclusively for the synthetic local installation."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
from core.config import settings
from database import SessionLocal
from models import registry  # noqa: F401
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.budget_booking import BudgetBooking
from models.organizational_unit import OrganizationalUnit
from models.user import User
from models.user_org_unit import UserOrgUnit
from models.process import ProcessHead
from schema.invoice import InvoiceCreate
from api.invoices import create_invoice_record
from core.budget_monitoring import schedule


def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local' or settings.SMTP_HOST != 'mailpit':
        raise RuntimeError('Diese Beispiele sind ausschließlich für DRK-local mit Mailpit bestimmt.')
    with SessionLocal() as db:
        owner = db.query(User).filter_by(username='member').one()
        treasury = db.query(User).filter_by(username='treasurer').one()
        board = db.query(User).filter_by(username='admin').one()
        root = db.query(OrganizationalUnit).filter_by(name='Demo Ampel · Testverein', parent_id=None).first()
        if root is None:
            root = OrganizationalUnit(name='Demo Ampel · Testverein', voted=True)
            db.add(root); db.flush()
        board_assignment = db.query(UserOrgUnit).filter_by(user_id=board.id, org_unit_id=root.id).first()
        if board_assignment is None:
            db.add(UserOrgUnit(user_id=board.id, org_unit_id=root.id, responsible=True))
        elif not board_assignment.responsible:
            board_assignment.responsible = True
        head = db.get(ProcessHead, 1)
        if not head or not head.active_id:
            raise RuntimeError('Zuerst den Rechnungsprozess im Tool authentifiziert prüfen und signieren.')
        unit = db.query(OrganizationalUnit).filter_by(name='Ampel-Testbereich').first()
        if unit is None:
            unit = OrganizationalUnit(name='Ampel-Testbereich', parent_id=root.id)
            db.add(unit); db.flush()
        elif unit.parent_id != root.id:
            # Keep the dedicated demonstration independent of older demo roles.
            unit.parent_id = root.id
        assignment = db.query(UserOrgUnit).filter_by(user_id=owner.id, org_unit_id=unit.id).first()
        if assignment is None:
            db.add(UserOrgUnit(user_id=owner.id, org_unit_id=unit.id, responsible=True))
        elif not assignment.responsible:
            assignment.responsible = True
        now = datetime.now(timezone.utc)
        cases = [
            ('Grün · Verwaltung', '1000', '400', '100', True),
            ('Gelb · Jugendarbeit', '1000', '740', '100', True),
            ('Orange · Ausbildung', '1000', '940', '100', True),
            ('Rot · Material', '1000', '1000', '155', True),
            ('Lila · Weiterberechnete Einsätze', '1000', '2750', '100', False),
            ('Nullbudget · Ungeplante Ausgaben', '0', '25', '75', True),
        ]
        for index, (label, total, paid, invoice_amount, enabled) in enumerate(cases, 1):
            name = 'Demo Ampel · ' + label
            if db.query(Budget).filter_by(name=name).first():
                continue
            budget = Budget(name=name, description='Ausschließlich synthetische Testdaten.',
                org_unit_id=unit.id, total_amount=Decimal(total), remaining_amount=Decimal(total),
                outgoing_amount=0, outgoing_target=0, start_date=datetime(now.year,1,1),
                end_date=datetime(now.year,12,31,23,59,59), monitoring_enabled=enabled,
                monitoring_reason=None if enabled else 'Durchlaufende synthetische Einsätze.',
                monitoring_reference=None if enabled else 'Synthetischer Demo-Beschluss')
            db.add(budget); db.flush()
            budget.remaining_amount -= Decimal(paid)
            entry = BudgetEntry(budget_id=budget.id, incoming_delta=Decimal(paid), outgoing_delta=0,
                                reason='manual.book')
            db.add(entry); db.flush()
            booking = BudgetBooking(budget_id=budget.id, entry_id=entry.id, actor_id=treasury.id,
                actor_name='Synthetische lokale Testbuchung', request_id=str(uuid4()), kind='expense',
                amount=Decimal(paid), booking_date=now.date(), payment_method='other',
                description='Synthetischer Ausgangsstand für die Budgetampel',
                counterparty='Demo-Beispiel', reference='DEMO-AMPEL-' + str(index),
                authorization_reference='Synthetische Demonstration, keine echte Zahlung')
            db.add(booking)
            db.add(AuditEvent(actor_id=treasury.id, entity_type='budget', entity_id=str(budget.id),
                             action='budget.demo_seeded', data={'synthetic': True}))
            create_invoice_record(db, InvoiceCreate(invoice_number='DEMO-AMPEL-' + str(index),
                description='Synthetischer Beleg zur Budgetampel – keine echte Forderung',
                amount=Decimal(invoice_amount), currency='EUR', budget_id=budget.id, is_outgoing=False,
                payment_amount=Decimal(invoice_amount), notes='Synthetische Demonstration der Budgetampel.',
                supplier_name='Demo-Lieferant', invoice_date=now, due_date=now), owner.id, True)
            schedule(db, budget.id, actor_id=owner.id)
        db.commit()
    print('Sechs synthetische Ampelbudgets sind vorbereitet. Budgetverantwortung: member; Vorstand: verantwortliche Personen der obersten Testeinheit.')


if __name__ == '__main__':
    seed()
