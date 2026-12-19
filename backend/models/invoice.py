"""
Rechnungs-Modell für das Rechnungsverwaltungssystem.
Definiert die Datenbankstruktur für Rechnungen und zugehörige Status-Enums.
"""
import enum
from uuid import uuid4
from sqlalchemy import Uuid, Column, Integer, String, Numeric, ForeignKey, Boolean, Enum, Text, CheckConstraint, event, Date
from sqlalchemy.orm import relationship
from sqlalchemy.sql import false, func
from core.db_types import DocumentBytes as LONGBLOB

from core.db_types import UTCDateTime as DateTime, DocumentJSON as JSON
from database import Base

class InvoiceStatus(str, enum.Enum):
    """
    Enum für mögliche Rechnungsstatus basierend auf Workflow-Konfiguration.
    Wird als String-Enum implementiert für bessere Kompatibilität mit FastAPI.
    """
    
    # Gemeinsame Stati für alle Workflows
    ASSIGNED = "ASSIGNED"
    PAID = "PAID"
    
    # Stati für Rechnungen < 500€ (LESS500)
    CHECKED = "CHECKED"
    SEND2PAY = "SEND2PAY"
    
    # Stati für Rechnungen zwischen 500€ und 1000€ (BETWEEN500AND1000)
    CONFIRMED_BY_BUDGET_OWNER = "CONFIRMED_BY_BUDGET_OWNER"
    INFO_SENT_AND_READY_FOR_PAYMENT = "INFO_SENT_AND_READY_FOR_PAYMENT"
    
    # Stati für Rechnungen > 1000€ mit Genehmigung (MORE1000_APPROVED)
    CHECKED_BY_BUDGET_OWNER = "CHECKED_BY_BUDGET_OWNER"
    PENDING_GL_APPROVAL = "PENDING_GL_APPROVAL"
    APPROVED_BY_GL_INFO_SENT = "APPROVED_BY_GL_INFO_SENT"
    SEND2PAY_GL_APPROVED = "SEND2PAY_GL_APPROVED"
    
    # Stati für ausgehende Rechnungen (OUTGOING_INVOICE)
    OUT_DRAFT_CREATED = "OUT_DRAFT_CREATED"
    OUT_AWAITING_APPROVAL = "OUT_AWAITING_APPROVAL"
    OUT_APPROVED_READY_TO_SEND = "OUT_APPROVED_READY_TO_SEND"
    OUT_SENT_AWAITING_PAYMENT = "OUT_SENT_AWAITING_PAYMENT"
    OUT_PAYMENT_REMINDER_1_SENT = "OUT_PAYMENT_REMINDER_1_SENT"
    OUT_PAYMENT_REMINDER_2_SENT = "OUT_PAYMENT_REMINDER_2_SENT"
    OUT_COLLECTION_PROCESS_ACTIVE = "OUT_COLLECTION_PROCESS_ACTIVE"
    OUT_PAYMENT_RECEIVED_BOOKED = "OUT_PAYMENT_RECEIVED_BOOKED"
    OUT_PROCESS_CLOSED = "OUT_PROCESS_CLOSED"
    
    # Zusätzliche allgemeine Stati (falls noch benötigt)
    PENDING = "pending"        # Rechnung wartet auf Bearbeitung
    APPROVED = "approved"      # Rechnung genehmigt, aber noch nicht bezahlt
    REJECTED = "rejected"      # Rechnung abgelehnt
    ARCHIVED = "archived"      # Rechnung archiviert (nach Bezahlung)


PAID_INVOICE_STATUSES = frozenset({InvoiceStatus.PAID, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED,
                                  InvoiceStatus.OUT_PROCESS_CLOSED})


