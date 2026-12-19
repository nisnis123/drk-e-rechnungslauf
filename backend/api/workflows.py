from core.board import board_name
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import List
from datetime import datetime, timezone
from sqlalchemy import func

from core.invoice_ids import InvoiceId
from processes.rules import current, current_step, record_evidence, question
from database import get_db
from models.workflows import Workflows as WorkflowModel #
from models.invoice import Invoice as InvoiceModel, InvoiceStatus #
from models.user import User as UserModel #
from schema.workflows import Workflow as WorkflowSchema, AllowedActions, WorkflowOut, PaymentMethodChange
from core.security import valid_access_token, get_accessible_invoice, get_reviewable_invoice, has_role, require_permission
from core.operations import elapsed, emit, on_commit
from time import monotonic
from api.invoices import update_budget_remaining_amount, update_budget_outgoing_amount
from core.invoice_integrity import require_open, check_revision
from core.audit import record_invoice_change
from schema.workflows import ReviewMessage, ExecuteStepRequest, ActionCommentRequest, PaymentRequest, ReturnToDraftRequest, RedeliveryRequest, DeliveryFailure
from core import failed_delivery
from models.mail_outbox import MailOutbox
from workflows.action_validaton_utils import ActionValidationUtils
from workflows.approval_policy import payment_permission
from workflows.labels import action_label
from core.access import roles_for
from core.invoice_duplicates import require_cleared
from core import budget_distribution as distribution
from core.invoice_balance import balance, finalize_legacy_payment, reminder_balance, reminder_pause_until, REMINDERS

from workflows.workflow_executor import WorkflowExecutor # Prüfe diesen Importpfad!

router = APIRouter(
    prefix="/workflows",
    dependencies=[Depends(require_permission("invoice.read"))],
    tags=["workflows"],
    responses={404: {"description": "Not found"}},
)


def require_delivery_settled(db, invoice, *, allow_redelivery=False):
    if not allow_redelivery and failed_delivery.pending(invoice):
        raise HTTPException(409, 'Bitte zuerst die fehlgeschlagene Zustellung klären.')
    if db.query(MailOutbox).filter(
        MailOutbox.invoice_id == invoice.id, MailOutbox.state.notin_(["sent", "cancelled"])
    ).first():
        raise HTTPException(409, "Der Versand dieser Rechnung ist noch nicht bestätigt. Bitte den Postausgang prüfen.")


MAIL_STEPS = {'SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT'}


def local_mailpit_delivery():
    from core.config import settings
    return (settings.LOCAL_MAILPIT_DELIVERY and settings.LOCAL_DEMO_MODE
            and settings.KEYCLOAK_REALM == 'DRK-local' and settings.MAIL_ENABLED
            and settings.SMTP_HOST == 'mailpit' and settings.SMTP_PORT == 1025
            and not settings.SMTP_USER and not settings.SMTP_STARTTLS)


def email_unavailable_reason(db, *, locked=False):
    """Local SMTP capture alone must never enable customer delivery."""
    from core.mailbox_state import transport
    active = transport(db, locked=locked)
    if local_mailpit_delivery():
        return 'Für den lokalen Testversand muss das Rechnungspostfach inaktiv sein.' if active else None
    if not active:
        return 'Der E-Mail-Versand ist nicht möglich, weil kein Rechnungspostfach aktiv ist.'
    if not active.get('outgoing_enabled'):
        return 'Der E-Mail-Versand ist für das Rechnungspostfach deaktiviert.'
    return None


@router.get('/invoice/{invoice_id}/mail-draft')
def mail_draft(db: Session = Depends(get_db), token_data: dict = Depends(valid_access_token),
               invoice: InvoiceModel = Depends(get_accessible_invoice), is_treasurer: bool = Depends(has_role('treasurer'))):
    require_open(invoice)
    require_delivery_settled(db, invoice, allow_redelivery=True)
    issue = failed_delivery.pending(invoice)
    step = failed_delivery.sending_step(db, invoice) if issue else current_step(db, invoice.id)
    if not step or step.step_id not in MAIL_STEPS:
        raise HTTPException(409, 'Aktuell steht kein Mailversand an.')
    actor = UserModel.get_internal_id_by_keycloak_id(db, token_data['sub'])
    allowed, reason = ActionValidationUtils(db, actor, invoice, step, is_treasurer, roles_for(token_data)).validate_step_permissions()
    if not allowed:
        raise HTTPException(403, reason)
    from workflows.customer_mail import default_content
    reason = email_unavailable_reason(db)
    recipient = (invoice.customer_email or '').strip() or None
    available = reason is None
    if available and not recipient and step.step_id in REMINDERS:
        reason = 'Für diese Zahlungserinnerung ist keine E-Mail-Adresse hinterlegt.'
    amounts = reminder_balance(db, invoice) if step.step_id in REMINDERS else None
    from core.invoice_attachments import attachment_options, additional_file, workflow_documents
    documents = workflow_documents(db, invoice, step.step_id)
    return {**default_content(invoice, step.step_id, amounts=amounts), 'recipient':recipient,
            'file_name': invoice.file_name, 'xml_name': invoice.xml_name,
            **attachment_options(documents, additional_file(invoice)), 'expected_invoice_version':invoice.version,
            'failure_id': issue['message_id'] if issue else None,
            'expected_step_id':step.step_id, 'expected_step_position':step.step_position,
            'email_transport_available': available, 'email_available': bool(recipient and available),
            'email_unavailable_reason': reason, 'local_mailpit': local_mailpit_delivery(),
            'dispatch_data': invoice.dispatch_data, 'document_format': invoice.document_format,
            'invoice_date': invoice.invoice_date, 'due_date': invoice.due_date}


