"""
Pydantic-Schemas für Rechnungen definieren die Validierung und Serialisierung von Rechnungsdaten für die API
"""
from datetime import datetime, date
from decimal import Decimal
from core.invoice_ids import InvoiceId
from core.invoice_discounts import with_discounts
from schema.money import Money, Percentage
from typing import Optional, List, Literal
from pydantic import AliasPath, BaseModel, Field, field_validator
from core.bank_validation import optional_iban
from models.invoice import InvoiceStatus
from schema.budget_distribution import DistributionLine

# --- Schemas für Rechnungsposten (InvoiceItem) ---

class InvoiceItemBase(BaseModel):
    """Basisschema für eine Rechnungsposition."""
    position: int = Field(..., description="Position der Rechnung (beginnend bei 1)", ge=1)
    description: str = Field(..., description="Beschreibung der Rechnungsposition")
    tax_percent: Percentage = Field(...,description="Steuersatz z.B 19% MwSt")
    tax_amount: Money = Field(..., description="Steuerbetrag")
    amount: Money = Field(..., description="Betrag der Position", ge=0)

class InvoiceItemCreate(InvoiceItemBase):
    """Schema zur Erstellung einer Rechnungsposition."""
    pass

class InvoiceItemUpdate(BaseModel):
    """Schema zur Aktualisierung einer Rechnungsposition."""
    description: Optional[str] = Field(None, description="Neue Beschreibung der Position")
    amount: Optional[Money] = Field(None, description="Neuer Betrag der Position", ge=0)
    tax_percent: Optional[Percentage] = Field(None,description="Steuersatz z.B 19% MwSt")
    tax_amount: Optional[Money] = Field(None, description="Steuerbetrag")

class InvoiceItem(InvoiceItemBase):
    """Schema für die vollständige Darstellung einer Rechnungsposition."""
    invoice_id: InvoiceId
    invoice_version: int

    class Config:
        from_attributes = True

# HINZUGEFÜGT: Das fehlende Schema wieder eingefügt
class InvoiceItemList(BaseModel):
    """Schema für mehrere Rechnungspositionen (z. B. bei Rechnung anzeigen)."""
    items: List[InvoiceItem]

# --- Schemas für Rechnungen (Invoice) ---

# Basisschema für Rechnungen mit gemeinsamen Attributen
class InvoiceBase(BaseModel):
    """Gemeinsame Attribute für alle Rechnungs-Schemas."""
    # Bestehende Felder
    invoice_number: str = Field(..., description="Rechnungsnummer des jeweiligen Ausstellers")
    is_outgoing: bool = Field(..., description="Rechung ist eine Ausgangsrechnung") 
    description: str = Field(..., description="Beschreibung der Rechnung")
    amount: Money = Field(..., description="Brutto-Rechnungsbetrag", ge=0)
    iban: Optional[str] = Field(None, description="IBAN für Überweisungen")
    payment_method: Literal['transfer', 'direct_debit'] = 'transfer'
    due_date: Optional[datetime] = Field(None, description="Fälligkeitsdatum")
    notes: Optional[str] = Field(None, description="Interne Notizen zur Rechnung")
    budget_id: Optional[int] = Field(None, description="ID des zugeordneten Budgets")
    budget_distribution: list[DistributionLine] | None = Field(None, max_length=200)

    # Neue optionale Felder
    invoice_date: Optional[datetime] = Field(None, description="Rechnungsdatum")
    supplier_name: Optional[str] = Field(None, description="Name des Lieferanten")
    customer_name: Optional[str] = Field(None, description="Name des Kunden")
    currency: Optional[str] = Field(None, description="Währung (z.B. 'EUR')")
    total_net_amount: Optional[Money] = Field(None, description="Gesamtbetrag netto")
    total_tax_amount: Optional[Money] = Field(None, description="Gesamtbetrag der Steuer")
    bic: Optional[str] = Field(None, description="BIC des Bankkontos")
    bank_name: Optional[str] = Field(None, description="Name der Bank")
    account_name: Optional[str] = Field(None, description="Name des Kontoinhabers")
    extraction_source: Optional[str] = Field(None, description="Quelle der Datenextraktion (z.B. 'ocr', 'manual')")
    supplier_address: Optional[str] = Field(None, description="Adresse des Lieferanten")
    supplier_zip_code: Optional[str] = Field(None, description="PLZ des Lieferanten")
    supplier_city: Optional[str] = Field(None, description="Ort des Lieferanten")
    supplier_country: Optional[str] = Field(None, description="Land des Lieferanten")
    supplier_email: Optional[str] = Field(None, description="E-Mail des Lieferanten")
    customer_address: Optional[str] = Field(None, description="Adresse des Kunden")
    customer_zip_code: Optional[str] = Field(None, description="PLZ des Kunden")
    customer_city: Optional[str] = Field(None, description="Ort des Kunden")
    customer_country: Optional[str] = Field(None, description="Land des Kunden")
    customer_email: Optional[str] = Field(None, description="E-Mail des Kunden")
    vat_id: Optional[str] = Field(None, description="Umsatzsteuer-Identifikationsnummer")
    tax_number: Optional[str] = Field(None, description="Steuernummer")
    service_period_start: Optional[datetime] = Field(None, description="Beginn des Leistungszeitraums")
    service_period_end: Optional[datetime] = Field(None, description="Ende des Leistungszeitraums")
    discount_percentage: Optional[Percentage] = Field(None, description="Skontosatz in Prozent")
    discount_days: Optional[int] = Field(None, description="Skontofrist in Tagen")
    payment_terms: Optional[str] = Field(None, description="Text der Zahlungsbedingungen")
    payment_amount: Optional[Money] = Field(None, description="Tatsächlicher Zahlbetrag (z.B. nach Skontoabzug)")

