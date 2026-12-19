"""Materialize an immutable, signed database version for an invoice."""
from fastapi import HTTPException
from models.workflows import Workflows
from models.budget import Budget
from models.process import ProcessHead, ProcessVersion
from processes.store import catalog, require_verified, selected_branch, step_rules, responsible_label


class Workflow:
    def __init__(self, Invoice, db):
        self.invoice = Invoice
        self.db = db

    def init(self, *, treasury_creator=False):
        if self.db.query(Workflows).filter_by(invoice_id=self.invoice.id).first():
            return
        current = self.db.get(ProcessHead, 1)
        selected = self.invoice.process_version_id or (current.active_id if current else None)
        if not selected:
            raise HTTPException(409, 'Zuerst muss ein Admin den Rechnungsprozess prüfen, mit erneuter Anmeldung signieren und aktivieren.')
        version = require_verified(self.db, self.db.get(ProcessVersion, selected))
        budget = self.db.get(Budget, self.invoice.budget_id) if self.invoice.budget_id else None
        branch = selected_branch(version.document, self.invoice, bool(budget and budget.org_unit and budget.org_unit.voted), treasurer=treasury_creator)
        self.invoice.process_version_id, self.invoice.process_branch = version.id, branch['key']
        self.invoice.process_version = version
        if version.document.get('policy_version') == 4:
            from processes.rules import capture_context
            self.invoice.process_context = capture_context(self.db, self.invoice)
        self.invoice.treasury_review_required = False
        from workflows.top_level_approval import applies
        self.invoice.top_level_approval = applies(self.invoice, version)
        from workflows.treasury_review import expected_steps
        names = {r['id']: r['name'] for r in catalog(self.db)}
        for position, step in enumerate(expected_steps(self.invoice, branch, version.document), 1):
            label = responsible_label(self.db, step, names)
            self.db.add(Workflows(invoice_id=self.invoice.id, step_id=step['id'], step_position=position,
                action=step['action'], description=step['description'],
                responsible=label if len(label) <= 50 else 'Mehrere Rollen und Zuständigkeiten',
                auth_rules=step_rules(step), completed=False))
        self.db.flush()
        from processes.units import notify_units
        notify_units(self.db, self.invoice)