def update_recipient(invoice, command):
    if command.recipient_email is not None:
        if command.expected_recipient_email != ((invoice.customer_email or '').strip() or None):
            raise HTTPException(409, 'Die Empfängeradresse stimmt nicht mit der Vorschau überein. Bitte die Rechnung neu laden.')
        # Only the delivery address changes. The address book and approved documents stay intact.
        invoice.customer_email = command.recipient_email


@router.post('/invoice/{invoice_id}/redeliver')
def redeliver(command: RedeliveryRequest, db: Session = Depends(get_db),
              token: dict = Depends(valid_access_token), invoice: InvoiceModel = Depends(get_accessible_invoice)):
    require_open(invoice)
    check_revision(invoice, str(command.expected_invoice_version))
    require_delivery_settled(db, invoice, allow_redelivery=True)
    step = failed_delivery.sending_step(db, invoice)
    if (not failed_delivery.pending(invoice) or not step or
            (step.step_id, step.step_position) != (command.expected_step_id, command.expected_step_position)):
        raise HTTPException(409, 'Es gibt keine passende offene Zustellmeldung.')
    actor = UserModel.get_internal_id_by_keycloak_id(db, token['sub'])
    roles = roles_for(token)
    executor = WorkflowExecutor(db, step, invoice, actor, 'treasurer' in roles, roles=roles, mail_content=command.mail)
    try:
        executor.validate_action()
        if command.mail:
            reason = email_unavailable_reason(db, locked=True)
            if reason:
                raise HTTPException(409, reason)
            update_recipient(invoice, command)
        failed_delivery.resolve(db, invoice, step, actor, command, executor)
        db.commit()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'queued': bool(command.mail)}


@router.post('/invoice/{invoice_id}/prepare-delivery')
async def prepare_delivery(command: ExecuteStepRequest, request: Request, invoice_id: InvoiceId,
                           db: Session = Depends(get_db)):
    if command.mail is not None or command.manual_delivery is not None:
        raise HTTPException(422, 'Die Vorbereitung versendet noch keine Nachricht.')
    from core.outgoing_dispatch import prepare_delivery as prepare
    await prepare(db, request, invoice_id, command)
    from core.financial_access import locked_financial_context
    _, claims, _ = locked_financial_context(db, request, 'invoice.read')
    invoice = db.get(InvoiceModel, invoice_id, populate_existing=True)
    return mail_draft(db, claims, invoice, 'treasurer' in roles_for(claims))

@router.get("/", response_model=List[WorkflowSchema], dependencies=[Depends(require_permission("invoice.review_all"))])
def list_workflows(db: Session = Depends(get_db)):
    return db.query(WorkflowModel).all()

