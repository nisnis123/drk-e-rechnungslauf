"""
Utility-Funktionen zur Validierung von Benutzerberechtigungen für Workflow-Schritte.
Prüft verschiedene Berechtigungsebenen für die Ausführung von Workflow-Aktionen.
"""
from core.board import board_name
from typing import Optional, List
from sqlalchemy.orm import Session
from sqlalchemy import and_

# Import der benötigten Modelle
from models.user import User as UserModel
from models.invoice import Invoice as InvoiceModel
from models.budget import Budget as BudgetModel
from models.organizational_unit import OrganizationalUnit as OrgUnitModel
from core.org_memberships import elected_units, responsible_in
from models.workflows import Workflows as WorkflowModel
from workflows.approval_policy import independent_review_permission, payment_permission


class ActionValidationUtils:
    def __init__(self, db: Session, user_id: int, invoice: InvoiceModel, workflow_step: WorkflowModel, treasurer: bool, roles=None):
        """
        Initialisiert die Validierungs-Utils mit den notwendigen Daten.
        
        Args:
            db: Datenbankverbindung
            user_id: ID des Benutzers, der die Aktion ausführen möchte
            invoice: Die betroffene Rechnung
            workflow_step: Der aktuelle Workflow-Schritt
        """
        self.db = db
        self.user_id = user_id
        self.invoice = invoice
        self.workflow_step = workflow_step
        self._user = None
        self._budget = None
        self._org_unit_hierarchy = None
        self.treasurer = treasurer
        self.roles = set(roles) if roles is not None else ({'treasurer'} if treasurer else set())
    
    @property
    def user(self) -> Optional[UserModel]:
        """Lazy-Loading des Benutzers."""
        if self._user is None:
            self._user = self.db.query(UserModel).filter(UserModel.id == self.user_id).first()
        return self._user
    
    @property
    def budget(self) -> Optional[BudgetModel]:
        """Lazy-Loading des Budgets der Rechnung."""
        if self._budget is None and self.invoice.budget_id:
            self._budget = self.db.get(BudgetModel, self.invoice.budget_id)
        return self._budget
    
    def is_treasurer(self) -> bool:
        """
        Prüft, ob der Benutzer die Rolle 'treasurer' hat.
        Nutzt die gleiche Logik wie die has_role Dependency.
        
        Returns:
            True wenn der Benutzer Treasurer ist, sonst False
        """
        if not self.treasurer:
            return False
        else:
            return True
        

    
    def is_invoice_creator(self) -> bool:
        """
        Prüft, ob der Benutzer die Rechnung erstellt hat.
        
        Returns:
            True wenn der Benutzer der Ersteller ist, sonst False
        """
        return self.invoice.creator_id == self.user_id
    
    def is_responsible_in_budget_org_unit(self, *, direct_only=False) -> bool:
        """
        Prüft, ob der Benutzer in der Organisationseinheit des Budgets
        oder einer übergeordneten Organisationseinheit verantwortlich ist.
        
        Returns:
            True wenn der Benutzer verantwortlich ist, sonst False
        """
        from core.budget_distribution import distributed
        from core.org_memberships import responsibility_unit
        if distributed(self.invoice):
            units = [a.budget.org_unit_id for a in self.invoice.budget_allocations]
            if not direct_only:
                units = {unit for bid in units for unit in self._get_org_unit_hierarchy(bid)}
            else:
                units = {unit.id for a in self.invoice.budget_allocations
                         if (unit := responsibility_unit(self.db, a.budget.org_unit))}
            return responsible_in(self.db, self.user_id, units)
        if not self.budget or not self.budget.org_unit_id:
            return False
        if direct_only:
            unit = responsibility_unit(self.db, self.budget.org_unit)
            return bool(unit and responsible_in(self.db, self.user_id, [unit.id]))
        
        # Hole alle Organisationseinheiten in der Hierarchie (von Budget-OE nach oben)
        org_unit_ids = self._get_org_unit_hierarchy(self.budget.org_unit_id)
        
        # Prüfe ob der Benutzer in einer dieser OEs verantwortlich ist
        return responsible_in(self.db, self.user_id, org_unit_ids)
    
    def _leadership_permission(self, unit, *, direct_only, direct_org_ids=None):
        """Only the nearest body owns the task. Higher elected bodies may act on the invoice."""
        if not unit:
            return False
        ids = {unit.id} if direct_only else {body.id for body in elected_units(unit)}
        if direct_org_ids is not None:
            return bool(ids & direct_org_ids)
        return responsible_in(self.db, self.user_id, ids)

    def is_responsible_in_voted_org_unit(self, *, direct_only=False) -> bool:
        """
        Prüft, ob der Benutzer in einer höheren Organisationseinheit verantwortlich ist,
        die das voted-Flag auf True gesetzt hat.
        
        Returns:
            True wenn der Benutzer in einer voted OE verantwortlich ist, sonst False
        """
        if not self.budget or not self.budget.org_unit_id:
            return False
        from workflows.approval_policy import modern
        if direct_only or modern(self.db, self.invoice):
            from core.org_memberships import responsibility_unit
            unit = responsibility_unit(self.db, self.budget.org_unit.parent, elected_only=True)
            leadership = self.workflow_step and self.workflow_step.step_id == 'LEAD_APPROVAL'
            return self._leadership_permission(unit, direct_only=direct_only or not leadership)
        
        # Hole alle übergeordneten Organisationseinheiten (ohne die Budget-OE selbst)
        parent_org_units = self._get_parent_org_units(self.budget.org_unit_id)
        
        # Filtere nur die OEs mit voted=True
        voted_org_unit_ids = []
        for org_unit in parent_org_units:
            if org_unit.voted:
                voted_org_unit_ids.append(org_unit.id)
        
        if not voted_org_unit_ids:
            return False
        
        # Prüfe ob der Benutzer in einer dieser voted OEs verantwortlich ist
        return responsible_in(self.db, self.user_id, voted_org_unit_ids)
    
    def _get_org_unit_hierarchy(self, org_unit_id: int) -> List[int]:
        """
        Holt alle Organisationseinheiten in der Hierarchie (von der gegebenen OE nach oben).
        
        Args:
            org_unit_id: Start-Organisationseinheit
            
        Returns:
            Liste von Organisationseinheiten-IDs in der Hierarchie
        """
        hierarchy = []
        current_org_unit = self.db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first()
        
        while current_org_unit and current_org_unit.id not in hierarchy:
            hierarchy.append(current_org_unit.id)
            if current_org_unit.parent_id:
                current_org_unit = self.db.query(OrgUnitModel).filter(
                    OrgUnitModel.id == current_org_unit.parent_id
                ).first()
            else:
                break
        
        return hierarchy
    
    def _get_parent_org_units(self, org_unit_id: int) -> List[OrgUnitModel]:
        """
        Holt alle übergeordneten Organisationseinheiten (ohne die Start-OE).
        
        Args:
            org_unit_id: Start-Organisationseinheit
            
        Returns:
            Liste von übergeordneten Organisationseinheiten
        """
        parent_units = []
        current_org_unit = self.db.query(OrgUnitModel).filter(OrgUnitModel.id == org_unit_id).first()
        
        if current_org_unit and current_org_unit.parent_id:
            parent = self.db.query(OrgUnitModel).filter(
                OrgUnitModel.id == current_org_unit.parent_id
            ).first()
            
            while parent and parent.id not in {unit.id for unit in parent_units}:
                parent_units.append(parent)
                if parent.parent_id:
                    parent = self.db.query(OrgUnitModel).filter(
                        OrgUnitModel.id == parent.parent_id
                    ).first()
                else:
                    break
        
        return parent_units
    
    def validate_step_permissions(self, *, approving=True, direct_responsibility=False) -> tuple[bool, str]:
        """
        Hauptmethode zur Validierung der Berechtigungen für den aktuellen Workflow-Schritt.
        Prüft die gespeicherten Rollenregeln und das Vier-Augen-Prinzip.

        Aufgabenmails verwenden direct_responsibility: Geerbte Eingriffsrechte
        machen übergeordnete Stellen noch nicht zum nächsten Bearbeiter.
        
        Returns:
            Tuple von (is_authorized: bool, message: str)
        """
        from fastapi import HTTPException
        from processes.store import invoice_version
        try:
            invoice_version(self.db, self.invoice)
        except HTTPException as exc:
            return False, exc.detail
        allowed, reason = self.assignment_permission(direct_responsibility=direct_responsibility)
        if not allowed or not approving:
            return allowed, reason
        from core.budget_monitoring import PAYMENT_STEPS, pending
        if self.workflow_step.step_id in PAYMENT_STEPS and pending(self.db, self.invoice):
            return False, f'Budget gesperrt · Die zusätzliche Freigabe durch {board_name(self.db, self.invoice.budget)} fehlt.'
        if self.invoice.is_outgoing:
            from core.generated_invoices import require_validated_outgoing
            try:
                require_validated_outgoing(self.invoice)
            except ValueError as exc:
                return False, str(exc)
        else:
            from core.incoming_documents import require_intact_incoming
            try:
                require_intact_incoming(self.invoice)
            except ValueError as exc:
                return False, str(exc)
        allowed, policy_reason = independent_review_permission(
            self.db, self.invoice, self.workflow_step, self.user_id)
        if not allowed:
            return False, policy_reason
        if self.workflow_step.step_id in {"MARK_AS_PAID", "PROCESS_CLOSED"}:
            if not self.is_treasurer():
                return False, 'Nur die Kasse kann Zahlungen bestätigen.'
            allowed, policy_reason = payment_permission(self.db, self.invoice, self.user_id)
            if not allowed:
                return False, policy_reason
        return True, reason

    def assignment_permission(self, *, direct_responsibility=False, role_ids=None, direct_org_ids=None, staffed=None):
        """Assignment only, not authorization to execute a command.

        Read projections may pass request-local role/membership snapshots to
        avoid querying the same assignments for every row. Signature, evidence
        and document integrity are still checked by validate_step_permissions.
        """
        from models.invoice import InvoiceStatus
        if self.invoice.is_outgoing and self.invoice.status == InvoiceStatus.OUT_DRAFT_CREATED:
            return False, 'Bitte den Rechnungsentwurf bearbeiten und erneut einreichen.'
        from core.budget_distribution import is_scoped_step, covered
        if is_scoped_step(self.invoice, self.workflow_step):
            allowed = bool(covered(self.db, self.invoice, self.user_id, direct_only=direct_responsibility,
                direct_org_ids=direct_org_ids, leadership=self.workflow_step.step_id == 'LEAD_APPROVAL', staffed=staffed))
            return allowed, ('Die Zustimmung gilt für alle noch offenen Budgets in Ihrem Zuständigkeitsbereich.' if allowed else
                'Keine offenen Budgetfreigaben in Ihrem Zuständigkeitsbereich.')
        auth_rules = self.workflow_step.auth_rules if self.workflow_step else None
        if not auth_rules:
            return False, "Keine gültige Freigaberegel für diesen Schritt vorhanden."
        if auth_rules.get('review'):
            from processes.rules import question, exclusions
            if question(self.workflow_step):
                return False, 'Eine Rückfrage an die erstellende Person ist offen.'
            if self.user_id in exclusions(self.invoice, self.workflow_step, self.invoice.workflows):
                return False, 'Für diese Zusatzprüfung ist eine andere Person erforderlich.'
        scoped_budget = (auth_rules.get('review') or {}).get('budget_id')
        if scoped_budget is not None:
            budget = self.db.get(BudgetModel, scoped_budget)
            if budget is None:
                return False, 'Das Budget für diese Prüfung fehlt.'
            if direct_responsibility:
                from core.org_memberships import responsibility_unit
                unit = responsibility_unit(self.db, budget.org_unit, staffed=staffed)
                units = [unit.id] if unit else []
            else:
                units = self._get_org_unit_hierarchy(budget.org_unit_id)
            return responsible_in(self.db, self.user_id, units), 'Zuständigkeit für den gewählten Budgetanteil.'
        reason = 'Zuständigkeit gemäß signierter Prozessversion.'
        denied = 'Keine der verknüpften Rollen oder Zuständigkeiten ist erfüllt.'
        if self.invoice.treasury_review_required and self.workflow_step.step_id == 'LEAD_APPROVAL':
            from workflows.treasury_review import leadership_unit
            allowed = self._leadership_permission(leadership_unit(self.invoice, db=self.db),
                direct_only=direct_responsibility, direct_org_ids=direct_org_ids)
            return allowed, reason if allowed else denied
        from models.process import AppRole
        allowed_ids = role_ids if role_ids is not None else {r.id for r in self.db.query(AppRole).filter(AppRole.code.in_(self.roles))}
        relationships = {'creator': self.is_invoice_creator,
                         'budget_owner': lambda: self.is_responsible_in_budget_org_unit(direct_only=direct_responsibility),
                         'elected_owner': lambda: self.is_responsible_in_voted_org_unit(direct_only=direct_responsibility)}
        if direct_responsibility and direct_org_ids is not None:
            from core.org_memberships import responsibility_unit
            own = self.budget.org_unit if self.budget else None
            owner = responsibility_unit(self.db, own, staffed=staffed)
            unit = responsibility_unit(self.db, own.parent if own else None, elected_only=True, staffed=staffed)
            relationships.update(
                budget_owner=lambda: bool(owner and owner.id in direct_org_ids),
                elected_owner=lambda: bool(unit and unit.id in direct_org_ids))
        from processes.units import assigned
        allowed = assigned(self.db, self.user_id, self.workflow_step) or bool(allowed_ids & set(auth_rules.get('role_ids', []))) or any(
            relationships[name]() for name in auth_rules.get('relations', []) if name in relationships)
        return allowed, reason if allowed else denied
    
    def get_all_permissions(self) -> dict:
        """
        Gibt alle Berechtigungen des Benutzers für Debugging-Zwecke zurück.
        
        Returns:
            Dictionary mit allen Berechtigungsstatus
        """
        return {
            "user_id": self.user_id,
            "invoice_id": self.invoice.id,
            "workflow_step": self.workflow_step.step_id,
            "is_treasurer": self.is_treasurer(),
            "is_invoice_creator": self.is_invoice_creator(),
            "is_responsible_in_budget_org_unit": self.is_responsible_in_budget_org_unit(),
            "is_responsible_in_voted_org_unit": self.is_responsible_in_voted_org_unit(),
            "budget_org_unit_id": self.budget.org_unit_id if self.budget else None,
            "org_unit_hierarchy": self._get_org_unit_hierarchy(self.budget.org_unit_id) if self.budget and self.budget.org_unit_id else []
        }
