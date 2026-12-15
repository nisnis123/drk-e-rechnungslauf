from sqlalchemy.orm import Session
from core.operations import emit

# Modelle importieren (Pfade ggf. an deine Projektstruktur anpassen)
from models.workflows import Workflows as WorkflowModel
from models.invoice import Invoice as InvoiceModel, InvoiceStatus
from models.user import User as UserModel # Falls Benutzerinfos für Aktionen benötigt werden
from .escalation import Escalation 
from .mail import Mail
from .action_validaton_utils import ActionValidationUtils
class WorkflowExecutor:
    def __init__(self, db: Session,  workflow_step: WorkflowModel, invoice: InvoiceModel, current_user_id: int, is_treasurer: bool , WorkflowModel=WorkflowModel, roles=None, mail_content=None, manual_delivery=None, payment_date=None):
        self.db = db
        self.workflow_step = workflow_step  # Der gerade abgeschlossene Schritt
        self.invoice = invoice            # Die zugehörige Rechnung
        self.current_user_id = current_user_id    # Der Benutzer, der den Schritt ausgeführt hat
        self.executed_action_details = {"step_id": self.workflow_step.step_id, "messages": []}
        self.WorkflowModel = WorkflowModel  # Referenz auf das Workflow-Modell, falls benötigt
        self.is_treasurer = is_treasurer
        self.roles = roles
        self.mail_content = mail_content
        self.manual_delivery = manual_delivery
        self.payment_date = payment_date
    def validate_action(self):
        """
        Validiert, ob der aktuelle Benutzer berechtigt ist, diesen Workflow-Schritt auszuführen.
        Wirft eine Exception, wenn keine Berechtigung vorliegt.
        """
        
        # Erstelle Validierungs-Utils Instanz
        validator = ActionValidationUtils(
            db=self.db,
            user_id=self.current_user_id,
            invoice=self.invoice,
            workflow_step=self.workflow_step,
            treasurer=self.is_treasurer, roles=self.roles
        )
        
        # Führe Berechtigungsprüfung durch
        is_authorized, message = validator.validate_step_permissions()
        
        if not is_authorized:
            # Werfe eine spezifische Exception für fehlende Berechtigungen
            raise PermissionError(f"Keine Berechtigung für Workflow-Schritt '{self.workflow_step.step_id}': {message}")

    def _log_action(self, message: str):
        self.executed_action_details["messages"].append(message)

    def execute_step_action(self) -> dict:
        """
        Führt die definierte Aktion für den aktuellen Workflow-Schritt aus.
        Gibt ein Dictionary mit Details zur Ausführung zurück.
        """
        step_id = self.workflow_step.step_id
        if step_id.startswith('REVIEW_'):
            self._log_action('Zusätzliche manuelle Prüfung bestätigt.')
            return {**self.executed_action_details, 'status': 'success'}
        self._log_action(f"Aktion für step_id '{step_id}' wird gestartet.")

        action_method_name = f"_action_{step_id.lower().replace('-', '_')}" # Striche ersetzen für Methodennamen
        action_method = getattr(self, action_method_name, self._action_not_implemented)
        
        try:
            action_method()
            self.executed_action_details["status"] = "success"
            self._notify_previous_users()
        except Exception:
            self.executed_action_details["status"] = "error"
            # Je nach Fehlerbehandlung hier ggf. Exception weiterwerfen, um DB-Rollback auszulösen
            raise # Wichtig, damit der aufrufende Code den Fehler bemerkt und ggf. rollbackt

        return self.executed_action_details

    def _action_budget_approval(self):
        from workflows.treasury_review import prepare_budget_approval
        prepare_budget_approval(self.db, self.invoice, self.current_user_id, self.roles or set())
        self.invoice.status = InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER
        from processes.thresholds import invoice_amounts
        information_from, approval_above = invoice_amounts(self.db, self.invoice)
        if self.invoice.treasury_review_required or (self.invoice.currency == 'EUR' and self.invoice.amount >= information_from):
            from workflows.notifications import notify_leadership
            notify_leadership(self.db, self.invoice, approval=self.invoice.treasury_review_required or self.invoice.amount > approval_above,
                              actor_id=self.current_user_id)

    def _action_lead_approval(self):
        self._log_action('Freigabe der übergeordneten Leitung dokumentiert.')

    def _action_budget_allocation_approval(self):
        self._log_action('Alle betroffenen Budgets haben ihre Anteile freigegeben.')
        if self.invoice.is_outgoing:
            self.invoice.status = InvoiceStatus.OUT_AWAITING_APPROVAL

    def _action_foreign_review(self):
        self._log_action('Erstprüfung der Fremdwährungsrechnung dokumentiert. Eine andere Person übernimmt den Versand.')

    def _action_not_implemented(self):
        raise ValueError("Unbekannter Workflow-Schritt. Ausführung abgebrochen.")

    # These are explicit manual confirmations; unknown step IDs fail closed.
    def _action_send2check(self):
        self.invoice.status = InvoiceStatus.CHECKED

    _action_send2check51 = _action_send2check
    _action_send2check1000 = _action_send2check

    def _action_invoice_ok(self):
        self.invoice.status = InvoiceStatus.CONFIRMED_BY_BUDGET_OWNER

    def _action_dunning(self):
        self.invoice.status = InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE

    # --- Platzhalter-Methoden für Aktionen basierend auf step_id ---
    # Diese Methoden werden später mit der eigentlichen Logik (z.B. E-Mail-Versand) gefüllt.
    def _action_invoice_ok_notify(self):
        """
        Aktion für INVOICE_OK_NOTIFY - Informiert das nächsthöhere Wahlamt über die Rechnung.
        Wird für Rechnungen zwischen 500-1000€ (nicht voted) und über 1000€ (voted) verwendet.
        """
        self._log_action(f"Nächsthöheres Wahlamt wird über Rechnung informiert. Verantwortlich: {self.workflow_step.responsible}.")
        
        # Erstelle Escalation-Instanz mit passendem Typ basierend auf Rechnungsbetrag
        if self.invoice.amount > 1000:
            escalation_type = "invoice_over_1000_voted"
        else:
            escalation_type = "invoice_500_to_1000"
        
        escalation = Escalation(
            db=self.db, 
            invoice=self.invoice, 
            user_id=self.current_user_id, 
            escalation_type=escalation_type
        )
        
        # Rufe die bestehende Methode auf
        escalation.notfiyNextVotedDepartment()
    def _action_assigned(self):
        self._log_action(f"Budget wurde zugewiesen. Verantwortlich: {self.workflow_step.responsible}.")
        # Zukünftig: E-Mail an Budgetverantwortlichen.
    def _action_checked(self):
        self._log_action(f"Von Budgetverantwortlichen geprüft. Nächste Aktion: '{self.workflow_step.action}'.")
        # Zukünftig: E-Mail an Kassierer.

    def _action_send2pay(self):
        self._log_action(f"Zur Bezahlung an Kassier geschickt. Nächste Aktion: '{self.workflow_step.action}'.")

    def _action_paid(self):
        from core.invoice_balance import finalize_legacy_payment
        finalize_legacy_payment(self.db, self.invoice, self.current_user_id, self.payment_date)
        self._log_action("Vom Kassier bezahlt. Rechnung wird als BEZAHLT markiert.")
        self.invoice.status = InvoiceStatus.PAID
        self.invoice.is_archived = True
        self.db.add(self.invoice) # Stellt sicher, dass Änderungen an der Rechnung für den Commit vorgemerkt sind

    def _action_confirmed_by_budget_owner(self):
        self._log_action(f"Von Budgetverantwortlichen bestätigt. Nächste Aktion: '{self.workflow_step.action}'.")

    def _action_info_sent_and_ready_for_payment(self):
        self._log_action(f"Info versendet, Rechnung zur Zahlung freigegeben. Nächste Aktion: '{self.workflow_step.action}'.")

    def _action_checked_by_budget_owner(self): # Für MORE1000_APPROVED
        self._log_action(f"Rechnung >1000€ von Budgetverantwortlichen geprüft. Nächste Aktion: '{self.workflow_step.action}'.")
    def _action_checked_by_budget_owner2gl(self):
        self._log_action(f"Benachrichtige Gemeinschaftsleiter, dass sein Apprloval benötigt wird: '{self.workflow_step.action}'.")
        escalation = Escalation(
                    db=self.db, 
                    invoice=self.invoice, 
                    user_id=self.current_user_id, 
                    escalation_type="notify_gl"
                )
        escalation.notfiyNextVotedDepartment()
    def _action_pending_gl_approval(self):
        self._log_action(f"Wartet auf Genehmigung durch Gemeinschaftsleitung. Nächste Aktion: '{self.workflow_step.action}'.")
        escalation = Escalation(
                    db=self.db, 
                    invoice=self.invoice, 
                    user_id=self.current_user_id, 
                    escalation_type="invoice_over_1000"
                )
        escalation.notifyBoard()
    def _action_approved_by_gl_info_sent(self):
        self._log_action(f"Von Gemeinschaftsleitung genehmigt, Info versendet. Nächste Aktion: '{self.workflow_step.action}'.")

        
    def _action_mark_as_paid(self):
        from core.invoice_balance import finalize_legacy_payment
        finalize_legacy_payment(self.db, self.invoice, self.current_user_id, self.payment_date)
        self._log_action(f"Rechnung wird von Kassier bezahlt '{self.workflow_step.action}'.")
        # Rechnung als bezahlt markieren
        self.invoice.status = InvoiceStatus.PAID
        self.invoice.is_archived = True
        self.db.add(self.invoice)
    
        # Benachrichtige alle involvierten Benutzer
        Escalation(
            db=self.db, 
            invoice=self.invoice, 
            user_id=self.current_user_id, 
            escalation_type="payment_completed"
        ).notifyAllUsersPaid()
        
    # Für OUTGOING_INVOICE
    def _action_pendig(self): # Aus deinem Template, evtl. PENDING gemeint?
        self.invoice.status = InvoiceStatus.OUT_AWAITING_APPROVAL
        self._log_action(f"Ausgangsrechnung '{self.workflow_step.step_id}': Wartet auf Bestätigung. Nächste Aktion: '{self.workflow_step.action}'.")

    def _action_created(self):
        self._log_action(f"Ausgangsrechnung '{self.workflow_step.step_id}': Rechnung freigegeben, PDF generiert. Nächste Aktion: '{self.workflow_step.action}'.")

    def _send_customer(self):
        if self.manual_delivery:
            from core.outgoing_dispatch import delivery_evidence
            delivery_evidence(self.invoice, self.workflow_step.step_id, self.current_user_id,
                self.manual_delivery.method, self.manual_delivery.note.strip(),
                self.manual_delivery.content.model_dump() if self.manual_delivery.content else None)
            self._log_action('Anderweitigen Versand der geprüften Unterlagen dokumentiert.')
            return
        self.send_customer_email()

    def send_customer_email(self, *, purpose=None):
        from workflows.customer_mail import default_content
        user = self.db.get(UserModel, self.current_user_id)
        if not user:
            raise ValueError('Das Benutzerprofil für den Rechnungsversand fehlt.')
        from core.invoice_balance import REMINDERS, reminder_balance
        amounts = reminder_balance(self.db, self.invoice) if self.workflow_step.step_id in REMINDERS else None
        content = default_content(self.invoice, self.workflow_step.step_id, amounts=amounts)
        return self._send_invoice_email(executing_user=user, subject=content['subject'], mail_body=content['body'], purpose=purpose)

    def _action_sent2customer(self):
        self._send_customer()
        self.invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT if self.manual_delivery else InvoiceStatus.OUT_APPROVED_READY_TO_SEND
        from workflows.approval_policy import modern
        from processes.thresholds import invoice_amounts
        if (modern(self.db, self.invoice) and self.invoice.process_branch != 'OUTGOING_TREASURY'
                and self.invoice.currency == 'EUR' and self.invoice.amount >= invoice_amounts(self.db, self.invoice)[0]):
            from workflows.notifications import notify_leadership, leadership_unit
            if self.invoice.process_branch != 'OUTGOING_ELECTED' or leadership_unit(self.invoice):
                notify_leadership(self.db, self.invoice, actor_id=self.current_user_id)

    def _action_reminder_1_sent(self):
        self._send_customer()
        if self.manual_delivery:
            self.invoice.status = InvoiceStatus.OUT_PAYMENT_REMINDER_1_SENT

    def _action_reminder_2_sent(self):
        self._send_customer()
        if self.manual_delivery:
            self.invoice.status = InvoiceStatus.OUT_PAYMENT_REMINDER_2_SENT

    def _action_out_collection_process_active(self):
        self._log_action(f"Ausgangsrechnung '{self.workflow_step.step_id}': Mahnverfahren eingeleitet. Nächste Aktion: '{self.workflow_step.action}'.")

    def _action_process_closed(self):
        from core.invoice_balance import finalize_legacy_payment
        finalize_legacy_payment(self.db, self.invoice, self.current_user_id, self.payment_date)
        self._log_action(f"Ausgangsrechnung '{self.workflow_step.step_id}': Rechnungsausgangsprozess abgeschlossen.")
        self.invoice.status = InvoiceStatus.OUT_PROCESS_CLOSED
        self.invoice.is_archived = True
        self.db.add(self.invoice)

    def _notify_previous_users(self):
        """
        Informiert bisherige Bearbeiter über den abgeschlossenen Schritt.
        """
        # Completion / rejection has its own notification and replaces progress updates.
        from workflows.notification_dispatch import CLOSED
        if self.invoice.status in CLOSED:
            return
        self._log_action("Starte Benachrichtigung an vorherige Bearbeiter.")

        # 1. Finde alle bereits abgeschlossenen Schritte für diese Rechnung (unverändert)
        previous_completed_steps = self.db.query(self.WorkflowModel).filter(
            self.WorkflowModel.invoice_id == self.invoice.id,
            self.WorkflowModel.completed == True,
            self.WorkflowModel.step_id != self.workflow_step.step_id
        ).all()

        if not previous_completed_steps:
            emit("notification.selection", state="skipped", count=0, code="NO_COMPLETED_STEP")
            return

        # 2. Sammle die einzigartigen User-IDs der Bearbeiter (unverändert)
        previous_user_ids = {step.completed_by for step in previous_completed_steps if step.completed_by}

        if not previous_user_ids:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return
        
        # 3. Hole die E-Mail-Adressen zu den User-IDs (unverändert)
        recipients = self.db.query(UserModel.email).filter(UserModel.id.in_(previous_user_ids)).all()
        email_list = [email for email, in recipients]

        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        # 4. Erstelle die Statusinformation.
        try:
            # Hole Informationen zum aktuellen Bearbeiter
            current_user_info = self.db.query(UserModel).filter(UserModel.id == self.current_user_id).first()
            current_user_name = current_user_info.full_name if current_user_info else f"Benutzer-ID {self.current_user_id}"

            subject = f"Rechnung bearbeitet: {self.invoice.invoice_number}"
            text_body = f"Schritt abgeschlossen: {self.workflow_step.description}\nBearbeitet von: {current_user_name}"

            from workflows.notifications import internal_mail
            notification_mail = internal_mail(db=self.db, subject=subject, text_body=text_body, invoice=self.invoice,
                                              kind='status', actor_id=self.current_user_id)
            notification_mail.add_address('to', email_list)
            notification_mail.send()
        except Exception as e:
            raise RuntimeError("Benachrichtigung konnte nicht vorgemerkt werden.") from e

    def _send_invoice_email(self, executing_user: UserModel, subject: str, mail_body: str, *, purpose=None):
            """
            Private Hilfsmethode, die das existierende PDF aus dem file_blob holt
            und es mit einem gegebenen Betreff und Text an einen Benutzer sendet.
            Die zusätzliche Datei wird nur auf Wunsch angehängt.

            Args:
                executing_user: Das User-Objekt des ausführenden Benutzers.
                subject: Der Betreff der E-Mail.
                mail_body: Der Textinhalt der E-Mail.
            """

            from core.generated_invoices import require_validated_outgoing
            require_validated_outgoing(self.invoice, email=True)
            if self.mail_content:
                subject, mail_body = self.mail_content.subject, self.mail_content.body
            mail = Mail(db=self.db, invoice_id=self.invoice.id, purpose=purpose or self.workflow_step.step_id,
                        subject=subject, text_body=mail_body)
            mail.add_address('to', self.invoice.customer_email)
            from core.role_recipients import treasury_bcc
            from core.invoice_attachments import additional_file, attach_documents, document_parts, workflow_documents
            from core.outgoing_cancellation import require_intact
            documents = workflow_documents(self.db, self.invoice, self.workflow_step.step_id)
            for credit in documents[1:]:
                require_intact(credit, label='Teilgutschrift')
            extra = additional_file(self.invoice, self.mail_content.include_additional_file if self.mail_content else None)
            attach_documents(mail, documents, extra)
            if mail.purpose == 'SENT2CUSTOMER':
                kinds = list(document_parts(self.invoice)[:2 if extra else 1])
                self.invoice.dispatch_data = {**(self.invoice.dispatch_data or {}), 'queued_attachment_kinds': kinds}
            mail.send()
            from core.notification_policy import effective_interval
            if effective_interval(self.db, 'sent_copy') != 'never':
                from workflows.notifications import internal_mail
                copy = internal_mail(db=self.db, subject=subject,
                    text_body=f'Kundenversand: {subject}\nEmpfänger: {self.invoice.customer_email}',
                    invoice=self.invoice, kind='sent_copy', actor_id=executing_user.id)
                copy.source_mail_id = mail.outbox_id
                copy.add_address('to', treasury_bcc(self.db))
                copy.send()
            self._log_action("Geprüfte Rechnungsdokumente in der Versandwarteschlange vorgemerkt.")
            return mail.outbox_id