@router.get("/invoice/{invoice_id}/actionrequired/", response_model=AllowedActions)
def check_action_required(
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    invoice: InvoiceModel = Depends(get_accessible_invoice),
    is_treasurer: bool = Depends(has_role("treasurer"))

):
    """
    Prüft welche Aktionen der aktuelle Benutzer für diese Rechnung ausführen darf.

    Returns:
        AllowedActions mit Flags für erlaubte Aktionen
    """
    # User ID aus Token holen
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])

    from core.audit_display import actor_label
    reports = failed_delivery.failures(invoice)
    actors = {item['actor_id'] for item in reports if item.get('actor_id')}
    names = {actor: actor_label(db, actor) for actor in actors}
    allowed_actions = AllowedActions(
        action=False,
        decline=False,
        paid=False,
        delivery_failures=[DeliveryFailure.model_validate(dict(item, actor_name=names.get(item.get('actor_id')),
            manual_note=item.get('manual', {}).get('note'))) for item in reports]
    )

    # 1. Prüfe ob es einen aktiven Workflow-Schritt gibt
    next_step = current_step(db, invoice.id)

    payable = None
    issue = failed_delivery.pending(invoice)
    if issue:
        next_step = failed_delivery.sending_step(db, invoice)
    if not next_step:
        # Kein aktiver Workflow-Schritt
        allowed_actions.current_step_description = "Kein aktiver Workflow-Schritt vorhanden"
        allowed_actions.permission_reason = "Alle Workflow-Schritte sind abgeschlossen oder kein Workflow initialisiert"
    else:
        # Es gibt einen aktiven Schritt - prüfe Berechtigungen
        allowed_actions.current_step_description = next_step.description
        allowed_actions.current_step_action = action_label(next_step, invoice)
        if next_step.step_id in {'MARK_AS_PAID', 'PAID'}:
            payable = balance(db, invoice)
            if payable.tracked and not payable.outstanding:
                allowed_actions.current_step_description = 'Die Rechnung hat keinen offenen Zahlbetrag.'
                allowed_actions.current_step_action = 'Rechnung abschließen'
        if distribution.is_scoped_step(invoice, next_step):
            leadership = next_step.step_id == 'LEAD_APPROVAL'
            approved = sum((a.lead_approved_by if leadership else a.approved_by) is not None for a in invoice.budget_allocations)
            allowed_actions.current_step_description += f' ({approved}/{len(invoice.budget_allocations)} Budgets freigegeben)'
            allowed_actions.current_step_action = 'Zuständige Budgetanteile freigeben'

        # Verwende ActionValidationUtils für die Berechtigungsprüfung


        validator = ActionValidationUtils(
            db=db,
            user_id=user_id,
            invoice=invoice,
            workflow_step=next_step,
            treasurer=is_treasurer, roles=roles_for(token_data)

        )

        # Prüfe ob der User die Aktion ausführen darf
        is_authorized, permission_message = validator.validate_step_permissions()

        if ((next_step.auth_rules or {}).get('review') or {}).get('clarification'):
            pending_question = question(next_step)
            if pending_question:
                if user_id == invoice.creator_id:
                    allowed_actions.review_message = 'reply'
                elif user_id == pending_question['actor']:
                    allowed_actions.review_message = 'withdraw'
            elif is_authorized and invoice.creator_id and user_id != invoice.creator_id:
                allowed_actions.review_message = 'ask'
        allowed_actions.action = is_authorized
        allowed_actions.permission_reason = permission_message

        from core.payment_detection import collection_step
        allowed_actions.informational = collection_step(invoice, next_step)
        from core.budget_monitoring import board_task
        if board_task(db, invoice, next_step):
            allowed_actions.informational = False
            allowed_actions.current_step_description = f'Budget gesperrt · zusätzliche Freigabe durch {board_name(db, invoice.budget)} erforderlich'
        allowed_actions.decline = not collection_step(invoice, next_step) and validator.validate_step_permissions(approving=False)[0]

    # 2. Prüfe Treasurer-Berechtigung für "als bezahlt markieren"
    # Erstelle einen temporären Validator nur für die Treasurer-Prüfung
    temp_validator = ActionValidationUtils(
        db=db,
        user_id=user_id,
        invoice=invoice,
        workflow_step=next_step if next_step else None,  # Kann None sein
        treasurer=is_treasurer, roles=roles_for(token_data)
    )

    allowed_actions.paid = invoice.is_outgoing and temp_validator.is_treasurer() and payment_permission(db, invoice, user_id)[0]
    pending_mail = db.query(MailOutbox.purpose, MailOutbox.state).filter(
        MailOutbox.invoice_id == invoice.id, MailOutbox.state.notin_(["sent", "cancelled"])
    ).first()
    if pending_mail:
        if next_step and next_step.step_id == 'REMINDER_2_SENT' and pending_mail.purpose == 'REMINDER_1_SENT':
            allowed_actions.reminder_wait = 'delivery' if pending_mail.state in {'queued', 'sending'} else 'outbox'
        allowed_actions.action = allowed_actions.decline = allowed_actions.paid = False
        allowed_actions.permission_reason = "Der Versand ist noch nicht bestätigt. Bitte den Postausgang prüfen."
    if next_step and next_step.step_id in REMINDERS | {'DUNNING'}:
        try:
            reminder_balance(db, invoice)
        except HTTPException as exc:
            allowed_actions.action = False
            allowed_actions.permission_reason = exc.detail
            if next_step.step_id in REMINDERS:
                allowed_actions.reminder_wait = allowed_actions.reminder_wait or 'hold'
                if not (invoice.return_review or {}).get('pending'):
                    from core.invoice_balance import reminder_date
                    allowed_actions.reminder_available_from = reminder_pause_until(invoice)
                    try:
                        date = reminder_date(db, invoice)
                        if date and (not allowed_actions.reminder_available_from or date > allowed_actions.reminder_available_from):
                            allowed_actions.reminder_available_from = date
                    except HTTPException:
                        pass

    # 3. Zusätzliche Prüfungen für spezielle Fälle
    # Rechnung ist bereits bezahlt - keine weiteren Aktionen möglich
    if invoice.status in {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
                          InvoiceStatus.OUT_PROCESS_CLOSED}:
        allowed_actions.action = False
        allowed_actions.decline = False
        allowed_actions.paid = False
        allowed_actions.permission_reason = "Rechnung ist bereits bezahlt"

    # Rechnung ist archiviert - keine Aktionen möglich
    if invoice.is_archived:
        allowed_actions.action = False
        allowed_actions.decline = False
        allowed_actions.paid = False
        if not allowed_actions.paid:
            allowed_actions.permission_reason = "Rechnung ist archiviert"

    if invoice.is_outgoing:
        from core.outgoing_cancellation import options
        from core.outgoing_dispatch import can_return_to_draft
        for key, value in options(db, invoice, user_id).items():
            setattr(allowed_actions, key, value)
        allowed_actions.return_to_draft = can_return_to_draft(db, invoice, user_id, is_treasurer)
        allowed_actions.decline = allowed_actions.cancel
        if issue:
            allowed_actions.paid = allowed_actions.cancel = allowed_actions.decline = False
            allowed_actions.return_to_draft = allowed_actions.cancellation_available = False
            allowed_actions.current_step_action = failed_delivery.LABEL
            allowed_actions.current_step_description = issue['reason']
    else:
        from core.customer_refunds import reference
        from core.self_billing import delivery
        if reference(invoice) and delivery(invoice):
            allowed_actions.decline = False
        if is_treasurer and allowed_actions.action and next_step and next_step.step_id in {'MARK_AS_PAID', 'PAID'}:
            from core.payment_detection import restored_transfer
            from core.payment_discount import payment_options
            allowed_actions.transfer_restored = restored_transfer(db, invoice) is not None
            allowed_actions.discount_options = payment_options(invoice, payable)
    if invoice.bank_review:
        allowed_actions.decline = allowed_actions.paid = False
        if next_step and next_step.step_id in {'MARK_AS_PAID', 'PAID'}:
            allowed_actions.action = False
    if next_step and (is_treasurer or allowed_actions.action):
        allowed_actions.payment_method_target = payment_method_target(db, invoice, payable)
    return allowed_actions


