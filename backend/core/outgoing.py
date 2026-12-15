"""Number allocations are durable; consuming them and saving contacts is atomic."""
import hashlib
import json
import re
from datetime import timedelta
from typing import Annotated, Literal
from fastapi import HTTPException
from pydantic import Field, ValidationError, WrapValidator, field_validator, model_validator

from core.access import roles_for, responsible_org_ids, finance_org_ids, FINANCE_ROLES
from core.browser_sessions import utcnow
from core.invoice_document import DocumentModel, InvoiceDocument, InvoiceLine, IssuerProfile, Rate, TAX_CATEGORIES
from core.provisioning import security_event
from models.budget import Budget
from models.invoice import Invoice
from models.outgoing import NumberSequence, OutgoingNumber, Recipient
from models.outgoing_cancellation import OutgoingCancellation


MIN_PAYMENT_DAYS = 14


def minimum_payment_days(value, handler) -> int:
    try:
        return handler(value)
    except ValidationError as exc:
        if any(error['type'] == 'greater_than_equal' for error in exc.errors()):
            raise ValueError(f"Das Zahlungsziel muss mindestens {MIN_PAYMENT_DAYS} Tage betragen.") from None
        raise


PaymentDays = Annotated[int, Field(ge=MIN_PAYMENT_DAYS, le=365), WrapValidator(minimum_payment_days)]


class OutgoingInvoiceDocument(InvoiceDocument):
    """Validate new/edited outgoing invoices without invalidating historical originals."""

    dokumenttyp: Literal['380', '381', '384'] = '380'

    @model_validator(mode="after")
    def payment_deadline(self):
        if self.dokumenttyp == "380":
            earliest = self.rechnungsdatum + timedelta(days=MIN_PAYMENT_DAYS)
            if not self.faelligkeitsdatum or self.faelligkeitsdatum < earliest:
                raise ValueError(
                    f"Das Zahlungsziel muss mindestens {MIN_PAYMENT_DAYS} Tage nach dem Rechnungsdatum liegen. "
                    f"Bitte wählen Sie als Fälligkeitsdatum den {earliest:%d.%m.%Y} oder ein späteres Datum."
                )
        return self


class OutgoingSettings(DocumentModel):
    number_format: str = Field("{year}-{budget}-{month}-{seq}", min_length=1, max_length=65)
    tax_category: TAX_CATEGORIES = "E"
    tax_rate: Rate = 0
    exemption_reason: str | None = Field("Umsatzsteuerbefreite Leistung", max_length=250)
    payment_days: int = Field(30, ge=1, le=365)
    payment_terms: str = Field("Bitte überweisen Sie den Rechnungsbetrag innerhalb von 30 Tagen nach Rechnungsdatum unter Angabe der Rechnungsnummer.", min_length=1, max_length=500)

    @field_validator("number_format")
    @classmethod
    def safe_format(cls, value):
        remaining = re.sub(r"\{(?:year|budget|month|seq)\}", "", value)
        if value.count("{seq}") != 1 or not re.fullmatch(r"[A-Za-z0-9_./-]*", remaining):
            raise ValueError("Nummernformat: {seq} genau einmal; erlaubt sind {year}, {budget}, {month} sowie Buchstaben, Ziffern, - _ . /.")
        if len(value.format(year="2026", budget="B2147483647", month="12", seq="2147483647")) > 100:
            raise ValueError("Das Nummernformat ist zu lang.")
        return value

    @model_validator(mode="after")
    def tax(self):
        InvoiceLine(positionsnummer="1", beschreibung="Vorgabe", menge=1, einheit="H87",
                    einzelpreis_netto=0, steuerkategorie=self.tax_category,
                    umsatzsteuersatz=self.tax_rate, steuerbefreiungsgrund=self.exemption_reason)
        return self


class OutgoingSettingsInput(OutgoingSettings):
    # Stored legacy settings remain readable and can be corrected in the UI.
    payment_days: PaymentDays = 30


class TemplateData(DocumentModel):
    betreff: str | None = Field(None, max_length=500)
    einleitung: str | None = Field(None, max_length=5000)
    waehrung: str = Field("EUR", pattern=r"^[A-Z]{3}$")
    payment_days: PaymentDays = 30
    zahlungsbedingung_text: str = Field(min_length=1, max_length=500)
    posten: list[InvoiceLine] = Field(min_length=1, max_length=200)

    @field_validator('posten')
    @classmethod
    def positive_quantities(cls, lines):
        if any(line.menge <= 0 for line in lines):
            raise ValueError('Rechnungsvorlagen benötigen positive Mengen.')
        return lines


def settings_for(config, *, for_editor=False):
    settings = OutgoingSettings.model_validate(config.organization.get("outgoing", {}))
    if for_editor:
        from core.tax_reasons import disabled_default
        if disabled_default(config, settings.tax_category, settings.exemption_reason):
            settings = settings.model_copy(update={"exemption_reason": None})
    return settings


def visible_budgets(db, claims):
    if roles_for(claims) & FINANCE_ROLES:
        return db.query(Budget.id)
    return db.query(Budget.id).filter(Budget.org_unit_id.in_(finance_org_ids(db, claims)))


def may_manage_template(db, claims, actor, budget_id):
    if roles_for(claims) & {"admin", "treasurer"}:
        return True
    budget = db.get(Budget, budget_id) if budget_id else None
    return bool(budget and not budget.is_archived and budget.org_unit_id in responsible_org_ids(db, actor))