# Schema für die Erstellung einer Rechnung
class InvoiceCreate(InvoiceBase):
    """Schema für die Erstellung einer neuen Rechnung."""
    invoice_number: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    supplier_name: Optional[str] = Field(None, max_length=255)
    currency: Optional[str] = Field(None, max_length=3)
    notes: Optional[str] = Field(None, max_length=5000)
    items: Optional[List[InvoiceItemCreate]] = Field([], description="Liste der Rechnungsposten")
    _iban = field_validator('iban', mode='before')(optional_iban)

# Schema für die Aktualisierung einer Rechnung
class InvoiceUpdate(BaseModel):
    payment_method: Literal['transfer', 'direct_debit'] = 'transfer'
    budget_distribution: list[DistributionLine] | None = Field(None, max_length=200)
    _iban = field_validator('iban', mode='before')(optional_iban)
    iban: Optional[str] = Field(None, max_length=34)
    """Schema für die Aktualisierung einer Rechnung."""
    invoice_number: Optional[str] = Field(None, min_length=1, max_length=100, description="Rechnungsnummer des jeweiligen Ausstellers")
    description: Optional[str] = Field(None, min_length=1, max_length=500, description="Beschreibung der Rechnung")
    amount: Optional[Money] = Field(None, description="Rechnungsbetrag", ge=0)
    due_date: Optional[datetime] = Field(None, description="Fälligkeitsdatum")
    status: Optional[InvoiceStatus] = Field(None, description="Status der Rechnung")
    notes: Optional[str] = Field(None, max_length=5000, description="Interne Notizen zur Rechnung")
    budget_id: Optional[int] = Field(None, description="ID des zugeordneten Budgets")
    
    # Neue optionale Felder für die Aktualisierung
    invoice_date: Optional[datetime] = Field(None, description="Rechnungsdatum")
    supplier_name: Optional[str] = Field(None, max_length=255, description="Name des Lieferanten")
    customer_name: Optional[str] = Field(None, description="Name des Kunden")
    currency: Optional[str] = Field(None, max_length=3, description="Währung (z.B. 'EUR')")
    total_net_amount: Optional[Money] = Field(None, description="Gesamtbetrag netto")
    total_tax_amount: Optional[Money] = Field(None, description="Gesamtbetrag der Steuer")
    bic: Optional[str] = Field(None, description="BIC des Bankkontos")
    bank_name: Optional[str] = Field(None, description="Name der Bank")
    account_name: Optional[str] = Field(None, description="Name des Kontoinhabers")
    extraction_source: Optional[str] = Field(None, description="Quelle der Datenextraktion")
    supplier_address: Optional[str] = Field(None, description="Adresse des Lieferanten")
    supplier_zip_code: Optional[str] = Field(None, description="PLZ des Lieferanten")
    supplier_city: Optional[str] = Field(None, description="Ort des Lieferanten")
    supplier_country: Optional[str] = Field(None, description="Land des Lieferanten")
    supplier_email: Optional[str] = Field(None, description="E-Mail des Lieferanten")
    customer_address: Optional[str] = Field(None, description="Adresse des Kunden")
    customer_zip_code: Optional[str] = Field(None, description="PLZ des Kunden")
    customer_city: Optional[str] = Field(None, description="Ort des Kunden")
    customer_country: Optional[str] = Field(None, description="Land des Kunden")
    customer_email: Optional[str] = Field(None, description="E-Mail des Kunden")
    vat_id: Optional[str] = Field(None, description="Umsatzsteuer-Identifikationsnummer")
    tax_number: Optional[str] = Field(None, description="Steuernummer")
    service_period_start: Optional[datetime] = Field(None, description="Beginn des Leistungszeitraums")
    service_period_end: Optional[datetime] = Field(None, description="Ende des Leistungszeitraums")
    discount_percentage: Optional[Percentage] = Field(None, description="Skontosatz in Prozent")
    discount_days: Optional[int] = Field(None, description="Skontofrist in Tagen")
    payment_terms: Optional[str] = Field(None, description="Text der Zahlungsbedingungen")
    payment_amount: Optional[Money] = Field(None, description="Tatsächlicher Zahlbetrag")

# Schema für den Status-Update einer Rechnung
class InvoiceStatusUpdate(BaseModel):
    """Schema für die Aktualisierung des Status einer Rechnung."""
    status: InvoiceStatus = Field(..., description="Neuer Status der Rechnung")