def payment_method_target(db, invoice, payable=None):
    """Only change the payment instruction, never evidence of a past payment."""
    from core.customer_refunds import reference
    from core.payment_detection import invoice_has_discount
    if (invoice.is_outgoing or invoice.is_self_billed or invoice.is_supplier_credit or reference(invoice)
            or invoice.is_archived or invoice.is_paid or not invoice.budget_id
            or invoice.status in {InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED}
            or invoice.bank_review or invoice.return_review or invoice.direct_debit_blocked_at
            or invoice.payment_date or invoice.cash_paid_amount is not None):
        return None
    if invoice.payment_method == 'transfer' and invoice_has_discount(invoice):
        return None
    value = payable or balance(db, invoice)
    if value.tracked or value.outstanding <= 0:
        return None
    return 'transfer' if invoice.payment_method == 'direct_debit' else 'direct_debit'


@router.put('/invoice/{invoice_id}/payment-method', dependencies=[Depends(require_permission('invoice.write'))])
def change_payment_method(command: PaymentMethodChange, request: Request,
                          invoice: InvoiceModel = Depends(get_accessible_invoice),
                          db: Session = Depends(get_db), token: dict = Depends(valid_access_token)):
    # get_accessible_invoice locks the parent and refreshes the caller's roles on writes.
    check_revision(invoice, request.headers.get('if-match'))
    actor = UserModel.get_internal_id_by_keycloak_id(db, token['sub'])
    treasury = 'treasurer' in roles_for(token)
    actions = check_action_required(db, token, invoice, treasury)
    if not treasury and not actions.action:
        raise HTTPException(403, 'Nur die Kasse oder die zuständige Bearbeitung darf die Zahlungsart ändern.')
    if command.payment_method != actions.payment_method_target:
        raise HTTPException(409, 'Diese Zahlungsart ist für die Rechnung nicht verfügbar. Bitte den Vorgang neu laden.')
    invoice.payment_method = command.payment_method
    if invoice.process_version and invoice.process_version.document.get('conditional_fields'):
        from core.incoming_policy import validate_intake
        validate_intake(db, invoice)
    comment = ('Von Lastschrift auf Überweisung geändert.' if command.payment_method == 'transfer'
               else 'Von Überweisung auf Lastschrift geändert.')
    record_invoice_change(db, invoice, actor, 'payment.method_changed', comment=comment)
    db.commit()
    return {'version': invoice.version, 'payment_method': invoice.payment_method}


