# backend/workflows/escalation_handler.py

from sqlalchemy.orm import Session

# Importiere alle notwendigen Modelle
from models.invoice import Invoice as InvoiceModel
from models.user import User as UserModel
from models.organizational_unit import OrganizationalUnit as OrgUnitModel
from core.org_memberships import responsible_in, responsible_users as org_responsible_users
from models.budget import Budget as BudgetModel
from models.workflows import Workflows as WorkflowModel
from typing import Optional
from .notifications import internal_mail
from core.operations import emit


def _euro(amount):
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


class Escalation:
    """
    Diese Klasse handhabt Eskalationen für bestimmte Ereignisse im Workflow,
    z.B. Budgetüberschreitungen oder sehr hohe Rechnungsbeträge.
    """
    def __init__(self, db: Session, invoice: InvoiceModel, user_id: int, escalation_type: str, budget=None):
        """
        Initialisiert das Eskalationsobjekt.

        Args:
            db: Die aktive Datenbank-Session.
            invoice: Das SQLAlchemy-Objekt der betreffenden Rechnung.
            user_id: Die ID des Benutzers, der die Aktion ausgelöst hat.
            escalation_type: Der Grund für die Eskalation ('budget_overrun' oder 'invoice_over_5000').
        """
        self.db = db
        self.invoice = invoice
        self.user_id = user_id
        self.escalation_type = escalation_type
        self.budget = budget if budget is not None else invoice.budget
    def find_next_voted_department(self) -> Optional[OrgUnitModel]:
        """
        Private Hilfsmethode, die die Hierarchie nach oben durchläuft und die erste
        übergeordnete Organisationseinheit zurückgibt, bei der 'voted' True ist.
        """
        if not self.invoice.budget or not self.invoice.budget.org_unit:
            return None

        from core.org_memberships import responsibility_unit
        return responsibility_unit(self.db, self.invoice.budget.org_unit.parent, elected_only=True)

    def notfiyNextVotedDepartment(self):
        """
        Sucht die nächsthöhere, stimmberechtigte Abteilung und sendet eine E-Mail
        an die dort verantwortlichen Personen. Der Inhalt der Mail hängt vom Escalation-Typ ab.
        """

        # 1. Finde die nächste stimmberechtigte Abteilung mit der Hilfsmethode
        next_dept = self.find_next_voted_department()

        if not next_dept:
            emit("notification.selection", state="skipped", count=0, code="NO_PARENT_UNIT")
            return

        # 2. Finde alle als "responsible" markierten Benutzer für diese Abteilung
        responsible_users = org_responsible_users(self.db, next_dept.id)

        if not responsible_users:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return

        email_list = [user.email for user in responsible_users if user.email]
        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        if self.escalation_type in {'notify_gl', 'invoice_over_1000'}:
            approval = True
        elif self.escalation_type in {'invoice_over_1000_voted', 'invoice_500_to_1000'}:
            approval = False
        elif self.invoice.amount > 1000:
            approval = True
        elif self.invoice.amount > 500:
            approval = False
        else:
            return

        subject = ('Freigabe erforderlich: ' if approval else 'Zur Information: ') + f'Rechnung {self.invoice.invoice_number}'
        mail_body = ('Bitte prüfen und genehmigen Sie die Rechnung.' if approval else
                     'Die Rechnung wurde geprüft. Keine weitere Freigabe erforderlich.')

        mail = internal_mail(db=self.db, subject=subject, text_body=mail_body, invoice=self.invoice, kind='approval' if approval else 'leadership_info', actor_id=self.user_id)
        mail.add_address('to', email_list)
        mail.send()


    def notifyBoard(self):
        """
        Benachrichtigt die verantwortlichen Personen der obersten Organisationseinheit (Vorstand).
        """

        # 1. Finde die zugehörige Organisationseinheit über das Budget der Rechnung
        if not self.budget or not self.budget.org_unit:
            emit("notification.selection", state="skipped", count=0, code="NO_UNIT")
            return

        current_org_unit = self.budget.org_unit
        budget_name = self.budget.name

        # 2. Durchlaufe die Hierarchie nach oben bis zur Wurzel (Vorstand)
        board_org_unit = current_org_unit
        while board_org_unit.parent:
            board_org_unit = board_org_unit.parent

        # 3. Finde alle als "responsible" markierten Benutzer für die Vorstandsebene
        responsible_users = org_responsible_users(self.db, board_org_unit.id)

        if not responsible_users:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return

        email_list = [user.email for user in responsible_users if user.email]
        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        # 4. Erstelle und versende die E-Mail basierend auf dem Eskalationstyp
        subject = ""
        mail_body = ""

        if self.escalation_type == 'budget_overrun':
            remaining = self.budget.remaining_amount or 0
            total = self.budget.total_amount or 0

            subject = f"Budgetüberschreitung: {budget_name}"
            mail_body = (
                f"Das Budget „{budget_name}“ ist um {_euro(max(0, -remaining))} überschritten.\n"
                f"Budgetrahmen: {_euro(total)}.\n"
                "Bitte prüfen Sie die Budgetdeckung."
            )

        elif self.escalation_type == 'invoice_over_1000':
            subject = f"Rechnung freigegeben: {self.invoice.invoice_number}"
            mail_body = "Die Rechnung wurde durch die Leitung freigegeben und zur Zahlung weitergeleitet."

        else:
            emit("notification.selection", state="skipped", count=0, code="UNKNOWN_KIND")
            return

        mail = internal_mail(db=self.db, subject=subject, text_body=mail_body, invoice=self.invoice, kind='budget_overrun' if self.escalation_type == 'budget_overrun' else 'leadership_info', actor_id=self.user_id)
        mail.add_address('to', email_list)
        mail.send()
    def is_user_responsible_in_next_voted_department(self, user_id: int) -> bool:
            """
            Prüft, ob ein gegebener Benutzer in der nächsthöheren, stimmberechtigten
            Abteilung als 'responsible' eingetragen ist.

            Args:
                user_id: Die ID des zu prüfenden Benutzers.

            Returns:
                True, wenn der Benutzer verantwortlich ist, sonst False.
            """

            # 1. Finde die nächste stimmberechtigte Abteilung
            next_dept = self.find_next_voted_department()

            if not next_dept:
                return False

            # 2. Prüfe, ob eine UserOrgUnit-Verknüpfung für diesen User und diese Abteilung existiert,
            #    die als 'responsible' markiert ist.
            is_responsible = responsible_in(self.db, user_id, [next_dept.id])

            return is_responsible
    def notifyAllUsersPaid(self):
        """
        Benachrichtigt alle Benutzer, die im Workflow der Rechnung involviert waren,
        dass die Rechnung bezahlt wurde.
        """
        # The completion transaction records the outgoing digest recipients.
        if self.invoice.is_outgoing:
            return

        # 1. Finde alle abgeschlossenen Workflow-Schritte und sammle die beteiligten User
        completed_steps = self.db.query(WorkflowModel).filter(
            WorkflowModel.invoice_id == self.invoice.id,
            WorkflowModel.completed == True,
            WorkflowModel.completed_by != None
        ).all()

        if not completed_steps:
            emit("notification.selection", state="skipped", count=0, code="NO_COMPLETED_STEP")
            return

        # Sammle eindeutige User-IDs
        involved_user_ids = {step.completed_by for step in completed_steps if step.completed_by}

        if not involved_user_ids:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return

        # 2. Hole die E-Mail-Adressen der beteiligten Benutzer
        involved_users = self.db.query(UserModel).filter(UserModel.id.in_(involved_user_ids)).all()
        email_list = [user.email for user in involved_users if user.email]

        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        paying_user = self.db.get(UserModel, self.user_id)
        name = (' '.join(filter(None, (paying_user.first_name, paying_user.last_name))).strip()
                or paying_user.username) if paying_user else None
        subject = f"Zahlung bestätigt: {self.invoice.invoice_number}"
        mail_body = f"Die Zahlung wurde von {name} bestätigt." if name else "Die Zahlung wurde bestätigt."
        mail_body += " Der Vorgang ist abgeschlossen."

        mail = internal_mail(db=self.db, subject=subject, text_body=mail_body, invoice=self.invoice, kind='paid', actor_id=self.user_id)
        mail.add_address('to', email_list)
        mail.send()


    def notifyAllUsersDeclined(self):
        """
        Informiert bisherige Bearbeiter über die Ablehnung, außer der ablehnenden Person.
        """

        # The endpoint has already added the actor's completed DECLINED step.
        # Exclude the actor across all their earlier steps and roles as well.
        completed_steps = self.db.query(WorkflowModel).filter(
            WorkflowModel.invoice_id == self.invoice.id,
            WorkflowModel.completed == True,
            WorkflowModel.completed_by.isnot(None),
            WorkflowModel.completed_by != self.user_id,
        ).all()

        if not completed_steps:
            emit("notification.selection", state="skipped", count=0, code="NO_COMPLETED_STEP")
            return

        # Sammle eindeutige User-IDs
        involved_user_ids = {step.completed_by for step in completed_steps if step.completed_by}

        if not involved_user_ids:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return

        # 2. Hole die E-Mail-Adressen der beteiligten Benutzer
        declining_user = self.db.get(UserModel, self.user_id)
        involved_users = self.db.query(UserModel).filter(UserModel.id.in_(involved_user_ids)).all()
        email_list = [user.email for user in involved_users if user.email]

        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        # 3. Erstelle und versende die E-Mail
        subject = f"Rechnung abgelehnt: {self.invoice.invoice_number}"
        name = (' '.join(filter(None, (declining_user.first_name, declining_user.last_name))).strip()
                or declining_user.username) if declining_user else None
        mail_body = f"Die Rechnung wurde von {name} abgelehnt." if name else "Die Rechnung wurde abgelehnt."
        mail_body += " Der Vorgang ist abgeschlossen."

        mail = internal_mail(db=self.db, subject=subject, text_body=mail_body, invoice=self.invoice, kind='declined', actor_id=self.user_id)
        mail.add_address('to', email_list)
        mail.send()

