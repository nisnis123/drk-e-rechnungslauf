"""
Pydantic-Schemas für Budgets definieren die Validierung und Serialisierung von Budget-Daten für die API
"""
from datetime import datetime
from schema.money import Money, SignedMoney
from typing import Annotated, Optional, List
from pydantic import BaseModel, Field, validator, AfterValidator, StrictBool
from models.organizational_unit import OrganizationalUnit as OrgUnitModel

# A budget period denotes local calendar dates, never UTC instants.
CalendarDate = Annotated[datetime, AfterValidator(lambda value: value.replace(tzinfo=None))]

# Basisschema für Budgets mit gemeinsamen Attributen
class BudgetBase(BaseModel):
    """Gemeinsame Attribute für alle Budget-Schemas."""
    name: str = Field(..., description="Name des Budgets")
    description: Optional[str] = Field(None, description="Beschreibung des Budgets")
    total_amount: Money = Field(..., description="Gesamtbetrag des Budgets", ge=0)
    outgoing_target: Optional[Money] = Field(None, description="Zielbetrag für ausgehende Zahlungen", ge=0)  # NEU
    start_date: CalendarDate = Field(..., description="Startdatum des Budgetzeitraums")
    end_date: CalendarDate = Field(..., description="Enddatum des Budgetzeitraums")
    org_unit_id: Optional[int] = Field(None, description="ID der zugeordneten Organisationseinheit")
    notes: Optional[str] = Field(None, description="Zusätzliche Notizen zum Budget")
    color: Optional[str] = Field(None, description="Farbcode für Visualisierung")
    monitoring_enabled: bool = True
    monitoring_reason: str | None = Field(None, max_length=1000)
    monitoring_reference: str | None = Field(None, max_length=250)

    @validator('end_date')
    def end_date_must_be_after_start_date(cls, v, values):
        """Validiert, dass das Enddatum nach dem Startdatum liegt."""
        if 'start_date' in values and v < values['start_date']:
            raise ValueError('End date must be after start date')
        return v

# Schema für die Erstellung eines Budgets
class BudgetCreate(BudgetBase):
    """Schema für die Erstellung eines neuen Budgets."""
    is_donation_default: StrictBool = False
    expected_donation_budget_id: int | None = Field(None, gt=0)

# Schema für die Aktualisierung eines Budgets
class BudgetUpdate(BaseModel):
    """Schema für die Aktualisierung eines Budgets."""
    is_donation_default: StrictBool | None = None
    expected_donation_budget_id: int | None = Field(None, gt=0)
    name: Optional[str] = Field(None, description="Name des Budgets")
    description: Optional[str] = Field(None, description="Beschreibung des Budgets")
    total_amount: Optional[Money] = Field(None, description="Gesamtbetrag des Budgets", ge=0)
    outgoing_target: Optional[Money] = Field(None, description="Zielbetrag für ausgehende Zahlungen", ge=0)  # NEU
    start_date: Optional[CalendarDate] = Field(None, description="Startdatum des Budgetzeitraums")
    end_date: Optional[CalendarDate] = Field(None, description="Enddatum des Budgetzeitraums")
    org_unit_id: Optional[int] = Field(None, description="ID der zugeordneten Organisationseinheit")
    notes: Optional[str] = Field(None, description="Zusätzliche Notizen zum Budget")
    color: Optional[str] = Field(None, description="Farbcode für Visualisierung")
    monitoring_enabled: bool | None = None
    monitoring_reason: str | None = Field(None, max_length=1000)
    monitoring_reference: str | None = Field(None, max_length=250)
    
    @validator('end_date')
    def end_date_must_be_after_start_date(cls, v, values):
        """Validiert, dass das Enddatum nach dem Startdatum liegt."""
        if v is not None and 'start_date' in values and values['start_date'] is not None and v < values['start_date']:
            raise ValueError('End date must be after start date')
        return v