@router.post('/invoice/{invoice_id}/return-to-draft', dependencies=[Depends(require_permission('invoice.write'))])
def return_to_draft(command: ReturnToDraftRequest, db: Session = Depends(get_db),
                    token_data: dict = Depends(valid_access_token),
                    invoice: InvoiceModel = Depends(get_accessible_invoice)):
    from core.outgoing_dispatch import return_to_draft as reset
    actor = UserModel.get_internal_id_by_keycloak_id(db, token_data['sub'])
    reset(db, invoice, actor, 'treasurer' in roles_for(token_data), command)
    db.commit()
    return {'version': invoice.version, 'status': invoice.status}


@router.get("/invoice/{invoice_id}/current-action", response_model=str)
def get_current_action(
    invoice_id: InvoiceId,
    db: Session = Depends(get_db),
    accessible_invoice_check: InvoiceModel = Depends(get_accessible_invoice)
):
    from core.payment_detection import block_pending, collection_step
    if failed_delivery.pending(accessible_invoice_check):
        return failed_delivery.LABEL
    if block_pending(accessible_invoice_check):
        return 'Lastschrift blockieren'
    result_row = current_step(db, invoice_id)

    current_action_text = None
    if result_row:
        from core.budget_monitoring import board_task
        if board_task(db, accessible_invoice_check, result_row):
            return f'Budget gesperrt · Freigabe durch {board_name(db, accessible_invoice_check.budget)} erforderlich'
        current_action_text = ('Automatischer Einzug – keine Überweisung tätigen' if collection_step(accessible_invoice_check, result_row)
                               else action_label(result_row, accessible_invoice_check))

    if current_action_text is None or not current_action_text.strip():
        return ""
    return current_action_text

@router.get("/invoice/{invoice_id}", response_model=List[WorkflowOut])
def get_workflows_for_invoice(
    invoice_id: InvoiceId,
    db: Session = Depends(get_db),
    accessible_invoice_check: InvoiceModel = Depends(get_accessible_invoice)
):
    workflows = db.query(WorkflowModel).filter_by(invoice_id=invoice_id).order_by(WorkflowModel.step_position).all() #
    if not workflows:
        return []
    else:
        from core.workflow_comments import comments_for_steps
        comments = comments_for_steps(db, accessible_invoice_check, workflows)
        active = current(workflows)
        if active and active.step_id.startswith('REVIEW_'):
            first = next(i for i, s in enumerate(workflows) if not s.completed)
            workflows.remove(active)
            workflows.insert(first, active)
        for index, workflow in enumerate(workflows, 1):
            workflow.execution_order = index
            workflow.temporary_review_access = bool(getattr(accessible_invoice_check, 'temporary_review_access', False))
            rules = (workflow.auth_rules or {}).get('review') or {}
            workflow.review_checklist = rules.get('checklist', [])
            workflow.review_comment_required = rules.get('comment_required', False)
            workflow.review_clarification = rules.get('clarification', False)
            workflow.review_exchange = (workflow.review_evidence or {}).get('exchange', [])
            workflow.completed_by_name = UserModel.get_user_pretty_format(db, workflow.completed_by) if workflow.completed_by else None
            if workflow.step_id == 'MARK_AS_PAID' and workflow.completed and workflow.completed_at:
                from models.audit import AuditEvent
                statement = db.query(AuditEvent.id).filter_by(
                    entity_type='invoice', entity_id=str(invoice_id), action='invoice.balance_settled',
                    actor_id=None).filter(AuditEvent.created_at >= workflow.completed_at,
                                          AuditEvent.data['action_comment'].as_string() == 'Kontoauszug').first()
                if statement:
                    workflow.statement_closure = True
                    person = workflow.completed_by_name
                    workflow.completed_by_name = 'System · Kontoauszug' + (f' (bestätigt von {person})' if person else '')
            workflow.comments = comments.get((workflow.step_id, workflow.step_position), [])

    from processes.store import responsible_label
    result = []
    for workflow in workflows:
        row = WorkflowOut.model_validate(workflow)
        if ((workflow.auth_rules or {}).get('review') or {}).get('assigned'):
            row.responsible = responsible_label(db, workflow.auth_rules)
        result.append(row)
    return result


