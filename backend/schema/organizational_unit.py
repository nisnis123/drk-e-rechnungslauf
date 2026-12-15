"""
Pydantic-Schemas für Organisationseinheiten im Rechnungsverwaltungssystem.
Definieren die Validierung und Serialisierung von Organisationseinheits-Daten für die API.
"""
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, validator

# Basisschema für Organisationseinheiten mit gemeinsamen Attributen
class OrgUnitBase(BaseModel):
    """Gemeinsame Attribute für alle Organisationseinheits-Schemas."""
    name: str = Field(..., description="Name der Organisationseinheit")
    description: Optional[str] = Field(None, description="Beschreibung der Organisationseinheit")
    voted: Optional[bool] = Field(None, description="Flag, ob die Organisationseinheit gewählt wurde")
    notes: Optional[str] = Field(None, description="Zusätzliche Notizen zur Organisationseinheit")
    parent_id: Optional[int] = Field(None, description="ID der übergeordneten Organisationseinheit")

# Schema für die Erstellung einer Organisationseinheit
class OrgUnitCreate(OrgUnitBase):
    """Schema für die Erstellung einer neuen Organisationseinheit."""
    pass

# Schema für die Aktualisierung einer Organisationseinheit
class OrgUnitUpdate(BaseModel):
    """Schema für die Aktualisierung einer Organisationseinheit."""
    name: Optional[str] = Field(None, description="Name der Organisationseinheit")
    description: Optional[str] = Field(None, description="Beschreibung der Organisationseinheit")
    voted: Optional[bool] = Field(None, description="Flag, ob die Organisationseinheit gewählt wurde")
    notes: Optional[str] = Field(None, description="Zusätzliche Notizen zur Organisationseinheit")
    parent_id: Optional[int] = Field(None, description="ID der übergeordneten Organisationseinheit")

    @validator('parent_id')
    def prevent_self_parent(cls, v, values, **kwargs):
        """Verhindert, dass eine Organisationseinheit sich selbst als Elternteil hat."""
        if 'id' in kwargs.get('field_info', {}).get('extra', {}) and v == kwargs['field_info']['extra']['id']:
            raise ValueError('Eine Organisationseinheit kann nicht sich selbst als Elternteil haben')
        return v

# Schema für die Response einer Organisationseinheit
class OrgUnit(OrgUnitBase):
    """Schema für die vollständige Organisationseinheits-Darstellung."""
    id: int
    created_at: datetime
    updated_at: datetime
    is_archived: bool = Field(default=False, description="Archivierungsstatus")
    is_active: bool
    full_path: str

    class Config:
        from_attributes = True

# Schema für verschachtelte Organisationseinheiten (Baumdarstellung)
class OrgUnitTree(BaseModel):
    """Schema für die hierarchische Darstellung von Organisationseinheiten."""
    id: int
    name: str
    description: Optional[str] = None
    voted: bool = False
    notes: Optional[str] = None
    parent_id: Optional[int] = None
    full_path: Optional[str] = None
    is_archived: bool = Field(default=False, description="Archivierungsstatus")  # NEU
    created_at: datetime
    updated_at: datetime
    children: List['OrgUnitTree'] = []
    
    class Config:
        from_attributes = True

# Forward reference für verschachtelte Struktur
OrgUnitTree.model_rebuild()

# Schema für paginierte Listen
class OrgUnitList(BaseModel):
    """Schema für eine Liste von Organisationseinheiten mit Paginierung."""
    total: int
    items: List[OrgUnit]
    page: int
    page_size: int
    pages: int

# Filter-Schema
class OrgUnitFilter(BaseModel):
    """Schema für Filterparameter bei Organisationseinheits-Abfragen."""
    parent_id: Optional[int] = Field(None, description="Filter nach übergeordneter Einheit")
    search: Optional[str] = Field(None, description="Suchbegriff (Name, Beschreibung)")
    is_archived: bool = Field(default=False, description="Archivierungsstatus")
    include_children: Optional[bool] = Field(False, description="Untergeordnete Einheiten mit einbeziehen")
    tree_view: Optional[bool] = Field(False, description="Hierarchische Baumstruktur zurückgeben")
