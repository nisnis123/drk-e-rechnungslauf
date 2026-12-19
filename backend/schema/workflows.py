from datetime import datetime, date
from typing import Optional, Literal
from pydantic import BaseModel, Field, ConfigDict, StrictBool, field_validator, model_validator
from core.invoice_ids import InvoiceId


class MailContent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    include_additional_file: StrictBool | None = None
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)

    @field_validator('subject', 'body')
    @classmethod
    def safe_text(cls, value, info):
        if not value.strip() or any(ord(c) < 32 and (info.field_name == 'subject' or c not in '\n\r\t') for c in value):
            raise ValueError('Bitte einen verständlichen Mailtext ohne unzulässige Steuerzeichen eingeben.')
        return value.strip()


class ManualDelivery(BaseModel):
    model_config = ConfigDict(extra='forbid')
    method: Literal['post', 'email_external', 'portal', 'personal', 'other']
    note: str = Field(min_length=1, max_length=1000)
    confirmed: StrictBool
    content: MailContent | None = None

    @model_validator(mode='after')
    def confirmation(self):
        if not self.confirmed or not self.note.strip():
            raise ValueError('Bitte den tatsächlichen Versand der geprüften Unterlagen ausdrücklich bestätigen.')
        return self


class ActionCommentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    comment: str | None = Field(default=None, max_length=2000)

    @field_validator('comment')
    @classmethod
    def comment_text(cls, value):
        if value is None:
            return None
        if any(ord(c) < 32 and c not in '\n\r\t' for c in value):
            raise ValueError('Bitte einen Kommentar ohne unzulässige Steuerzeichen eingeben.')
        return value.strip() or None


class ReviewMessage(ActionCommentRequest):
    kind: Literal['ask', 'reply', 'withdraw']
    expected_invoice_version: int = Field(ge=1)
    expected_step_position: int = Field(ge=1)
    expected_step_id: str = Field(max_length=50)


class PaymentRequest(ActionCommentRequest):
    payment_date: date | None = None
    discount_index: int | None = Field(None, strict=True, ge=0, lt=400)

    @model_validator(mode='after')
    def discount_requires_date(self):
        if self.discount_index is not None and not self.payment_date:
            raise ValueError('Für Skonto ist das tatsächliche Bezahldatum erforderlich.')
        return self


class ExecuteStepRequest(PaymentRequest):
    review_items: list[str] = Field(default_factory=list, max_length=8)
    model_config = ConfigDict(extra='forbid')
    expected_invoice_version: int = Field(ge=1)
    expected_step_id: str = Field(min_length=1, max_length=50)
    expected_step_position: int = Field(ge=1)
    mail: MailContent | None = None
    manual_delivery: ManualDelivery | None = None
    recipient_email: str | None = Field(default=None, max_length=254)
    expected_recipient_email: str | None = Field(default=None, max_length=254)

    @field_validator('recipient_email')
    @classmethod
    def validate_recipient_email(cls, value):
        from core.invoice_document import IssuerProfile
        return IssuerProfile.email(value.strip(' ') if value is not None else None)

    @model_validator(mode='after')
    def one_delivery_method(self):
        if self.mail is not None and self.manual_delivery is not None:
            raise ValueError('Bitte genau einen Versandweg wählen.')
        if self.expected_recipient_email is not None and self.recipient_email is None:
            raise ValueError('Bitte die korrigierte E-Mail-Adresse angeben.')
        if self.recipient_email is not None and (self.mail is None or self.expected_step_id != 'SENT2CUSTOMER'):
            raise ValueError('Die E-Mail-Adresse kann nur beim ersten Rechnungsversand geändert werden.')
        return self


class RedeliveryRequest(ExecuteStepRequest):
    failure_id: str = Field(min_length=36, max_length=36)
    received: StrictBool = False

    @model_validator(mode='after')
    def require_resolution(self):
        if self.received:
            if not self.comment or self.mail or self.manual_delivery:
                raise ValueError('Bitte den bestätigten Zugang ohne erneuten Versand begründen.')
        elif not (self.mail or self.manual_delivery):
            raise ValueError('Bitte einen Versandweg auswählen.')
        return self


class ReturnToDraftRequest(ActionCommentRequest):
    expected_invoice_version: int = Field(ge=1)
    confirmed: Literal[True]


class CancellationDraftRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_invoice_version: int = Field(ge=1)


class CancelWorkflowRequest(CancellationDraftRequest, ActionCommentRequest):
    confirmed: StrictBool
    send_cancellation: StrictBool = False
    cancellation_number: str | None = Field(None, min_length=1, max_length=100)
    mail: MailContent | None = None

    @model_validator(mode='after')
    def validate_cancellation(self):
        if not self.confirmed or not self.comment:
            raise ValueError('Bitte den Abbruch begründen und ausdrücklich bestätigen.')
        if self.send_cancellation != bool(self.mail and self.cancellation_number):
            raise ValueError('Für den Stornoversand werden der vorbereitete Stornobeleg und der Mailtext benötigt.')
        if not self.send_cancellation and (self.mail is not None or self.cancellation_number is not None):
            raise ValueError('Beim internen Abbruch sind keine Versandangaben zulässig.')
        return self


