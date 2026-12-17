"""
Benutzermodell für das Rechnungsverwaltungssystem.
Definiert die Datenbankstruktur für Benutzer und deren Beziehungen zu anderen Entitäten.
"""
from sqlalchemy.orm import Session
from fastapi import HTTPException
from sqlalchemy import Column, String, Integer, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from core.db_types import UTCDateTime as DateTime
from database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    keycloak_id = Column(String(36), unique=True, index=True, nullable=True)
    username = Column(String(100), unique=True, index=True)
    email = Column(String(254), index=True)
    first_name = Column(String(100))
    last_name = Column(String(100))
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # --- BEZIEHUNGEN (NUR EINMAL DEFINIERT) ---
    # Die Verknüpfung zur Rechnung wird aufgehoben (owner_id wird NULL).
    invoices = relationship("Invoice", back_populates="owner")
    
    # SQLAlchemy wird angewiesen, das Löschen der Datenbank zu überlassen (via ondelete="CASCADE").
    user_org_units = relationship("UserOrgUnit", back_populates="user", passive_deletes=True)

    def __repr__(self):
        """String-Repräsentation des Benutzers für Debugging."""
        return f"User(id={self.id}, username='{self.username}', name='{self.first_name} {self.last_name}')"

    @property
    def full_name(self):
        """Gibt den vollständigen Namen des Benutzers zurück."""
        return f"{self.first_name} {self.last_name}".strip()

    @staticmethod
    def get_internal_id_by_keycloak_id(db: Session, keycloak_id: str) -> int:
        user = db.query(User).filter_by(keycloak_id=keycloak_id).first()
        if not user:
            raise HTTPException(403, "Benutzerprofil fehlt. Bitte erneut anmelden.")
        return user.id

    @staticmethod
    def get_username_by_id(db: Session, user_id: int) -> str:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise ValueError(f"Kein Benutzer mit ID {user_id} gefunden")
        return user.username

    @property
    def pretty_name(self) -> str:
        name = ' '.join(part for part in (self.first_name, self.last_name) if part)
        if name and self.username:
            return f"{name} ({self.username})"
        return name or self.username or f"Historisches Benutzerkonto #{self.id}"

    @staticmethod
    def get_user_pretty_format(db: Session, user_id: int) -> str:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise ValueError(f"Kein Benutzer mit ID {user_id} gefunden")
        return user.pretty_name

    @staticmethod
    def get_mail_by_id(db: Session, user_id: int) -> str:
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            raise ValueError(f"Kein Benutzer mit ID {user_id} gefunden")
        return user.email