@router.post('/invoice/{invoice_id}/review-message')
def review_message(command: ReviewMessage, db: Session = Depends(get_db),
                   token: dict = Depends(valid_access_token), invoice: InvoiceModel = Depends(get_reviewable_invoice)):
    require_open(invoice)
    require_delivery_settled(db, invoice)
    check_revision(invoice, str(command.expected_invoice_version))
    from processes.store import invoice_version
    invoice_version(db, invoice)
    step = current_step(db, invoice.id)
    if not step or step.step_position != command.expected_step_position or step.step_id != command.expected_step_id:
        raise HTTPException(409, 'Die aktuelle Prüfung hat sich geändert.')
    if not command.comment:
        raise HTTPException(422, 'Bitte die Rückfrage oder Antwort begründen.')
    actor = UserModel.get_internal_id_by_keycloak_id(db, token['sub'])
    actions = check_action_required(db, token, invoice, 'treasurer' in roles_for(token))
    if invoice.status == InvoiceStatus.OUT_DRAFT_CREATED or actions.review_message != command.kind:
        raise HTTPException(403, 'Diese Rückfrage ist für Sie nicht verfügbar.')
    history = (step.review_evidence or {}).get('exchange', [])
    if command.kind == 'ask' and len(history) >= 20:
        raise HTTPException(409, 'Es wurden bereits zehn Rückfragen gestellt.')
    entry = dict(kind=command.kind, actor=actor, text=command.comment, at=datetime.now(timezone.utc).isoformat())
    step.review_evidence = {'exchange': [*history, entry]}
    record_invoice_change(db, invoice, actor, 'review.' + command.kind, comment=command.comment, workflow_step=step)
    db.commit()
    return {'version': invoice.version}


@router.post("/invoice/{invoice_id}/execute", response_model=WorkflowSchema)
def process_next_step(
    command: ExecuteStepRequest,
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    invoice: InvoiceModel = Depends(get_reviewable_invoice) ,
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    require_open(invoice)
    require_delivery_settled(db, invoice)
    check_revision(invoice, str(command.expected_invoice_version))
    from api.invoices import lock_budgets
    lock_budgets(db, *distribution.amounts(invoice))
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"])

    next_step = current_step(db, invoice.id)

    if not next_step:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Alle Schritte sind bereits abgeschlossen oder kein Workflow initialisiert."
        )
    if (next_step.step_id != command.expected_step_id
            or next_step.step_position != command.expected_step_position):
        raise HTTPException(409, "Der Freigabeschritt wurde inzwischen geändert. Bitte die Rechnung neu laden.")
    if command.payment_date is not None and (
            not is_treasurer or next_step.step_id not in {'MARK_AS_PAID', 'PAID', 'PROCESS_CLOSED'}):
        raise HTTPException(422, 'Das Bezahldatum kann nur die Kasse beim Zahlungsabschluss setzen.')
    if command.discount_index is not None and (invoice.is_outgoing or next_step.step_id not in {'MARK_AS_PAID', 'PAID'}):
        raise HTTPException(422, 'Skonto kann nur bei der Zahlung einer Eingangsrechnung erfasst werden.')
    if command.mail is not None and next_step.step_id not in MAIL_STEPS:
        raise HTTPException(422, 'Mailtext ist nur bei einem Versandschritt zulässig.')
    if command.manual_delivery is not None and next_step.step_id not in MAIL_STEPS:
        raise HTTPException(422, 'Ein manueller Versand ist nur bei einem Versandschritt möglich.')
    if next_step.step_id in REMINDERS | {'DUNNING'}:
        reminder_balance(db, invoice)

    start = monotonic()
    step_id = next_step.step_id
    try:
        executor = WorkflowExecutor(
            db=db,
            workflow_step=next_step,
            invoice=invoice,
            current_user_id=user_id,
            WorkflowModel=WorkflowModel,
            is_treasurer=is_treasurer, roles=roles_for(token_data), mail_content=command.mail,
            manual_delivery=command.manual_delivery, payment_date=command.payment_date, discount_index=command.discount_index
        )
        executor.validate_action()
        require_cleared(db, token_data, invoice)
        record_evidence(next_step, command)
        if next_step.step_id in MAIL_STEPS and command.manual_delivery is None:
            # Recheck under the same lock as the outbox, even for default mail
            # content or an unchanged address from a previously opened dialog.
            reason = email_unavailable_reason(db, locked=True)
            if reason:
                raise HTTPException(409, reason)
        if next_step.step_id == 'SENT2CUSTOMER':
            from core.outgoing_dispatch import require_prepared
            require_prepared(invoice)
            update_recipient(invoice, command)
        now = datetime.now(timezone.utc)
        if distribution.is_scoped_step(invoice, next_step):
            leadership = next_step.step_id == 'LEAD_APPROVAL'
            rows = distribution.covered(db, invoice, user_id, leadership=leadership)
            if not rows:
                raise HTTPException(409, 'Ihre Budgetanteile wurden bereits freigegeben. Bitte neu laden.')
            if not leadership and not invoice.is_outgoing and next_step.step_id == 'BUDGET_APPROVAL':
                from workflows.treasury_review import prepare_budget_approval
                prepare_budget_approval(db, invoice, user_id, roles_for(token_data))
            for row in rows:
                if leadership:
                    row.lead_approved_by, row.lead_approved_at = user_id, now
                else:
                    row.approved_by, row.approved_at = user_id, now
            next_step.completed = all((a.lead_approved_by if leadership else a.approved_by) is not None for a in invoice.budget_allocations)
        else:
            next_step.completed = True
        if next_step.completed:
            next_step.completed_at, next_step.completed_by = now, user_id
            executor.execute_step_action()
            from processes.units import notify_units
            notify_units(db, invoice, next_step.step_id)

        record_invoice_change(db, invoice, user_id, "workflow." + next_step.step_id + ('.MANUAL' if command.manual_delivery else ''),
                              comment=command.comment, workflow_step=next_step, correction=executor.payment_discount)
        if invoice.bank_review:
            from core.bank_review import finish
            finish(db, invoice, token_data)
        on_commit(db, "workflow.step", step=step_id, state="completed" if next_step.completed else "partial",
                  duration_ms=elapsed(start))
        db.commit()
        db.refresh(next_step)
        if invoice in db.dirty:
            db.refresh(invoice)

    except HTTPException as e:
        db.rollback()
        emit("workflow.step", step=step_id, state="rejected", status=e.status_code, code="STEP_REJECTED")
        raise
    except ValueError as e:
        db.rollback()
        emit("workflow.step", step=step_id, state="rejected", code="INVALID_STEP_INPUT", exc=e)
        raise HTTPException(422, str(e)) from e
    except PermissionError as e:
        # Spezielle Behandlung für Berechtigungsfehler
        db.rollback()
        emit("workflow.step", step=step_id, state="denied", code="STEP_FORBIDDEN")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e)
        )
    except Exception as e:
        db.rollback()
        emit("workflow.step", step=step_id, state="failed", code="STEP_FAILED", exc=e, duration_ms=elapsed(start))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workflow konnte nicht vollständig ausgeführt werden."
        )

    return next_step