class BudgetEscalation:
    """
    Diese Klasse handhabt die Benachrichtigung bei Budgetanpassungen.
    Sie informiert die Budgetverantwortlichen einer Organisationseinheit,
    wenn ein zugeordnetes Budget geändert wurde.
    """
    def __init__(self, db: Session, budget: 'BudgetModel', user_id: int):
        """
        Initialisiert das Benachrichtigungsobjekt.

        Args:
            db: Die aktive Datenbank-Session.
            budget: Das SQLAlchemy-Objekt des angepassten Budgets.
            user_id: Die ID des Benutzers, der die Anpassung vorgenommen hat.
        """
        self.db = db
        self.budget = budget
        self.user_id = user_id

    def notifyResponsible(self, is_creation: bool = False):
        """
        Benachrichtigt die verantwortlichen Personen der dem Budget zugeordneten
        Organisationseinheit über die erfolgte Anpassung.

        Die Logik funktioniert so:
        1. Findet die Organisationseinheit, die dem Budget zugeordnet ist.
        2. Sucht alle Benutzer, die für diese Einheit als "responsible" markiert sind.
        3. Sendet eine E-Mail an diese Benutzer.
        """

        # 1. Finde die zugehörige Organisationseinheit aus dem Budget-Objekt
        if not self.budget.org_unit:
            emit("notification.selection", state="skipped", count=0, code="NO_UNIT")
            return

        org_unit = self.budget.org_unit

        # 2. Finde alle als "responsible" markierten Benutzer für diese Organisationseinheit
        from core.org_memberships import effective_responsible_users
        responsible_users = effective_responsible_users(self.db, org_unit)

        if not responsible_users:
            emit("notification.selection", state="skipped", count=0, code="NO_RESPONSIBLE_USER")
            return

        email_list = [user.email for user in responsible_users if user.email]
        if not email_list:
            emit("notification.selection", state="skipped", count=0, code="NO_EMAIL")
            return

        acting_user = self.db.get(UserModel, self.user_id)
        name = (' '.join(filter(None, (acting_user.first_name, acting_user.last_name))).strip()
                or acting_user.username) if acting_user else "System"
        action = 'Erstellt' if is_creation else 'Geändert'
        subject = f"Budget {'erstellt' if is_creation else 'geändert'}: {self.budget.name}"
        mail_body = (
            f"{action} von {name}.\n"
            f"Budgetrahmen: {_euro(self.budget.total_amount or 0)}\n"
            f"Verfügbar: {_euro(self.budget.remaining_amount or 0)}\n"
            f"Einnahmeziel: {_euro(self.budget.outgoing_target or 0)}"
        )

        mail = internal_mail(db=self.db, subject=subject, text_body=mail_body, budget=self.budget, kind='budget_created' if is_creation else 'budget_updated', actor_id=self.user_id)
        mail.add_address('to', email_list)
        mail.send()
