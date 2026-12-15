"""Routing rules only classify future, fully validated electronic documents."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_mailbox
from core.budget_year import follow_rules, today
from core.mailbox_import import acquire, store
from core.mailbox_rules import matching_rules
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxBuyerReference, InboxDocument, InboxRule
from models.provisioning import SecurityEvent
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit


RULES = test_mailbox.INBOX + "/rules"


class RoutingTests(TestCase):
    local_session = test_mailbox.MailboxTests.local_session
    source = test_mailbox.MailboxTests.source
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    setUp = test_mailbox.MailboxTests.setUp

    def secretary(self):
        self.local_session(roles=["secretary"], username="office", subject="office")

    def save(self, body, key="new", code=200):
        result = self.client.put(RULES + "/" + key, headers=self.origin, json={"budget_id": 1, **body})
        self.assertEqual(result.status_code, code, result.text)
        return result.json()

    def issue(self, key, budget=1, code=200):
        response = self.client.post(RULES + "/buyer-reference", headers=self.origin,
                                    json={"request_id": key, "budget_id": budget})
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def test_membership_alone_never_confers_rule_rights(self):
        user = self.local_session(username="reader", subject="reader")
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=user, org_unit_id=1, responsible=False))
            db.commit()
        self.issue(str(uuid4()), code=403)
        self.save({"buyer_reference": "A"}, code=403)
        self.assertEqual(self.client.get(RULES).status_code, 403)
        self.assertEqual(self.client.post(RULES + "/preview", headers=self.origin,
            json={"budget_id": 1, "order_reference": "A"}).status_code, 403)
        self.assertEqual(self.client.get(RULES + "/targets").status_code, 403)

    def test_treasury_can_edit_preview_and_move_rules_without_mailbox_management(self):
        self.secretary()
        original = self.save({"order_reference": "A"})
        self.local_session(roles=["treasurer"], username="cash", subject="cash")
        self.assertEqual(self.client.get(test_mailbox.INBOX + "/messages").status_code, 403)
        self.assertEqual(len(self.client.get(RULES + "/targets").json()["items"]), 2)
        value = {"budget_id": 2, "order_reference": "A", "label": "Kasse", "version": 1}
        result = self.client.post(RULES + "/preview", headers=self.origin, json={**value, "rule_id": original["id"]})
        self.assertEqual(result.json()["cases"][0]["result"], "match")
        self.assertFalse(result.json()["limited"])
        self.save(value, original["id"])
        self.save(value, original["id"], 409)
        rule, = self.client.get(RULES).json()["items"]
        self.assertEqual((rule["id"], rule["label"], rule["budget_id"], rule["version"]),
                         (original["id"], "Kasse", 2, 2))
        allocated = self.issue(str(uuid4()))
        generated = self.save(allocated)
        self.save({"version": 1, "buyer_reference": allocated["buyer_reference"],
                   "seller_id": "DEMO"}, generated["id"])

    def test_inherited_scope_checks_source_destination_and_live_revocation(self):
        self.secretary()
        hidden = self.save({"budget_id": 2, "order_reference": "PRIVATE"})
        user = self.local_session(username="responsible", subject="responsible")
        with self.sessions() as db:
            db.add(OrganizationalUnit(id=3, name="Parent"))
            db.flush()
            db.get(OrganizationalUnit, 1).parent_id = 3
            db.add_all([UserOrgUnit(user_id=user, org_unit_id=3, responsible=True),
                        UserOrgUnit(user_id=user, org_unit_id=2, responsible=False)])
            db.commit()
        access = self.client.get("/api/v1/users/me/access").json()
        self.assertIn("inbox.rules.manage", access["permissions"])
        self.assertNotIn("inbox.manage", access["permissions"])
        self.assertEqual(access["responsible_org_ids"], [1, 3])
        self.assertEqual([b["id"] for b in self.client.get(RULES + "/targets").json()["items"]], [1])
        self.assertEqual(self.client.get(RULES).json()["items"], [])
        self.issue(str(uuid4()), budget=2, code=403)
        self.save({"order_reference": "B", "budget_id": 2}, code=403)
        self.save({"order_reference": "A", "version": 1}, hidden["id"], 404)
        self.save({"buyer_reference": "B", "version": 1, "budget_id": 2, "active": False}, hidden["id"], 404)
        preview = {"order_reference": "PRIVATE", "budget_id": 1}
        def trial(**kw):
            return self.client.post(RULES + "/preview", headers=self.origin, json={**preview, **kw})
        self.assertEqual(trial(budget_id=2).status_code, 403)
        self.assertEqual(trial(rule_id=hidden["id"], version=1).status_code, 404)
        self.assertTrue(trial().json()["limited"])
        self.assertIn("BT-13", trial().json()["conflict"])
        self.assertNotIn(hidden["id"], trial().text)
        self.save(preview, code=409)
        own = self.save({"order_reference": "A"})
        self.save({"order_reference": "B", "version": 1, "budget_id": 2}, own["id"], 403)
        self.save({"order_reference": "B", "version": 1, "active": False, "budget_id": 2}, own["id"], 403)
        self.save({"order_reference": "B", "version": 1, "active": False}, own["id"])
        self.save(self.issue(str(uuid4())))
        self.assertEqual(len(self.client.get(RULES).json()["items"]), 2)
        with self.sessions() as db:
            db.query(UserOrgUnit).filter_by(user_id=user, org_unit_id=3).one().responsible = False
            db.commit()
        self.assertEqual(self.client.get(RULES).status_code, 403)
        self.save({"order_reference": "B", "version": 2}, own["id"], 403)

    def test_conditions_legacy_toggle_and_preview(self):
        self.secretary()
        for value in [{}, {"seller_id": "X"}, {"sender": "someone@example.org", "buyer_reference": " "},
                      {"order_reference": "NA"}, {"order_reference": "A", "sender": "invalid"},
                      {"buyer_reference": "B", "label": "two\nlines"}]:
            self.save(value, code=422)
        body = {"order_reference": "  A-01 ", "buyer_reference": "B", "seller_id": "abc",
                "sender": "Sender@Example.org", "label": " "}
        saved = self.save(body)
        rule, = self.client.get(RULES).json()["items"]
        self.assertEqual((rule["label"], rule["sender"], rule["budget_name"]),
                         ("Bestellung A-01", "sender@example.org", "Budget 1"))
        with self.sessions() as db:
            data = dict(order_reference="A-01", buyer_reference="B", seller_id="abc", sender="SENDER@example.org")
            self.assertEqual([r.id for r in matching_rules(db, **data)], [saved["id"]])
            for key in data:
                self.assertFalse(matching_rules(db, **{**data, key: None}))
                self.assertFalse(matching_rules(db, **{**data, key: data[key] + "X"}))
            self.assertFalse(matching_rules(db, **{**data, "order_reference": "a-01"}))
        example = self.client.post(RULES + "/preview", headers=self.origin, json={**body, "budget_id": 2})
        self.assertEqual([c["result"] for c in example.json()["cases"]], ["conflict", "miss", "miss"])
        self.save({**body, "active": False, "version": 1}, saved["id"])
        self.save({**body, "version": 1}, saved["id"], 409)
        with self.sessions() as db:
            self.assertFalse(matching_rules(db, **data))
            self.assertEqual(db.query(InboxRule).count(), 1)

    def test_generated_reference_can_be_redirected_without_reissuing_it(self):
        self.secretary()
        issued = self.issue(str(uuid4()))
        rule = self.save(issued)
        reference = issued["buyer_reference"]
        move = {"version": 1, "buyer_reference": reference, "budget_id": 2}
        preview = self.client.post(RULES + "/preview", headers=self.origin, json={**move, "rule_id": rule["id"]})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertIsNone(preview.json()["conflict"])
        self.assertEqual(preview.json()["cases"][0]["result"], "match")
        self.save(move, rule["id"])
        self.save({"buyer_reference": reference}, code=409)
        self.save({**move, "version": 2, "buyer_reference": "NEW"}, rule["id"], 409)
        saved, = self.client.get(RULES).json()["items"]
        self.assertTrue(saved["generated"])
        self.assertEqual((saved["budget_id"], saved["buyer_reference"]), (2, reference))
        with self.sessions() as db:
            self.assertEqual(db.query(InboxBuyerReference).one().budget_id, 1)
            self.assertEqual([r.budget_id for r in matching_rules(db, None, reference)], [2])
            events = db.query(SecurityEvent).filter_by(action="inbox.rule_saved")
            self.assertIn({"budget_id": 2, "previous_budget_id": 1, "active": True}, [e.details for e in events])

    def test_reference_is_reserved_once_and_follows_budget_on_rollover(self):
        self.secretary()
        self.save({"buyer_reference": "KR-B1-0001"}, code=422)
        with self.sessions() as db:
            db.add(InboxRule(id="old", buyer_reference="KR-B1-0001", label="Before migration",
                             sender="mail@example.org", budget_id=1, created_at=test_mailbox.utcnow()))
            db.commit()
        request = str(uuid4())
        first = self.issue(request)
        self.assertEqual(first["buyer_reference"], "KR-B1-0002")
        self.assertEqual(first, self.issue(request))
        with self.sessions() as db:
            self.assertEqual(db.query(SecurityEvent).filter_by(action="inbox.reference_reserved").count(), 1)
        self.issue(request, budget=2, code=409)
        self.assertEqual(self.issue(str(uuid4()), budget=2)["buyer_reference"], "KR-B2-0003")
        self.save({**first, "budget_id": 2}, code=409)
        self.save({**first, "buyer_reference": "other"}, code=409)
        saved = self.save(first)
        self.save(first, code=409)
        self.save({"version": 1, "buyer_reference": "B"}, saved["id"], 409)
        with self.sessions() as db:
            successor = db.get(Budget, 2)
            successor.previous_budget_id, successor.target_year = 1, today().year
            db.flush()
            follow_rules(db, today().year)
            db.commit()
            self.assertEqual(db.get(InboxBuyerReference, request).budget_id, 1)
            self.assertEqual([r.budget_id for r in matching_rules(db, None, first["buyer_reference"])], [2])
        self.save({"budget_id": 2, "buyer_reference": first["buyer_reference"], "active": False,
                   "version": 2}, saved["id"])
        self.assertTrue(any(r["generated"] for r in self.client.get(RULES).json()["items"]))

    def test_preview_includes_unselected_invoice_fields_without_saving_them(self):
        self.secretary()
        self.save({"budget_id": 2, "buyer_reference": "B", "sender": "mail@example.org"})
        body = {"budget_id": 1, "order_reference": "PO-01",
                "example": {"buyer_reference": "B", "sender": "Mail@example.org"}}
        result = self.client.post(RULES + "/preview", headers=self.origin, json=body)
        self.assertEqual([c["result"] for c in result.json()["cases"]], ["conflict", "match", "miss"])
        self.save(body, code=409)
        self.assertEqual(len(self.client.get(RULES).json()["items"]), 1)
        self.save({**body, "budget_id": 2})
        row = next(r for r in self.client.get(RULES).json()["items"] if r["order_reference"])
        self.assertIsNone(row["buyer_reference"])
        self.assertIsNone(row["sender"])

    def test_duplicates_are_stopped_on_create_edit_preview_and_reactivation(self):
        self.secretary()
        original = self.save({"buyer_reference": "BR-1", "sender": "one@example.org"})
        other = self.save({"buyer_reference": "BR-2"})
        duplicate = {"buyer_reference": " BR-1 ", "sender": "two@example.org", "budget_id": 2}
        self.save(duplicate, code=409)
        self.save({**duplicate, "version": 1}, other["id"], 409)
        result = self.client.post(RULES + "/preview", headers=self.origin, json=duplicate)
        self.assertIn("BT-10", result.json()["conflict"])
        self.save({"buyer_reference": "BR-1", "active": False, "version": 1}, original["id"])
        self.save(duplicate, code=409)
        self.save({"buyer_reference": "BR-1", "version": 2}, original["id"])
        specific = self.save({"order_reference": "PO", "seller_id": "S1"})
        self.save({"order_reference": "PO", "seller_id": "S2", "budget_id": 2})
        self.save({"order_reference": "PO"}, code=409)
        self.save({"order_reference": "PO", "seller_id": "S1", "active": False, "version": 1}, specific["id"])
        self.save({"order_reference": "PO", "seller_id": "S1", "budget_id": 2}, code=409)
        with self.sessions() as db:
            db.add(InboxRule(id="legacy", order_reference="PO", seller_id="S1", label="Before",
                             budget_id=2, created_at=test_mailbox.utcnow()))
            db.commit()
        self.save({"order_reference": "PO", "seller_id": "S1", "version": 2}, specific["id"], 409)

    def test_legacy_sender_and_placeholder_remain_paired(self):
        self.secretary()
        with self.sessions() as db:
            db.add(InboxRule(id="old", buyer_reference="NA", label="Before migration",
                             sender="mail@example.org", budget_id=1, created_at=test_mailbox.utcnow()))
            db.commit()
            self.assertEqual(len(matching_rules(db, "mail@example.org", "NA")), 1)
            self.assertFalse(matching_rules(db, "other@example.org", "NA"))
        self.save({"version": 1, "buyer_reference": "NA"}, "old", 422)
        self.save({"version": 1, "buyer_reference": "NA", "sender": "mail@example.org", "active": False}, "old")

    def test_order_alone_in_pdf_same_budget_and_conflicting_targets(self):
        self.secretary()
        self.save({"order_reference": "ABC"})
        # A legacy overlapping row can still exist after the update.
        with self.sessions() as db:
            db.add(InboxRule(id="legacy", order_reference="ABC", seller_id="L1", label="Before",
                             budget_id=1, created_at=test_mailbox.utcnow()))
            db.commit()
        config, lease, _ = acquire()

        def receive(metadata, partial=False, valid=True):
            async def check(data, filename):
                document = await test_mailbox.synthetic_document_check(data, filename)
                return replace(document, metadata=metadata, xml=b"<Invoice/>", report={**document.report,
                    "status": "gueltig" if valid else "ungueltig", "partial_profile": partial})
            with patch("core.mailbox_import.check_incoming", side_effect=check):
                msg = store(config, lease, str(uuid4()), self.source())
            with self.sessions() as db:
                return db.query(InboxDocument).filter_by(message_id=msg).one()

        data = {"bestellnummer": "ABC", "lieferant_id": "L1"}
        self.assertEqual(receive(data).budget_id, 1)
        self.assertEqual(receive({"bestellnummer": "ABC"}).budget_id, 1)
        self.assertIsNone(receive({"kundennummer": "ABC"}).budget_id)
        self.assertIsNone(receive(data, partial=True).budget_id)
        self.assertIsNone(receive(data, valid=False).budget_id)
        self.save({"budget_id": 2, "buyer_reference": "B"})
        from test_local_ai import AITests
        AITests.settings(self)
        with patch("core.mailbox_import.classify") as ai:
            conflict = receive({**data, "kundennummer": "B"})
            ai.assert_not_called()
        self.assertEqual((conflict.budget_id, conflict.status), (None, "new"))
        self.assertTrue(conflict.extracted["rule_conflict"])
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
