"""
Organisationseinheiten-Modell für das Rechnungsverwaltungssystem.
Definiert die Datenbankstruktur für Organisationseinheiten und deren hierarchische Beziehungen.
"""
from sqlalchemy import Column, Integer, String, ForeignKey, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.sql.sqltypes import Boolean

from core.db_types import UTCDateTime as DateTime
from database import Base

class OrganizationalUnit(Base):
    """
    SQLAlchemy-Modell für Organisationseinheiten.
    Unterstützt hierarchische Strukturen durch Self-Referenzierung.
    """
    __tablename__ = "organizational_units"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    voted = Column(Boolean, default=False)
    notes = Column(Text, nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)

    # Hierarchie
    parent_id = Column(Integer, ForeignKey("organizational_units.id", ondelete="SET NULL"), nullable=True)
    parent = relationship("OrganizationalUnit", remote_side=[id], backref="children")

    # Beziehungen zu anderen Entitäten
    budgets = relationship("Budget", back_populates="org_unit")

    # Benutzerzuordnungen (via Mapping-Tabelle)
    user_org_units = relationship("UserOrgUnit", back_populates="org_unit")

    def __repr__(self):
        return f"OrganizationalUnit(id={self.id}, name='{self.name}', parent_id={self.parent_id})"

    @property
    def full_path(self):
        names, visited, current = [], set(), self
        while current and current.id not in visited:
            visited.add(current.id)
            names.append(current.name)
            current = current.parent
        return " > ".join(reversed(names))
    @property
    def is_active(self):
        """Gibt zurück, ob die Organisationseinheit aktiv ist (nicht archiviert)."""
        return not self.is_archived