@router.post("/invoice/{invoice_id}/paid", status_code=status.HTTP_200_OK)
def mark_invoice_as_paid(
    request: Request,
    invoice: InvoiceModel = Depends(get_accessible_invoice),
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_role("treasurer")),
    command: PaymentRequest | None = Body(default=None),
):
    require_open(invoice)
    check_revision(invoice, request.headers.get("if-match"))
    result = apply_payment(db, invoice, token_data, is_treasurer, command)
    db.commit()
    return result


def apply_payment(db, invoice, token_data, is_treasurer, command):
    require_open(invoice)
    from api.invoices import lock_budgets
    lock_budgets(db, *distribution.amounts(invoice))
    require_delivery_settled(db, invoice)
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"]) #
    if invoice.is_archived or invoice.status == InvoiceStatus.PAID:
        raise HTTPException(409, "Rechnung ist bereits abgeschlossen.")
    if is_treasurer:
        allowed, reason = payment_permission(db, invoice, user_id)
        if not allowed:
            raise HTTPException(409, reason)
        require_cleared(db, token_data, invoice)

        max_position = db.query(func.max(WorkflowModel.step_position))\
                        .filter_by(invoice_id=invoice.id).scalar() or 0

        declined_step = WorkflowModel( #
            invoice_id=invoice.id,
            step_id="PAID",
            step_position=max_position + 1,
            description="Rechnung wurde bezahlt",
            responsible="SYSTEM",
            action="",
            completed=True,
            completed_by=user_id,
            completed_at=datetime.now(timezone.utc),
        )
        db.add(declined_step)

        discount = finalize_legacy_payment(db, invoice, user_id, command.payment_date if command else None,
                                           command.discount_index if command else None)
        invoice.status = InvoiceStatus.PAID #
        invoice.is_archived = True #
     ##   if invoice.is_outgoing == True:
    ##       add_to_outgoing_amount(db, invoice.budget_id, invoice.amount)
      ##  db.add(invoice)
        try:
            from workflows.escalation import Escalation  # Import hier, um zirkuläre Imports zu vermeiden
            escalation = Escalation(
                db=db,
                invoice=invoice,
                user_id=user_id,
                escalation_type="payment_completed"  # Typ ist hier nicht so wichtig, da wir eine spezifische Methode aufrufen
            )
            escalation.notifyAllUsersPaid()
        except Exception as e:
            raise RuntimeError("Benachrichtigung konnte nicht vorgemerkt werden.") from e
        record_invoice_change(db, invoice, user_id, "workflow.paid", comment=command.comment if command else None,
                              workflow_step=declined_step, correction=discount)
        return {"message": "Zahlung erfasst. Der bisherige Freigabeverlauf bleibt erhalten."}
    else:
        emit("workflow.step", step="PAID", state="denied", code="STEP_FORBIDDEN")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            )


