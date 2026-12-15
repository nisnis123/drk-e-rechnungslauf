"""Highest elected incoming budgets, existing cases and independent payments."""
import unittest
from unittest.mock import patch

from invoice_fixture_ids import invoice_fixture_id
import database
import test_workflow_policy_v2
from models.audit import AuditEvent
from models.invoice import Invoice, InvoiceStatus
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from processes.store import invoice_version
from workflows.top_level_approval import reconcile


class TopLevelApprovalTests(unittest.TestCase):
    PROCESS_POLICY = 3
    setUpClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.setUpClass.__func__)
    tearDownClass = classmethod(test_workflow_policy_v2.WorkflowPolicyV2Tests.tearDownClass.__func__)
    setUp = test_workflow_policy_v2.WorkflowPolicyV2Tests.setUp
    headers = test_workflow_policy_v2.WorkflowPolicyV2Tests.headers
    make_invoice = test_workflow_policy_v2.WorkflowPolicyV2Tests.make_invoice
    execute = test_workflow_policy_v2.WorkflowPolicyV2Tests.execute
    actions = test_workflow_policy_v2.WorkflowPolicyV2Tests.actions

    def top_level(self):
        with database.SessionLocal() as db:
            unit = db.get(OrganizationalUnit, 1)
            unit.voted, unit.parent_id = True, None
            db.commit()

    def test_top_level_owner_approves_3000_and_another_person_confirms_payment(self):
        self.top_level()
        invoice_id = self.make_invoice('3000')
        with database.SessionLocal() as db:
            item = db.get(Invoice, invoice_id)
            self.assertTrue(item.top_level_approval)
            self.assertEqual([s.step_id for s in item.workflows], ['BUDGET_APPROVAL', 'MARK_AS_PAID'])
        result = self.execute(invoice_id)
        self.assertEqual(result.status_code, 200, result.text)
        denied = self.execute(invoice_id, roles=['treasurer'])
        self.assertEqual(denied.status_code, 403, denied.text)
        paid = self.execute(invoice_id, username='treasurer')
        self.assertEqual(paid.status_code, 200, paid.text)

    def test_information_threshold_needs_no_nonexistent_parent(self):
        self.top_level()
        invoice_id = self.make_invoice('750')
        result = self.execute(invoice_id)
        self.assertEqual(result.status_code, 200, result.text)

    def test_unelected_root_still_fails_closed_for_missing_leadership(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).parent_id = None
            db.commit()
        invoice_id = self.make_invoice('3000')
        denied = self.execute(invoice_id)
        self.assertEqual(denied.status_code, 422, denied.text)

    def test_subordinate_elected_body_still_needs_independent_parent_approval(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            db.commit()
        invoice_id = self.make_invoice('3000')
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice, invoice_id).top_level_approval)
            self.assertEqual(db.query(Workflows).filter_by(invoice_id=invoice_id, completed=False).order_by(
                Workflows.step_position).first().step_id, 'LEAD_APPROVAL')

    def test_sole_treasurer_still_requires_another_board_member(self):
        self.top_level()
        with database.SessionLocal() as db:
            db.add_all([UserOrgUnit(user_id=2, org_unit_id=1, responsible=True),
                        UserOrgUnit(user_id=3, org_unit_id=1, responsible=True)])
            db.commit()
        invoice_id = self.make_invoice('3000')
        with patch('workflows.treasury_review.treasury_members', return_value={('user', 2)}):
            result = self.execute(invoice_id, username='treasurer')
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 403)
        other = self.execute(invoice_id, username='admin', roles=[])
        self.assertEqual(other.status_code, 200, other.text)
        self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 200)

    def test_existing_untouched_case_is_repaired_once_without_resigning(self):
        invoice_id = self.make_invoice('3000')
        self.top_level()
        with database.SessionLocal() as db:
            invoice = db.get(Invoice, invoice_id)
            signature = invoice.process_version.signature
            self.assertEqual(reconcile(db), 2)  # existing low fixture and high invoice
            self.assertEqual(reconcile(db), 0)
            self.assertEqual(invoice.process_version.signature, signature)
            invoice_version(db, invoice)
            self.assertEqual(db.query(AuditEvent).filter_by(action='process.top_level_approval',
                entity_id=str(invoice_id)).count(), 1)
            db.commit()
        result = self.execute(invoice_id)
        self.assertEqual(result.status_code, 200, result.text)

    def test_vacant_parent_does_not_allow_sole_treasurer_to_choose_a_lower_body(self):
        with database.SessionLocal() as db:
            db.get(OrganizationalUnit, 1).voted = True
            db.query(UserOrgUnit).filter_by(user_id=3).delete()
            db.add(UserOrgUnit(user_id=2, org_unit_id=1, responsible=True))
            db.commit()
        invoice_id = self.make_invoice('3000')
        denied = self.execute(invoice_id, username='treasurer')
        self.assertEqual(denied.status_code, 422, denied.text)

    def test_completed_case_is_preserved(self):
        self.top_level()
        with database.SessionLocal() as db:
            item = db.get(Invoice, invoice_fixture_id(1))
            item.status, item.is_archived = InvoiceStatus.PAID, True
            self.assertEqual(reconcile(db), 0)
            self.assertFalse(item.top_level_approval)

    def test_foreign_currency_keeps_two_people_without_eur_exemption(self):
        self.top_level()
        invoice_id = self.make_invoice('3000', 'USD')
        self.assertEqual(self.execute(invoice_id).status_code, 200)
        with database.SessionLocal() as db:
            self.assertFalse(db.get(Invoice, invoice_id).top_level_approval)
        self.assertEqual(self.execute(invoice_id, roles=['treasurer']).status_code, 403)
        self.assertEqual(self.execute(invoice_id, username='treasurer').status_code, 200)