# Schema für die Response eines Budgets
class Budget(BudgetBase):
    """Schema für die vollständige Budget-Darstellung."""
    id: int
    plan_status: str = "released"
    is_donation_default: bool = False
    previous_budget_id: int | None = None
    # Budgetüberschreitungen sind gültige Salden und müssen lesbar bleiben.
    remaining_amount: SignedMoney
    outgoing_amount: Optional[Money] = Field(None, description="Betrag der über Ausgangsrechnungen auf das Budget gerechnet wird", ge=0)
    is_archived: bool = Field(default=False, description="Archivierungsstatus")  # NEU
    retention_purged_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    org_unit_name: Optional[str] = Field(None, description="Name der zugeordneten Organisationseinheit")
    
    @staticmethod
    def get_org_unit_name(db, org_unit_id: Optional[int]) -> Optional[str]:
        """Holt den Namen der Organisationseinheit basierend auf der ID."""
        if org_unit_id is None:
            return None
        org_unit = db.query(OrgUnitModel).filter_by(id=org_unit_id).first()
        return org_unit.name if org_unit else None
    
    # Berechnete Eigenschaften
    usage_percentage: float | None
    monitoring: dict | None = None
    is_active: bool
    
    class Config:
        """Pydantic-Konfiguration für ORM-Modus."""
        from_attributes = True

# Schema für die Liste von Budgets 
class BudgetList(BaseModel):
    """Schema für eine Liste von Budgets mit Paginierung."""
    total: int = Field(..., description="Gesamtanzahl der Budgets")
    items: List[Budget] = Field(..., description="Liste der Budgets")
    page: int = Field(..., description="Aktuelle Seite")
    page_size: int = Field(..., description="Anzahl der Elemente pro Seite")
    pages: int = Field(..., description="Gesamtanzahl der Seiten")

# Schema für Budget-Filter
class BudgetFilter(BaseModel):
    """Schema für Filterparameter bei Budget-Abfragen."""
    org_unit_id: Optional[int] = Field(None, description="Filter nach Organisationseinheit-ID")
    is_active: Optional[bool] = Field(None, description="Filter nach aktiven Budgets")
    is_archived: Optional[bool] = Field(None, description="Filter nach archivierten Budgets")  # NEU
    min_amount: Optional[Money] = Field(None, description="Minimaler Budget-Betrag")
    max_amount: Optional[Money] = Field(None, description="Maximaler Budget-Betrag")
    start_date: Optional[datetime] = Field(None, description="Startdatum für Zeitfilter")
    end_date: Optional[datetime] = Field(None, description="Enddatum für Zeitfilter")
    search: Optional[str] = Field(None, description="Suchbegriff (Name oder Beschreibung)")

# Schema für Budget-Nutzungsstatistik
class BudgetUsageStats(BaseModel):
    """Schema für Budget-Nutzungsstatistiken."""
    id: int
    name: str
    total_amount: Money
    remaining_amount: SignedMoney
    outgoing_target: Optional[Money] = None  # NEU
    usage_percentage: float | None
    color: Optional[str] = None
    is_archived: bool = Field(default=False)  # NEU
    
    class Config:
        """Pydantic-Konfiguration für ORM-Modus."""
        from_attributes = True

# NEU: Schema für Archivierung/Reaktivierung
class BudgetArchiveRequest(BaseModel):
    """Schema für die Archivierung oder Reaktivierung eines Budgets."""
    is_archived: bool = Field(..., description="Archivierungsstatus (True = archivieren, False = reaktivieren)")
class BudgetCopyRequest(BaseModel):
    """Schema für die Kopierung von Budgets zwischen Jahren."""
    source_year: int = Field(..., description="Quelljahr aus dem kopiert werden soll", ge=2000, le=2100)
    target_year: int = Field(..., description="Zieljahr in das kopiert werden soll", ge=2000, le=2100)
    copy_active_only: bool = Field(True, description="Nur aktive Budgets kopieren (die im Quelljahr gültig waren)")
    copy_archived: bool = Field(False, description="Auch archivierte Budgets kopieren")
    
    @validator('target_year')
    def target_year_different_from_source(cls, v, values):
        """Validiert, dass Ziel- und Quelljahr unterschiedlich sind."""
        if 'source_year' in values and v == values['source_year']:
            raise ValueError('Target year must be different from source year')
        return v


class BudgetCopyResult(BaseModel):
    """Schema für das Ergebnis der Budget-Kopierung."""
    source_year: int
    target_year: int
    budgets_found: int = Field(..., description="Anzahl gefundener Budgets im Quelljahr")
    budgets_copied: int = Field(..., description="Anzahl erfolgreich kopierter Budgets")
    budgets_skipped: int = Field(..., description="Anzahl übersprungener Budgets")
    copied_budgets: List[dict] = Field(..., description="Details der kopierten Budgets")
    errors: List[str] = Field(default=[], description="Aufgetretene Fehler")