class Invoice(Base):
    """
    SQLAlchemy-Modell für Rechnungen -> siehe Datenmodell YouTrack (erweitert)
    
    Attribute:
        id: Primärschlüssel für die Rechnung
        invoice_number: Rechnungsnummer des jeweiligen Ausstellers
        description: Beschreibung der Rechnung
        amount: Rechnungsbetrag
        created_at: Erstellungsdatum
        updated_at: Datum der letzten Aktualisierung
        due_date: Fälligkeitsdatum
        status: Status der Rechnung (aus InvoiceStatus Enum)
        is_archived: Flag, ob die Rechnung archiviert ist
        notes: Interne Notizen zur Rechnung
        owner_id: ID des Besitzers (Fremdschlüssel zu users)
        budget_id: ID des zugeordneten Budgets (Fremdschlüssel zu budgets)
        org_unit_id: ID der zugeordneten Organisationseinheit (Fremdschlüssel zu organizational_units)
    """
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("NOT is_supplier_credit OR (is_outgoing IS FALSE AND NOT is_self_billed AND payment_method = 'transfer' AND amount > 0)", name='ck_supplier_credit'),
        CheckConstraint("NOT expense_reduction OR is_supplier_credit", name='ck_credit_reduction'),
    )
    is_supplier_credit = Column(Boolean, nullable=False, default=False, server_default=false())
    expense_reduction = Column(Boolean, nullable=False, default=False, server_default=false())

    # --- Bestehende Felder (unverändert) ---
    id = Column(Uuid(as_uuid=False), primary_key=True, default=lambda: str(uuid4()), index=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    provisional_budget_ids = Column(JSON, nullable=True)
    payment_date = Column(Date, nullable=True)
    budget_control_revision = Column(Integer, nullable=False, default=1, server_default='1')
    invoice_number = Column(String(100), index=True)
    number_identity = Column(String(64), unique=True, index=True, nullable=True)
    match_number = Column(String(64), index=True)
    match_file = Column(String(64), index=True)
    match_xml = Column(String(64), index=True)
    duplicate_review = Column(JSON, nullable=True)
    waiver_request = Column(JSON, nullable=True)
    bank_review = Column(JSON, nullable=True)
    return_review = Column(JSON, nullable=True)
    description = Column(String(500))
    amount = Column(Numeric(18, 2))  # Bruttobetrag
    iban = Column(String(34), nullable=True)
    payment_method = Column(String(16), nullable=False, default='transfer', server_default='transfer')
    direct_debit_blocked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    due_date = Column(DateTime(timezone=True), nullable=True) # Bestehendes Feld, nullable=True hinzugefügt für Konsistenz
    status = Column(Enum(InvoiceStatus), default=InvoiceStatus.PENDING)
    is_archived = Column(Boolean, default=False)
    is_outgoing = Column(Boolean, default=False)
    is_self_billed = Column(Boolean, nullable=False, default=False, server_default=false())
    file_blob = Column(LONGBLOB, nullable=True)
    xml_blob = Column(LONGBLOB, nullable=True) # HINZUGEFÜGT: Feld für XML-Daten
    document_data = Column(JSON, nullable=True)
    dispatch_data = Column(JSON, nullable=True)
    budget_distribution = Column(JSON, nullable=True)
    document_format = Column(String(16), nullable=True)
    validation_report = Column(JSON, nullable=True)
    file_name = Column(String(255), nullable=True)
    file_media_type = Column(String(100), nullable=True)
    xml_name = Column(String(255), nullable=True)
    notes = Column(Text, nullable=True)
    
    # Fremdschlüssel
    creator_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"))
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="SET NULL"), nullable=True)
    process_version_id = Column(String(36), ForeignKey("process_versions.id", ondelete="RESTRICT"), nullable=True)
    process_branch = Column(String(40), nullable=True)
    process_context = Column(JSON, nullable=True)
    treasury_review_required = Column(Boolean, nullable=False, default=False, server_default="false")
    top_level_approval = Column(Boolean, nullable=False, default=False, server_default="false")
    process_version = relationship('ProcessVersion')

    # --- Neue optionale Felder ---
    invoice_date = Column(DateTime(timezone=True), nullable=True, index=True)
    supplier_name = Column(String(255), nullable=True)
    customer_name = Column(String(255), nullable=True)
    currency = Column(String(3), nullable=True)
    total_net_amount = Column(Numeric(18, 2), nullable=True)
    total_tax_amount = Column(Numeric(18, 2), nullable=True)
    bic = Column(String(11), nullable=True)
    bank_name = Column(String(255), nullable=True)
    account_name = Column(String(255), nullable=True)
    extraction_source = Column(String(100), nullable=True)
    supplier_address = Column(String(255), nullable=True)
    supplier_zip_code = Column(String(20), nullable=True)
    supplier_city = Column(String(100), nullable=True)
    supplier_country = Column(String(100), nullable=True)
    supplier_email = Column(String(255), nullable=True)
    customer_address = Column(String(255), nullable=True)
    customer_zip_code = Column(String(20), nullable=True)
    customer_city = Column(String(100), nullable=True)
    customer_country = Column(String(100), nullable=True)
    customer_email = Column(String(255), nullable=True)
    vat_id = Column(String(50), nullable=True)
    tax_number = Column(String(50), nullable=True)
    service_period_start = Column(DateTime(timezone=True), nullable=True)
    service_period_end = Column(DateTime(timezone=True), nullable=True)
    discount_percentage = Column(Numeric(18, 2), nullable=True)
    discount_days = Column(Integer, nullable=True)
    payment_terms = Column(Text, nullable=True)
    payment_amount = Column(Numeric(18, 2), nullable=True)
    cash_paid_amount = Column(Numeric(18, 2), nullable=True)

    # Beziehungen
    owner = relationship("User", back_populates="invoices")
    budget = relationship("Budget", back_populates="invoices")
    workflows = relationship("Workflows", back_populates="invoice", cascade="all, delete-orphan")
    items = relationship("InvoiceItem", back_populates="invoice", cascade="all, delete-orphan") # Beziehung zu Items hinzugefügt
    budget_allocations = relationship("InvoiceBudgetAllocation", back_populates="invoice", cascade="all, delete-orphan", lazy="selectin")

    @property
    def budget_approvals(self):
        return [dict(budget_id=a.budget_id, budget_name=a.budget.name, amount=a.amount,
                     approved_by=a.approved_by, approved_at=a.approved_at,
                     lead_approved_by=a.lead_approved_by, lead_approved_at=a.lead_approved_at) for a in self.budget_allocations]

    def __repr__(self):
        """String-Repräsentation der Rechnung für Debugging."""
        return f"Invoice(id={self.id}, number='{self.invoice_number}', amount={self.amount}, status={self.status})"
    
    @property
    def has_file(self):
        return bool(self.file_blob)

    @property
    def has_pdf(self):
        return bool(self.file_blob and self.file_blob.startswith(b"%PDF-"))

    @property
    def has_xml(self):
        return bool(self.xml_blob)

    @property
    def is_paid(self):
        """Gibt zurück, ob die Rechnung bezahlt ist."""
        return self.status in PAID_INVOICE_STATUSES
    
    @property
    def is_overdue(self):
        """Gibt zurück, ob die Rechnung überfällig ist."""
        if self.is_outgoing and self.dispatch_data and not self.dispatch_data.get('deliveries', {}).get('SENT2CUSTOMER'):
            return False
        if not self.due_date:
            return False
        from datetime import datetime
        return (self.due_date.replace(tzinfo=None) < datetime.now()
                and not self.is_paid and self.status != InvoiceStatus.ARCHIVED)