class WorkflowBase(BaseModel):
    invoice_version: int
    process_version_number: int | None = None
    invoice_id: InvoiceId = Field(..., description="ID der zugehörigen Rechnung")
    step_id: str = Field(..., description="ID des Schrittes, z. B. 'CHECKED'")
    step_position: int = Field(..., description="Position im Workflow")
    description: str = Field(..., description="Beschreibung des Workflow-Schritts")
    responsible: str = Field(..., description="Rolle, die für den Schritt zuständig ist")
    action : str = Field(..., description="Aktion, die für den Schritt erforderlich ist")

class WorkflowComment(BaseModel):
    id: int
    actor_id: int | None
    actor_name: str
    created_at: datetime
    completed_at: datetime | None = None
    comment: str


class WorkflowOut(WorkflowBase):
    temporary_review_access: bool = False
    execution_order: int | None = None
    review_checklist: list[str] = Field(default_factory=list)
    review_comment_required: bool = False
    review_clarification: bool = False
    review_exchange: list[dict] = Field(default_factory=list)
    statement_closure: bool = False
    comments: list[WorkflowComment] = Field(default_factory=list)
    completed: bool = Field(..., description="Ob der Schritt abgeschlossen ist")
    completed_by: Optional[int] = Field(default=None, description="ID des Benutzers, der den Schritt abgeschlossen hat")
    completed_by_name: Optional[str] = Field(default=None, description="Name des Benutzers, der den Schritt abgeschlossen hat")
    completed_at: Optional[datetime] = Field(default=None, description="Zeitpunkt des Abschlusses")
    class Config:
        from_attributes = True

class WorkflowCreate(WorkflowBase):
    completed: Optional[bool] = Field(default=False, description="Ob der Schritt abgeschlossen ist")
    completed_by: Optional[int] = Field(default=None, description="User-ID, die den Schritt abgeschlossen hat")
    completed_at: Optional[datetime] = Field(default=None, description="Zeitpunkt des Abschlusses")


class WorkflowUpdate(BaseModel):
    description: Optional[str] = Field(None, description="Neue Beschreibung")
    responsible: Optional[str] = Field(None, description="Neue Rolle für Zuständigkeit")
    completed: Optional[bool] = Field(None, description="Schritt abgeschlossen?")
    completed_by: Optional[int] = Field(None, description="User-ID für Abschluss")
    completed_at: Optional[datetime] = Field(None, description="Zeitpunkt des Abschlusses")

class DeliveryFailure(BaseModel):
    message_id: str
    document_id: str
    reason: str
    recipient: str
    at: str
    resolution: str | None = None
    resolved_at: str | None = None
    comment: str | None = None
    retry_id: str | None = None
    retry_recipient: str | None = None
    manual_note: str | None = None
    actor_name: str | None = None


class PaymentMethodChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    payment_method: Literal['transfer', 'direct_debit']


class AllowedActions(BaseModel):
    review_message: Literal['ask', 'reply', 'withdraw'] | None = None
    # A temporary hold differs from not being assigned the reminder step.
    reminder_wait: Literal['delivery', 'outbox', 'hold'] | None = None
    reminder_available_from: date | None = None
    payment_method_target: Literal['transfer', 'direct_debit'] | None = None
    transfer_restored: bool = False
    discount_options: list[dict] = Field(default_factory=list)
    delivery_failures: list[DeliveryFailure] = Field(default_factory=list)
    return_to_draft: bool = False
    informational: bool = False
    action: Optional[bool] = Field(default=None, description="Darf die Aktion ausgeführt werden?")
    decline: Optional[bool] = Field(default=None, description="Darf der Workflow beendet werden?")
    paid:  Optional[bool] = Field(default=None, description="Darf der Worflow als bezahlt markiert werden?")
    cancel: bool = False
    cancellation_available: bool = False
    cancellation_reason: str | None = None
    cancelled: bool = False
    cancellation_mode: str | None = None
    cancellation_number: str | None = None
    cancellation_delivery_state: str | None = None
    invoice_version: int | None = None
    is_outgoing: bool = False
    current_step_description: Optional[str] = None  # Beschreibung des aktuellen Schritts
    current_step_action: Optional[str] = None  # Welche Aktion würde ausgeführt werden
    permission_reason: Optional[str] = None  # Grund für Berechtigung/Ablehnung
class Workflow(WorkflowBase):
    completed: bool
    completed_by: Optional[int] = Field(default=None, description="User-ID, die den Schritt abgeschlossen hat")
    completed_by_name: Optional[str] = Field(default=None, description="Name des Benutzers, der den Schritt abgeschlossen hat")
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True
