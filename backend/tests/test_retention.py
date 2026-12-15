"""Real HTTP authorization and destructive operations on disposable SQLite only."""
import unittest
from datetime import datetime, timedelta
from uuid import uuid4
from unittest.mock import patch
from fastapi import HTTPException
from sqlalchemy import text
from test_identity import IdentityTests
from core import retention
from core.secrets import secret_hash
from invoice_fixture_ids import invoice_fixture_id
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.budget_booking import BudgetBooking
from models.invoice import Invoice, InvoiceStatus, InvoiceItem
from models.mailbox import InboxMessage, InboxDocument, InboxMailboxAction
from models.mail_outbox import MailOutbox
from models.outgoing import OutgoingNumber
from models.outgoing_cancellation import OutgoingCancellation
from models.incoming_cancellation import IncomingCancellation
from models.retention import RetentionConfiguration, RetentionHold, RetentionRun, DeletedMailboxMessage
from models.workflows import Workflows

OLD = datetime(2010, 6, 1)
NOW = datetime(2026, 10, 23)
BASE = "/api/v1/admin/retention"


class RetentionTests(unittest.TestCase):
    setUpClass = classmethod(IdentityTests.setUpClass.__func__)
    local_session = IdentityTests.local_session

    def setUp(self):
        IdentityTests.setUp(self)
        self.actor = self.local_session(roles=["admin"])
        with self.sessions() as db:
            db.execute(text("PRAGMA foreign_keys=ON"))
            db.add(RetentionConfiguration(id=1, revision=1, enabled=True, years=dict(retention.DEFAULT_YEARS), scan_kind=0))
            db.commit()

    def policy(self):
        result = self.client.get(BASE)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def mutate(self, suffix, **values):
        return self.client.post(BASE + suffix, headers=self.origin, json={"revision": self.policy()["revision"], **values})

    def invoice(self, db, **changes):
        row = Invoice(invoice_number=str(uuid4()), amount=100, created_at=OLD, updated_at=OLD,
            invoice_date=OLD, status=InvoiceStatus.PAID, creator_id=self.actor,
            file_blob=b"original PDF", xml_blob=b"original XML", **changes)
        db.add(row)
        db.flush()
        return row

    def budget(self, db, **changes):
        row = Budget(**({"name": "Old closed book", "total_amount": 1000, "remaining_amount": 900,
            "outgoing_amount": 0, "is_archived": True, "start_date": OLD, "end_date": OLD,
            "created_at": OLD, "updated_at": OLD} | changes))
        db.add(row)
        db.flush()
        return row

    def test_ledger_search_resolves_archives_without_balances_or_purged_journals(self):
        with self.sessions() as db:
            archived = self.budget(db).id
            purged = self.budget(db, retention_purged_at=NOW).id
            db.commit()
        endpoint = BASE + "/budgets"
        expected = {"id": archived, "name": "Old closed book", "subtitle": f"B{archived} · 2010"}
        for search in ("closed", f"B{archived}"):
            self.assertEqual(self.client.get(endpoint, params={"search": search}).json()["items"], [expected])
        self.assertEqual(self.client.get(f"{endpoint}/{archived}").json(), expected)
        self.assertEqual(self.client.get(f"{endpoint}/{purged}").status_code, 404)
        self.local_session(roles=["secretary"], username="office", subject="office")
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.assertEqual(self.client.get(f"{endpoint}/{archived}").status_code, 403)
        self.assertEqual(self.client.get(BASE + "/hold-budgets").status_code, 403)
        self.assertEqual(self.client.get(f"{BASE}/hold-budgets/{purged}").status_code, 403)

    def test_budget_hold_after_journal_purge_protects_remaining_invoice_and_correspondence(self):
        with self.sessions() as db:
            budget = self.budget(db, name="Bereitschaft")
            budget_id = budget.id
            invoice = self.invoice(db, budget_id=budget_id)
            db.add(BudgetEntry(budget_id=budget_id, invoice_id=invoice.id, incoming_delta=100,
                               outgoing_delta=0, reason="old", created_at=OLD))
            self.message(db, invoice)
            self.outbox(db, invoice)
            db.commit()
        directory = BASE + "/hold-budgets"
        detail = f"{directory}/{budget_id}"
        label = f"B{budget_id} · 2010 · Archiviert"
        self.assertEqual(self.client.get(detail).json()["subtitle"], label)
        self.assertEqual(self.run_kind("ledger")["deleted"], 1)
        expected = {"id": budget_id, "name": "Bereitschaft", "subtitle": label + " · Buchungsjournal bereits gelöscht"}
        for search in ("bereit", f"B{budget_id}"):
            self.assertEqual(self.client.get(directory, params={"search": search}).json()["items"], [expected])
            self.assertEqual(self.client.get(BASE + "/budgets", params={"search": search}).json()["items"], [])
        self.assertEqual(self.client.get(detail).json(), expected)
        self.assertEqual(self.client.get(f"{BASE}/budgets/{budget_id}").status_code, 404)
        self.assertEqual(self.client.get(BASE + "/preview", params={"kind": "ledger"}).json()["items"], [])
        response = self.mutate("/holds", scope="budget", target_id=str(budget_id), kind="dispute", reason="Open case")
        self.assertEqual(response.status_code, 201, response.text)
        for kind in ("inbox", "outbox", "invoices"):
            decision, = self.client.get(BASE + "/preview", params={"kind": kind}).json()["items"]
            self.assertIn("Löschsperre: Open case", decision["reasons"])
            self.assertEqual(self.run_kind(kind)["blocked"], 1)
        hold_id = response.json()["holds"][0]["id"]
        self.assertEqual(self.mutate(f"/holds/{hold_id}/release", reason="Case resolved").status_code, 200)
        for kind in ("inbox", "outbox", "invoices"):
            self.assertEqual(self.run_kind(kind)["deleted"], 1)

    def message(self, db, invoice=None, *, received=OLD, imported=OLD, status="processed"):
        row = InboxMessage(id=str(uuid4()), source_key="source", remote_key=secret_hash("remote" + str(uuid4())),
            remote_id="private remote id", subject="Private correspondence", received_at=received,
            imported_at=imported, raw_message=b"original MIME", status=status)
        db.add(row)
        db.flush()
        db.add(InboxDocument(id=str(uuid4()), message_id=row.id, filename="private.pdf", media_type="application/pdf",
            sha256="a" * 64, content=b"original attachment", status="converted" if invoice else "ignored",
            invoice_id=invoice.id if invoice else None, budget_id=invoice.budget_id if invoice else None,
            created_at=imported, modified_at=imported))
        db.flush()
        return row

    def outbox(self, db, invoice=None, state="sent"):
        row = MailOutbox(id=str(uuid4()), invoice_id=invoice.id if invoice else None, sender="private@example.org",
            recipients=["other@example.org"], message=b"outgoing MIME", state=state, created_at=OLD, sent_at=OLD)
        db.add(row)
        db.flush()
        return row

    def run_kind(self, kind, *, limit=25, now=NOW):
        with self.sessions() as db:
            p = db.get(RetentionConfiguration, 1)
            p.scan_kind, p.scan_after, p.next_run_at = retention.KINDS.index(kind), None, None
            db.commit()
        with self.sessions() as db:
            return retention.run_batch(db, now=now, force=True, limit=limit)

    def test_calendar_year_boundary_is_german_midnight_not_age_in_days(self):
        due = retention.expiry([datetime(2018, 2, 1)], 8)
        self.assertEqual(due, datetime(2026, 12, 31, 23))
        self.assertEqual(retention.expiry([datetime(2018, 12, 31, 23, 30)], 8), datetime(2027, 12, 31, 23))
        self.assertIsNone(retention.expiry([], 8))
        with self.sessions() as db:
            row = self.invoice(db)
            row.created_at = row.updated_at = row.invoice_date = datetime(2018, 2, 1)
            db.flush()
            p = db.get(RetentionConfiguration, 1)
            self.assertFalse(retention.assess(db, "invoices", row, p, due - timedelta(microseconds=1))["eligible"])
            self.assertTrue(retention.assess(db, "invoices", row, p, due)["eligible"])

    def test_cancellation_extends_original_retention_and_purges_its_number_with_the_original(self):
        with self.sessions() as db:
            budget = self.budget(db)
            row = self.invoice(db, budget_id=budget.id, is_outgoing=True)
            allocation = OutgoingNumber(key=str(uuid4()), number='SYNTHETIC-STORNO', actor_id=self.actor,
                budget_id=budget.id, invoice_date=OLD.date(), created_at=OLD)
            db.add(allocation); db.flush()
            cancellation = OutgoingCancellation(invoice_id=row.id, original_version=1, number_key=allocation.key,
                invoice_number=allocation.number, created_at=datetime(2020,1,1), completed_at=datetime(2020,1,1),
                mode='storno', completed_by=self.actor, file_blob=b'Synthetic cancellation PDF')
            db.add(cancellation); db.commit()
            id, key = row.id, allocation.key
            decision = retention.assess(db,'invoices',row,db.get(RetentionConfiguration,1),NOW)
            self.assertFalse(decision['eligible'])
            self.assertIn('Aufbewahrungsfrist noch nicht abgelaufen',decision['reasons'])
            cancellation.created_at = cancellation.completed_at = OLD
            db.commit()
        self.assertEqual(self.run_kind('invoices')['deleted'],1)
        with self.sessions() as db:
            self.assertIsNone(db.get(Invoice,id))
            self.assertIsNone(db.get(OutgoingCancellation,id))
            self.assertIsNone(db.get(OutgoingNumber,key))

    def test_pending_supplier_refund_protects_original_and_journal_until_cashier_confirmation(self):
        with self.sessions() as db:
            budget = self.budget(db)
            invoice = self.invoice(db,budget_id=budget.id)
            case = IncomingCancellation(fingerprint='a'*64,identity_key='b'*64,semantic_hash='c'*64,
                original_invoice_id=invoice.id,budget_id=budget.id,state='refund_pending',amount=100,currency='EUR',
                reason='Synthetic refund pending',document_data={},validation_report={},created_at=OLD,applied_at=OLD)
            db.add(case);db.commit()
            invoice_id,budget_id,case_id = invoice.id,budget.id,case.id
            p = db.get(RetentionConfiguration,1)
            for kind,row in [('invoices',invoice),('ledger',budget)]:
                result = retention.assess(db,kind,row,p,NOW)
                self.assertFalse(result['eligible'])
                self.assertIn('Rückzahlungsprüfung zu einem Lieferantenstorno noch offen',result['reasons'])
            entry = BudgetEntry(budget_id=budget_id,invoice_id=invoice_id,incoming_delta=-100,outgoing_delta=0,
                reason='invoice.refund_received',created_at=OLD)
            db.add(entry);db.flush()
            case.state,case.confirmed_at,case.confirmed_by,case.booking_date = 'refunded',OLD,self.actor,OLD.date()
            case.journal_entry_id = entry.id
            db.commit()
        self.assertEqual(self.run_kind('ledger')['deleted'],1)
        with self.sessions() as db:
            self.assertIsNone(db.get(IncomingCancellation,case_id).journal_entry_id)
        self.assertEqual(self.run_kind('invoices',now=datetime(2050,1,1))['deleted'],1)
        with self.sessions() as db:
            self.assertIsNone(db.get(IncomingCancellation,case_id))

    def test_both_admin_and_treasurer_can_manage_others_cannot(self):
        self.assertEqual(self.policy()["years"], retention.DEFAULT_YEARS)
        self.local_session(roles=["treasurer"], username="cashier", subject="cashier")
        self.assertEqual(self.client.get(BASE).status_code, 200)
        for roles in (["secretary"], [], ["org_editor"]):
            self.local_session(roles=roles, username=str(uuid4()), subject=str(uuid4()))
            for method, suffix, body in [("get", "", None), ("get", "/preview", None),
                ("put", "", {"revision": 1, "enabled": True, "years": retention.DEFAULT_YEARS}),
                ("post", "/standard", {"revision": 1}), ("post", "/run", {"revision": 1}),
                ("post", "/holds", {"revision": 1, "scope": "all", "target_id": "*", "kind": "dispute", "reason": "Open case"})]:
                response = self.client.request(method, BASE + suffix, headers=self.origin, json=body)
                self.assertEqual(response.status_code, 403, response.text)

    def test_minima_types_and_stale_revisions_rejected_at_api(self):
        for key, minimum in retention.DEFAULT_YEARS.items():
            for value in (minimum - 1, 0, -1, 8.5, True, "12", 101):
                response = self.client.put(BASE, headers=self.origin, json={"revision": 1, "enabled": True,
                    "years": retention.DEFAULT_YEARS | {key: value}})
                self.assertEqual(response.status_code, 422, response.text)
        response = self.client.put(BASE, headers=self.origin, json={"revision": 1, "enabled": False,
            "years": {"invoices": 12, "ledger": 15, "correspondence": 9}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.post(BASE + "/standard", headers=self.origin, json={"revision": 1}).status_code, 409)
        self.assertEqual(self.client.post(BASE + "/standard", json={"revision": 2}).status_code, 403)
        self.assertEqual(self.mutate("/holds", scope="all", target_id="*", kind="examination", reason="Audit pending").status_code, 201)
        self.assertEqual(self.mutate("/standard").status_code, 200)
        state = self.policy()
        self.assertEqual(state["years"], retention.DEFAULT_YEARS)
        self.assertFalse(state["enabled"])
        self.assertEqual(len(state["holds"]), 1)

    def test_every_run_revalidates_persisted_policy_and_fails_closed(self):
        with self.sessions() as db:
            invoice_id = self.invoice(db).id
            db.commit()
        invalid = [None, [], {}, {"invoices": 8}, retention.DEFAULT_YEARS | {"extra": 5}]
        for key, minimum in retention.DEFAULT_YEARS.items():
            invalid += [retention.DEFAULT_YEARS | {key: v} for v in (minimum - 1, "10", True, 10.1, -5, 101)]
        for years in invalid:
            with self.subTest(years=years), self.sessions() as db:
                db.get(RetentionConfiguration, 1).years = years
                db.commit()
            for kind in retention.KINDS:
                with self.assertRaises(HTTPException):
                    self.run_kind(kind)
            with self.sessions() as db:
                self.assertIsNotNone(db.get(Invoice, invoice_id))
                self.assertEqual(db.query(RetentionRun).count(), 0)

    def test_deletion_removes_originals_items_workflow_and_audit_copies(self):
        with self.sessions() as db:
            row = self.invoice(db)
            invoice_id = row.id
            db.add(InvoiceItem(invoice_id=row.id, position=1, description="Private item", tax_percent=0, tax_amount=0, amount=100))
            db.add(Workflows(invoice_id=row.id, step_id="DONE", step_position=1, description="Done", responsible="Cashier",
                action="", completed=True, completed_at=OLD))
            db.add(AuditEvent(entity_type="invoice", entity_id=str(row.id), action="snapshot", data={"private": "copy"}, created_at=OLD))
            db.commit()
        preview = self.client.get(BASE + "/preview?kind=invoices").json()
        self.assertTrue(preview["items"][0]["eligible"])
        with self.sessions() as db:
            self.assertIsNotNone(db.get(Invoice, invoice_id))
        self.assertEqual(self.run_kind("invoices")["deleted"], 1)
        with self.sessions() as db:
            for model in (Invoice, InvoiceItem, Workflows, AuditEvent):
                self.assertEqual(db.query(model).count(), 0)
            receipt = db.query(RetentionRun).one()
            self.assertEqual(receipt.objects, [str(invoice_id)])

    def test_open_or_recently_changed_invoice_cannot_be_deleted(self):
        with self.sessions() as db:
            row = self.invoice(db)
            row.status, row.is_archived = InvoiceStatus.OUT_COLLECTION_PROCESS_ACTIVE, True
            other = self.invoice(db)
            other.updated_at = NOW
            db.commit()
        self.assertEqual(self.run_kind("invoices")["deleted"], 0)

    def test_holds_propagate_to_original_mail_and_journal_until_released(self):
        with self.sessions() as db:
            budget = self.budget(db)
            invoice = self.invoice(db, budget_id=budget.id)
            invoice_id, budget_id = invoice.id, budget.id
            db.add(BudgetEntry(budget_id=budget.id, invoice_id=invoice.id, incoming_delta=100, outgoing_delta=0, reason="old", created_at=OLD))
            self.message(db, invoice)
            self.outbox(db, invoice)
            db.commit()
        self.assertEqual(self.mutate("/holds", scope="invoice", target_id=str(invoice_id), kind="dispute", reason="Open court case").status_code, 201)
        for kind in retention.KINDS:
            self.assertEqual(self.run_kind(kind)["deleted"], 0)
        hold = self.policy()["holds"][0]
        self.assertEqual(self.mutate(f'/holds/{hold["id"]}/release', reason="Case finally resolved").status_code, 200)
        for kind in retention.KINDS:
            self.assertEqual(self.run_kind(kind)["deleted"], 1, kind)
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.query(BudgetEntry).count(), 0)
            self.assertEqual(db.query(InboxDocument).count(), 0)
            self.assertEqual(db.query(DeletedMailboxMessage).count(), 1)
            self.assertEqual(db.get(Budget, budget_id).remaining_amount, 900)
            self.assertIsNotNone(db.get(Budget, budget_id).retention_purged_at)

    def test_journal_uses_last_entry_and_its_own_ten_year_minimum(self):
        with self.sessions() as db:
            budget = self.budget(db)
            invoice = self.invoice(db, budget_id=budget.id)
            db.add(BudgetEntry(budget_id=budget.id, invoice_id=invoice.id, incoming_delta=1, outgoing_delta=0, reason="later entry", created_at=datetime(2020, 1, 1)))
            db.commit()
        self.assertEqual(self.run_kind("ledger")["deleted"], 0)
        self.assertEqual(self.run_kind("invoices")["deleted"], 0)

    def test_correspondence_with_invoice_follows_longer_invoice_period(self):
        with self.sessions() as db:
            invoice = self.invoice(db)
            invoice.invoice_date = invoice.updated_at = invoice.created_at = datetime(2020, 1, 1)
            self.message(db, invoice)
            self.message(db)
            self.outbox(db, state="uncertain")
            db.commit()
        self.assertEqual(self.run_kind("inbox")["deleted"], 1)
        self.assertEqual(self.run_kind("outbox")["deleted"], 0)
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMessage).count(), 1)

    def test_recent_import_and_pending_mailbox_action_remain_protected(self):
        with self.sessions() as db:
            self.message(db, imported=NOW)
            mail = self.message(db)
            db.add(InboxMailboxAction(message_id=mail.id, target="Spam", state="running"))
            db.commit()
        self.assertEqual(self.run_kind("inbox")["deleted"], 0)

    def test_year_hold_on_later_mail_evidence_also_protects_old_journal(self):
        with self.sessions() as db:
            budget = self.budget(db)
            invoice = self.invoice(db, budget_id=budget.id)
            db.add(BudgetEntry(budget_id=budget.id, invoice_id=invoice.id, incoming_delta=100, outgoing_delta=0, reason="old", created_at=OLD))
            self.message(db, invoice, imported=datetime(2012, 1, 1))
            db.commit()
        self.assertEqual(self.mutate("/holds", scope="year", target_id="2012", kind="dispute", reason="Later evidence under review").status_code, 201)
        for kind in retention.KINDS:
            self.assertEqual(self.run_kind(kind)["deleted"], 0)

    def test_year_global_and_budget_holds_protect_related_records(self):
        for scope, target in (("year", "2010"), ("all", "*"), ("budget", "1")):
            with self.sessions() as db:
                if not db.get(Budget, 1):
                    budget = self.budget(db)
                    self.invoice(db, budget_id=budget.id)
                    db.commit()
            response = self.mutate("/holds", scope=scope, target_id=target, kind="examination", reason="Pending examination")
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(self.run_kind("invoices")["deleted"], 0)
            h = self.policy()["holds"][0]
            self.mutate(f'/holds/{h["id"]}/release', reason="Examination finished")

    def test_blocked_first_row_does_not_starve_later_candidates(self):
        with self.sessions() as db:
            first = self.invoice(db, id=invoice_fixture_id(1))
            first.status = InvoiceStatus.PENDING
            self.invoice(db, id=invoice_fixture_id(2))
            db.commit()
        self.assertEqual(self.run_kind("invoices", limit=1)["deleted"], 0)
        with self.sessions() as db:
            result = retention.run_batch(db, force=True, now=NOW, limit=1)
            self.assertEqual(result["deleted"], 1)

    def test_transaction_failure_rolls_back_content_and_receipt(self):
        with self.sessions() as db:
            invoice_id = self.invoice(db).id
            db.commit()
        original = retention.purge
        def fail(db, kind, row, now):
            original(db, kind, row, now)
            raise RuntimeError("simulated failure before receipt")
        with patch("core.retention.purge", side_effect=fail), self.assertRaises(RuntimeError):
            self.run_kind("invoices")
        with self.sessions() as db:
            self.assertIsNotNone(db.get(Invoice, invoice_id))
            self.assertEqual(db.query(RetentionRun).count(), 0)

    def test_mailbox_replay_cannot_restore_deleted_original(self):
        from core.mailbox_import import already_imported, store
        with self.sessions() as db:
            mail = self.message(db)
            mail.remote_key = secret_hash("remote")
            db.commit()
        self.run_kind("inbox")
        with patch("core.mailbox_import.SessionLocal", self.sessions), patch("core.mailbox_import.held"):
            self.assertTrue(already_imported({"source_key": "source"}, "lease", "remote"))
            self.assertIsNone(store({"source_key": "source"}, "lease", "remote", b"must not resurrect"))
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMessage).count(), 0)

    def test_pause_and_daily_schedule(self):
        with self.sessions() as db:
            row = db.get(RetentionConfiguration, 1)
            row.enabled = False
            db.commit()
            self.assertEqual(retention.run_batch(db, now=NOW)["state"], "paused")
            row.enabled = True
            row.next_run_at = NOW + timedelta(days=1)
            db.commit()
            self.assertEqual(retention.run_batch(db, now=NOW)["state"], "waiting")

    def test_purged_budget_cannot_be_reopened_edited_or_booked(self):
        from models.organizational_unit import OrganizationalUnit
        self.local_session(roles=["treasurer"], username="cashier", subject="cashier")
        with self.sessions() as db:
            unit = OrganizationalUnit(name="Synthetic budget unit")
            db.add(unit)
            db.flush()
            budget = self.budget(db, org_unit_id=unit.id, retention_purged_at=NOW)
            budget_id = budget.id
            db.commit()
        root = f"/api/v1/budgets/{budget_id}"
        self.assertEqual(self.client.patch(root + "/reactivate", headers=self.origin).status_code, 409)
        self.assertEqual(self.client.put(root, headers=self.origin, json={"name": "changed"}).status_code, 409)
        self.assertFalse(self.client.get(root + "/bookings").json()["can_book"])