class InvoiceItem(Base):
    """
    Einzelpositionen einer Rechnung (z. B. Dienstleistungen, Produkte etc.).
    
    Kombinierter Primärschlüssel aus invoice_id und position.
    """
    __tablename__ = "invoice_items"
    invoice_id = Column(ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True)
    position = Column(Integer, primary_key=True)  # z. B. 1, 2, 3 ...
    description = Column(Text, nullable=False)
    tax_percent = Column(Numeric(18, 2), nullable=False)
    tax_amount = Column(Numeric(18, 2), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)

    @property
    def invoice_version(self):
        return self.invoice.version

    # Beziehung zurück zur Rechnung, back_populates statt backref
    invoice = relationship("Invoice", back_populates="items")

    def __repr__(self):
        return f"InvoiceItem(invoice_id={self.invoice_id}, position={self.position}, amount={self.amount})"


class InvoiceYearShare(Base):
    """Settled portions retained in earlier fiscal years after closing a running invoice."""
    __tablename__ = 'invoice_year_shares'
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True)
    budget_id = Column(ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True, index=True)
    target_id = Column(ForeignKey('budgets.id', ondelete='RESTRICT'), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    booking_date = Column(Date, nullable=False)


class InvoiceBudgetAllocation(Base):
    __tablename__ = 'invoice_budget_allocations'
    __table_args__ = (CheckConstraint('amount > 0', name='ck_invoice_allocation_positive'),
        CheckConstraint('(approved_by IS NULL) = (approved_at IS NULL)', name='ck_invoice_allocation_approval'),
        CheckConstraint('(lead_approved_by IS NULL) = (lead_approved_at IS NULL)', name='ck_invoice_allocation_lead'))
    invoice_id = Column(ForeignKey('invoices.id', ondelete='CASCADE'), primary_key=True)
    budget_id = Column(Integer, ForeignKey('budgets.id', ondelete='RESTRICT'), primary_key=True, index=True)
    amount = Column(Numeric(18, 2), nullable=False)
    approved_by = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    lead_approved_by = Column(Integer, ForeignKey('users.id', ondelete='RESTRICT'), nullable=True)
    lead_approved_at = Column(DateTime(timezone=True), nullable=True)
    invoice = relationship('Invoice', back_populates='budget_allocations')
    budget = relationship('Budget')


from core.invoice_identity import set_number_identity
event.listen(Invoice, 'before_insert', set_number_identity)
event.listen(Invoice, 'before_update', set_number_identity)