# Schema für die Response einer Rechnung
class CurrentInvoiceAmounts(BaseModel):
    gross: Money
    outstanding: Money
    refundable: Money


class Invoice(InvoiceBase):
    """Schema für die vollständige Rechnungsdarstellung."""
    payment_date: date | None = None
    id: InvoiceId
    is_self_billed: bool = False
    is_supplier_credit: bool = False
    expense_reduction: bool = False
    direct_debit_blocked_at: datetime | None = None
    budget_approvals: list[dict] = Field(default_factory=list)
    version: int
    responsibility: Optional[dict] = None
    current_amounts: CurrentInvoiceAmounts | None = None
    treasury_review_required: bool = False
    status: InvoiceStatus
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    creator_id: int
    document_format: Optional[str] = None
    validation_report: Optional[dict] = None
    file_name: Optional[str] = None
    file_media_type: Optional[str] = None
    xml_name: Optional[str] = None
    has_file: bool
    has_pdf: bool
    has_xml: bool
    
    # Berechnete Eigenschaften
    is_paid: bool
    is_overdue: bool
    
    # Zugehörige Daten
    items: List[InvoiceItem] = Field([], description="Liste der Rechnungsposten")
    
    class Config:
        """Pydantic-Konfiguration für ORM-Modus."""
        from_attributes = True

class OutgoingPosition(BaseModel):
    number: str
    description: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    tax_percent: Decimal
    discount_kind: Literal["amount", "percent"]
    discount_value: Decimal
    net_amount: Decimal
    tax_note: str | None


class OutgoingPositionGroup(BaseModel):
    title: str | None
    positions: list[OutgoingPosition]
    subtotal: Decimal


class OutgoingPositions(BaseModel):
    groups: list[OutgoingPositionGroup]
    show_discount: bool
    tax_note: str | None


class InvoiceDetail(Invoice):
    """Include exact source data only when opening an authorized invoice."""
    manual_discount: dict | list[dict] | None = Field(None, validation_alias=AliasPath('document_data', 'manual_discount'))
    applied_discount: Money | None = None
    applied_goodwill: Money | None = None
    cash_paid_amount: Money | None = None
    duplicate_check: dict | None = None
    duplicate_documents: list[dict] = Field(default_factory=list)
    dispatch_data: Optional[dict] = None
    refund_reference: dict | None = None
    outgoing_positions: OutgoingPositions | None = None
    source_corrections: dict | None = Field(None, validation_alias=AliasPath('document_data', 'corrections'))
    introduction: Optional[str] = Field(
        None, validation_alias=AliasPath("document_data", "einleitung"),
        description="Anrede und Einleitung einer erstellten Rechnung",
    )
    customer_address_addition: Optional[str] = Field(
        None, validation_alias=AliasPath("document_data", "kunde_adresszusatz"),
        description="Abteilung / Adresszusatz des Empfängers einer erstellten Rechnung",
    )
    supplier_address_addition: str | None = Field(
        None, validation_alias=AliasPath('document_data', 'lieferant_adresszusatz'),
    )
    source_metadata: Optional[dict] = Field(
        None, validation_alias=AliasPath("document_data", "metadata"),
        description="Gespeicherte Originalangaben mit vollständigen E-Rechnungspositionen",
    )

    @field_validator("source_metadata")
    @classmethod
    def show_stored_payment_terms(cls, metadata):
        return with_discounts(metadata)


class DiscountDeadline(BaseModel):
    deadline: date
    percent: str


class InvoiceListItem(Invoice):
    discount_deadlines: list[DiscountDeadline] = Field(default_factory=list)


class InvoiceList(BaseModel):
    """Schema für eine Liste von Rechnungen mit Paginierung."""
    total: int = Field(..., description="Gesamtanzahl der Rechnungen")
    items: List[InvoiceListItem] = Field(..., description="Liste der Rechnungen")
    page: int = Field(..., description="Aktuelle Seite")
    page_size: int = Field(..., description="Anzahl der Elemente pro Seite")
    pages: int = Field(..., description="Gesamtanzahl der Seiten")

# Schema für Rechnungs-Filter
class InvoiceFilter(BaseModel):
    """Schema für Filterparameter bei Rechnungsabfragen."""
    status: Optional[InvoiceStatus] = Field(None, description="Status der Rechnung")
    view: Optional[Literal['all', 'offen', 'bezahlt', 'archiv']] = Field(None, description="Statusgruppe der Rechnungsübersicht")
    min_amount: Optional[Money] = Field(None, description="Minimaler Rechnungsbetrag")
    max_amount: Optional[Money] = Field(None, description="Maximaler Rechnungsbetrag")
    start_date: Optional[datetime] = Field(None, description="Startdatum für Zeitfilter")
    end_date: Optional[datetime] = Field(None, description="Enddatum für Zeitfilter")
    budget_id: Optional[int] = Field(None, description="Filter nach Budget-ID")
    search: Optional[str] = Field(None, description="Suchbegriff (Rechnungsnummer oder Beschreibung)")
    org_unit_id: Optional[int] = Field(None, description="Filter nach Organisationseinheit-ID")
