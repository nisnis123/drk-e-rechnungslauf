"""
Budget-Modell: Definiert die Datenbankstruktur für Budgets und deren Beziehungen
"""
from sqlalchemy import Column, Integer, String, Numeric, ForeignKey, Text, Boolean, UniqueConstraint, CheckConstraint, event, false
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from core.db_types import UTCDateTime as DateTime, DocumentJSON
from database import Base

class Budget(Base):
    """
    SQLAlchemy-Modell für Budgets -> siehe Datenmodell YouTrack (erweitert)

    Attribute:
        id: Primärschlüssel für das Budget
        name: Name des Budgets
        description: Beschreibung des Budgets
        total_amount: Gesamtbetrag des Budgets
        remaining_amount: Verbleibender Betrag im Budget
        outgoing_target: Zielbetrag für ausgehende Zahlungen
        start_date: Startdatum des Budgetzeitraums
        end_date: Enddatum des Budgetzeitraums
        is_archived: Archivierungsstatus des Budgets
        created_at: Erstellungsdatum
        updated_at: Datum der letzten Aktualisierung
        owner_id: ID des Besitzers (Fremdschlüssel zu users)
        org_unit_id: ID der zugeordneten Organisationseinheit (Fremdschlüssel zu organizational_units)
    """
    __tablename__ = "budgets"

    __table_args__ = (
        UniqueConstraint('previous_budget_id', 'target_year', name='uq_budget_predecessor_year'),
        CheckConstraint("plan_status IN ('released','carried','provisional')", name='ck_budget_plan_status'),
    )
    id = Column(Integer, primary_key=True, index=True)
    previous_budget_id = Column(Integer, ForeignKey('budgets.id', ondelete='RESTRICT'))
    target_year = Column(Integer)
    plan_status = Column(String(16), nullable=False, default='released', server_default='released')
    name = Column(String(100))
    description = Column(String(500), nullable=True)
    total_amount = Column(Numeric(18, 2))  # Präzision für Geldbeträge
    remaining_amount = Column(Numeric(18, 2))  # Präzision für Geldbeträge
    outgoing_amount = Column(Numeric(18, 2))  # Präzision für Geldbeträge
    outgoing_target = Column(Numeric(18, 2), nullable=True)  # NEU: Zielbetrag für ausgehende Zahlungen
    start_date = Column(DateTime(timezone=True))
    end_date = Column(DateTime(timezone=True))
    is_archived = Column(Boolean, default=False, nullable=False)  # NEU: Archivierungsstatus
    retention_purged_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    # Zusätzliche Informationen (Erweiterung)
    notes = Column(Text, nullable=True)
    color = Column(String(20), nullable=True)  # Farbe für Visualisierung im Dashboard
    monitoring_enabled = Column(Boolean, nullable=False, default=True, server_default='true')
    monitoring_reason = Column(Text, nullable=True)
    monitoring_reference = Column(String(250), nullable=True)
    monitoring_state = Column(String(16), nullable=True)
    monitoring_generation = Column(Integer, nullable=False, default=0, server_default='0')

    @property
    def monitoring(self):
        from core.budget_monitoring import model_status
        return model_status(self)

    # Fremdschlüssel
    org_unit_id = Column(Integer, ForeignKey("organizational_units.id", ondelete="SET NULL"), nullable=True)

    # Beziehungen
    org_unit = relationship("OrganizationalUnit", back_populates="budgets")
    invoices = relationship("Invoice", back_populates="budget")

    def __repr__(self):
        """String-Repräsentation des Budgets für Debugging."""
        return f"Budget(id={self.id}, name='{self.name}', total={self.total_amount}, remaining={self.remaining_amount}, archived={self.is_archived})"

    @property
    def usage_percentage(self):
        """Gibt den prozentualen Verbrauch des Budgets zurück."""
        if self.total_amount == 0:
            return None
        used_amount = self.total_amount - self.remaining_amount
        return (used_amount / self.total_amount) * 100

    @property
    def is_active(self):
        """Gibt zurück, ob das Budget derzeit aktiv ist (im Gültigkeitszeitraum und nicht archiviert)."""
        from core.budget_year import bookable
        return bookable(self)


class BudgetYearPolicy(Base):
    __tablename__ = 'budget_year_policy'
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=1, server_default='1')
    enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    last_year = Column(Integer)
    donation_budget_id = Column(Integer, ForeignKey('budgets.id', name='fk_year_donation_budget', ondelete='RESTRICT'))


@event.listens_for(BudgetYearPolicy.__table__, 'after_create')
def seed_year_policy(target, connection, **kw):
    connection.execute(target.insert(), {'id': 1})


class BudgetPlan(Base):
    __tablename__ = 'budget_plans'
    year = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False, default=0)
    draft = Column(DocumentJSON)
    updated_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    updated_at = Column(DateTime)