@router.post("/invoice/{invoice_id}/decline", status_code=status.HTTP_200_OK)
def decline_workflow(
    request: Request,
    invoice: InvoiceModel = Depends(get_reviewable_invoice),
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
    is_treasurer: bool = Depends(has_role("treasurer")),
    command: ActionCommentRequest | None = Body(default=None),
):
    if invoice.is_outgoing:
        raise HTTPException(409, 'Bitte den Abbruch einer Ausgangsrechnung im Abbruchdialog begründen und bestätigen.')
    from core.customer_refunds import reference
    from core.self_billing import delivery
    if reference(invoice) and delivery(invoice):
        raise HTTPException(409, 'Der Korrekturbeleg ist bereits zum Versand erfasst. Bitte die Rückzahlung im Vorgang bearbeiten.')
    if invoice.cash_paid_amount is not None and (balance(db, invoice).paid or balance(db, invoice).offset_in):
        raise HTTPException(409, 'Für diese Rechnung sind Zahlungen oder Verrechnungen erfasst. Bitte den Ausgleich fachlich klären.')
    require_open(invoice)
    check_revision(invoice, request.headers.get("if-match"))
    require_delivery_settled(db, invoice)
    user_id = UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"]) #
    if invoice.is_archived or invoice.status in {InvoiceStatus.REJECTED, InvoiceStatus.PAID}:
        raise HTTPException(409, "Rechnung ist bereits abgeschlossen.")
    step = current_step(db, invoice.id)
    if not step:
        raise HTTPException(409, "Kein offener Workflow-Schritt.")
    allowed, reason = ActionValidationUtils(db=db, user_id=user_id, invoice=invoice,
        workflow_step=step, treasurer=is_treasurer, roles=roles_for(token_data)).validate_step_permissions(approving=False)
    if not allowed:
        raise HTTPException(403, "Keine Berechtigung für diesen Workflow-Schritt.")
    from core.payment_detection import collection_step
    if collection_step(invoice, step):
        raise HTTPException(409, 'Die Rechnung ist bereits freigegeben. Einen ausgebliebenen Einzug bitte fachlich klären.')
    user_string = UserModel.get_user_pretty_format(db, user_id=user_id)


    max_position = db.query(func.max(WorkflowModel.step_position))\
                     .filter_by(invoice_id=invoice.id).scalar() or 0

    declined_step = WorkflowModel( #
        invoice_id=invoice.id,
        step_id="DECLINED",
        step_position=max_position + 1,
        description="Rechnung wurde abgelehnt",
        responsible=user_string,
        action="",
        completed=True,
        completed_by=user_id,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(declined_step)

    invoice.status = InvoiceStatus.REJECTED #
    invoice.is_archived = True #
    db.add(invoice)
    from core.budget_distribution import release
    release(db, invoice)
    try:
        from workflows.escalation import Escalation
        escalation = Escalation(
            db=db,
            invoice=invoice,
            user_id=user_id,
            escalation_type="invoice_declined"  #
        )
        escalation.notifyAllUsersDeclined()
    except Exception as e:
        raise RuntimeError("Benachrichtigung konnte nicht vorgemerkt werden.") from e
    record_invoice_change(db, invoice, user_id, "workflow.declined", comment=command.comment if command else None, workflow_step=declined_step)
    db.commit()

    return {"message": "Rechnung abgelehnt. Der bisherige Freigabeverlauf bleibt erhalten."}


@router.post('/invoice/{invoice_id}/direct-debit-blocked')
def confirm_direct_debit_block(request: Request, invoice: InvoiceModel = Depends(get_accessible_invoice),
                              db: Session = Depends(get_db), token: dict = Depends(valid_access_token)):
    if 'treasurer' not in roles_for(token):
        raise HTTPException(403, 'Nur die Kasse darf die Lastschriftsperre bestätigen.')
    check_revision(invoice, request.headers.get('if-match'))
    from core.payment_detection import block_pending
    if not block_pending(invoice):
        raise HTTPException(409, 'Für diese Rechnung ist keine Lastschriftsperre offen.')
    invoice.direct_debit_blocked_at = datetime.now(timezone.utc)
    actor = UserModel.get_internal_id_by_keycloak_id(db, token['sub'])
    record_invoice_change(db, invoice, actor, 'workflow.direct_debit_blocked')
    db.commit()
    return {'message': 'Die extern veranlasste Lastschriftsperre wurde dokumentiert.'}