def reserve_number(db, config, actor, budget_id, invoice_date, key):
    from models.invoice_correction import OutgoingCredit
    # Caller holds AppConfiguration FOR UPDATE. All allocations/consumptions
    # use that same lock, including repeated requests after network failures.
    old = db.get(OutgoingNumber, key)
    if old:
        if ((old.actor_id, old.budget_id, old.invoice_date) != (actor, budget_id, invoice_date)
                or old.invoice_id or db.query(OutgoingCancellation.invoice_id).filter_by(number_key=old.key).first()
                or db.query(OutgoingCredit.id).filter_by(number_key=old.key).first()):
            raise HTTPException(409, "Diese Nummernreservierung gehört bereits zu einem anderen Vorgang.")
        return old
    recent = db.query(OutgoingNumber).filter(OutgoingNumber.actor_id == actor,
        OutgoingNumber.invoice_id.is_(None), ~OutgoingNumber.key.in_(db.query(OutgoingCancellation.number_key).filter(
            OutgoingCancellation.number_key.is_not(None))), ~OutgoingNumber.key.in_(db.query(OutgoingCredit.number_key)),
        OutgoingNumber.created_at > utcnow() - timedelta(days=1)).count()
    if recent >= 100:
        raise HTTPException(429, "Zu viele ungenutzte Nummernreservierungen. Bitte vorhandene Entwürfe abschließen.")
    sequence = db.get(NumberSequence, 1)
    if sequence is None:  # also supports isolated metadata-created test databases
        sequence = NumberSequence(id=1, next_value=1)
        db.add(sequence)
    fmt = settings_for(config).number_format
    for _ in range(1000):
        number = fmt.format(year=f"{invoice_date.year:04}", month=f"{invoice_date.month:02}", budget=f"B{budget_id}", seq=f"{sequence.next_value:04}")
        sequence.next_value += 1
        if not db.query(Invoice.id).filter_by(invoice_number=number, is_outgoing=True).first() and not db.query(OutgoingNumber.key).filter_by(number=number).first():
            break
    else:
        raise HTTPException(409, "Nummernkreis kollidiert mit Altbestand. Bitte Nummernformat ändern.")
    item = OutgoingNumber(key=key, number=number, actor_id=actor, budget_id=budget_id,
                          invoice_date=invoice_date, created_at=utcnow())
    db.add(item)
    security_event(db, "outgoing.number_reserved", actor_id=actor, details={"number": number, "budget_id": budget_id})
    db.flush()
    return item


def require_number(db, document, actor, budget_id, invoice=None):
    from models.invoice_correction import OutgoingCredit
    if invoice:
        if not invoice.is_outgoing or document.rechnungsnummer != invoice.invoice_number:
            raise HTTPException(422, "Die automatisch vergebene Rechnungsnummer kann nicht geändert werden.")
        return None
    item = db.query(OutgoingNumber).filter_by(number=document.rechnungsnummer).first()
    if (not item or (item.actor_id, item.budget_id, item.invoice_date) != (actor, budget_id, document.rechnungsdatum)
            or item.invoice_id or db.query(OutgoingCancellation.invoice_id).filter_by(number_key=item.key).first()
            or db.query(OutgoingCredit.id).filter_by(number_key=item.key).first()):
        raise HTTPException(409, "Bitte eine neue automatische Rechnungsnummer für Budget und Rechnungsdatum anfordern.")
    return item


RECIPIENT_FIELDS = ("kunde_name", "kunde_adresszusatz", "kunde_adresse", "kunde_plz", "kunde_ort", "kunde_land", "kunde_email", "kunde_ust_idnr", "kunde_endpoint", "kunde_endpoint_scheme", "kundennummer", "lieferant_id")


class RecipientData(DocumentModel):
    kunde_name: str = Field(min_length=1, max_length=200)
    kunde_adresszusatz: str | None = Field(None, max_length=250)
    kunde_adresse: str = Field(min_length=1, max_length=250)
    kunde_plz: str = Field(min_length=1, max_length=20)
    kunde_ort: str = Field(min_length=1, max_length=100)
    kunde_land: str = Field("DE", pattern=r"^[A-Z]{2}$")
    kunde_email: str | None = Field(None, max_length=254)
    kunde_ust_idnr: str | None = Field(None, max_length=50)
    kunde_endpoint: str | None = Field(None, max_length=200)
    kunde_endpoint_scheme: str | None = Field(None, max_length=10)
    kundennummer: str | None = Field(None, max_length=100)
    lieferant_id: str | None = Field(None, max_length=100)

    @field_validator("kunde_email")
    @classmethod
    def email(cls, value):
        return IssuerProfile.email(value)


def recipient_fingerprint(data):
    # Keep hashes of existing contacts stable when the optional field is empty.
    data = {key: value for key, value in data.items()
            if key != "_delivery" and (key not in {"kunde_adresszusatz", "lieferant_id"} or value)}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def remember_recipient(db, document, budget_id, *, default_supplier_id=None):
    data = {key: getattr(document, key) for key in RECIPIENT_FIELDS}
    if data["lieferant_id"] == default_supplier_id:
        data["lieferant_id"] = None
    digest = recipient_fingerprint(data)
    if not db.query(Recipient.id).filter_by(budget_id=budget_id, fingerprint=digest).first():
        db.add(Recipient(budget_id=budget_id, fingerprint=digest, name=document.kunde_name, data=data))
