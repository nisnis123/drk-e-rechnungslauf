from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from core.invoice_ids import InvoiceId
from schema.money import Money,SignedMoney


class BookingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID
    kind: Literal["expense", "income"]
    amount: Money = Field(gt=0)
    booking_date: date
    payment_method: Literal["transfer", "direct_debit", "cash", "other"]
    description: str = Field(min_length=3, max_length=2000)
    counterparty: str = Field(min_length=2, max_length=200)
    reference: str = Field(min_length=2, max_length=200)
    authorization_reference: str = Field(default="", max_length=1000)
    confirmed: Literal[True]

    @model_validator(mode="after")
    def expense_basis(self):
        if self.kind == "expense" and len(self.authorization_reference) < 5:
            raise ValueError("Bei Ausgaben bitte die bestehende Freigabe oder Buchungsgrundlage angeben (mindestens 5 Zeichen).")
        return self


class BookingReversal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID
    reason: str = Field(min_length=5, max_length=1000)


class BookingView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    budget_id: int
    entry_id: int
    reversal_of_id: int | None
    reversed_by_id: int | None = None
    actor_id: int
    actor_name: str
    kind: str
    amount: Money
    booking_date: date
    payment_method: str
    description: str
    counterparty: str
    reference: str
    authorization_reference: str
    reversal_reason: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def utc_timestamp(cls, value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class BookingList(BaseModel):
    items: list[BookingView]
    total: int
    page: int
    page_size: int
    can_book: bool
    is_archived: bool
    expense_total: Money
    income_total: Money


class BudgetJournalItem(BaseModel):
    id: int | InvoiceId
    source: Literal['manual', 'invoice', 'refund']
    invoice_id: InvoiceId | None = None
    kind: Literal['expense', 'income']
    amount: SignedMoney
    is_supplier_credit: bool = False
    income_reduction: Money | None = None
    income_refunded: Money | None = None
    income_received: SignedMoney | None = None
    income_outstanding: Money | None = None
    currency: str
    booking_date: date | None
    invoice_date: date | None = None
    created_at: datetime
    description: str
    counterparty: str
    reference: str
    actor_name: str
    payment_state: Literal['paid', 'open', 'draft', 'rejected', 'unknown', 'reversal']
    payment_method: str | None = None
    invoice_status: str | None = None
    is_archived: bool = False
    due_date: date | None = None
    authorization_reference: str = ''
    reversal_of_id: int | None = None
    reversed_by_id: int | None = None
    reversal_reason: str | None = None

    @field_validator('created_at')
    @classmethod
    def utc_timestamp(cls, value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class BudgetJournal(BaseModel):
    items: list[BudgetJournalItem]
    total: int
    page: int
    page_size: int
    can_book: bool
    is_archived: bool
    paid_expense_total: SignedMoney
    paid_income_total: SignedMoney
    open_expense_total: Money
    open_income_total: Money
    unconverted_invoice_count: int
