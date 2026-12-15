"""
Pydantic-Schemas für Benutzer im Rechnungsverwaltungssystem definieren die Validierung und Serialisierung von Benutzerdaten für die API
"""
from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import datetime

# Basisschema für Benutzer mit gemeinsamen Attributen
class UserBase(BaseModel):
    """Gemeinsame Attribute für alle Benutzer-Schemas."""
    username: str = Field(..., description="Eindeutiger Benutzername")
    email: Optional[EmailStr] = Field(None, description="E-Mail-Adresse des Benutzers")
    first_name: Optional[str] = Field(None, max_length=100, description="Vorname des Benutzers")
    last_name: Optional[str] = Field(None, max_length=100, description="Nachname des Benutzers")

# Schema für Benutzer-Erstellung
class UserCreate(UserBase):
    """Schema für die Erstellung eines neuen Benutzers."""
    password: Optional[str] = Field(None, description="Passwort (optional, wenn Keycloak Einladung sendet)")

# Schema für Benutzer-Aktualisierung
class UserUpdate(BaseModel):
    """Schema für die Aktualisierung von Benutzerinformationen."""
    first_name: Optional[str] = Field(None, max_length=100, description="Vorname des Benutzers")
    last_name: Optional[str] = Field(None, max_length=100, description="Nachname des Benutzers")
    email: Optional[EmailStr] = Field(None, description="E-Mail-Adresse des Benutzers")
    is_active: Optional[bool] = Field(None, description="Benutzer aktiv/inaktiv")

# Schema für Passwort-Änderung
class PasswordChange(BaseModel):
    """Schema für Passwortänderung."""
    current_password: str = Field(..., description="Aktuelles Passwort")
    new_password: str = Field(..., description="Neues Passwort")

# Schema für Passwort-Reset
class PasswordReset(BaseModel):
    """Schema für Passwortreset über E-Mail."""
    email: EmailStr = Field(..., description="E-Mail-Adresse für den Reset")

# Schema für vollständiges Benutzer-Modell (Antwort)
class User(UserBase):
    """Schema für die vollständige Benutzerdarstellung."""
    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        """Pydantic-Konfiguration für ORM-Modus."""
        from_attributes = True  # Erlaubt das Lesen von Daten aus ORM-Modellen
        
# Schema für Benutzerprofilinformationen
class UserProfile(BaseModel):
    """Schema für Profilinformationen des Benutzers."""
    id: int
    username: str
    email: EmailStr
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    full_name: str
    
    class Config:
        """Pydantic-Konfiguration für ORM-Modus."""
        from_attributes = True