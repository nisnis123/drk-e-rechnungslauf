from datetime import date
from pydantic import BaseModel, Field, model_validator
from typing import List

class UserOrgUnitBase(BaseModel):
    """Basis-Schema für Organisationseinheiten."""
    user_id: int = Field(..., description="ID des Benutzers")
    org_unit_id: int = Field(..., description="ID der Organisationseinheit")
    responsible: bool = Field(False, description="Flag, ob der Benutzer für die Organisationseinheit verantwortlich ist")

class UserOrgUnitCreate(UserOrgUnitBase):
    """Schema für die Erstellung einer neuen Benutzer-Zuordnung."""
    pass
class UserOrgUnitDelete(BaseModel):
    """Schema für die Löschung einer Benutzer-Zuordnung."""
    user_id: int = Field(..., description="ID des Benutzers")
    org_unit_id: int = Field(..., description="ID der Organisationseinheit")


class UserOrgUnitAssignmentEntry(BaseModel):
    """Ein einzelner Benutzer-Zuordnungseintrag."""
    user_id: int = Field(..., description="ID des Benutzers")
    responsible: bool = Field(False, description="Ob der Benutzer verantwortlich ist")

    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode='after')
    def term(self):
        if self.valid_from or self.valid_until:
            if not self.responsible or not (self.valid_from and self.valid_until and self.valid_from <= self.valid_until):
                raise ValueError('Für eine Vertretung Anfang und Ende in gültiger Reihenfolge angeben.')
        return self


class UserOrgUnitAssignmentRequest(BaseModel):
    """Anfrage zur Zuordnung mehrerer Benutzer."""
    assignments: List[UserOrgUnitAssignmentEntry]
class UserOrgUnitRemoveRequest(BaseModel):
    """Anfrage für das Entfernen von Benutzern aus einer Organisationseinheit."""
    user_ids: List[int] = Field(..., description="Liste von Benutzer-IDs, die entfernt werden sollen")

class UserIdResponsible(BaseModel):
    """Darstellung einer Benutzerzuordnung zur Organisationseinheit."""
    user_id: int
    responsible: bool
    first_name: str
    last_name: str
    valid_from: date | None = None
    valid_until: date | None = None