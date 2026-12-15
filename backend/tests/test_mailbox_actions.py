"""Message disposition, financial atomicity, current access and replayable moves."""
from datetime import timedelta
from email.message import EmailMessage
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import test_mailbox
from core.browser_sessions import utcnow
from core.mailbox_actions import process_one, imap_mark_read_and_move
from core.mailbox_connections import MailboxError
from core.mailbox_graph import GraphMailbox
from core.mailbox_import import acquire, store
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMessage, InboxMailboxAction, MailboxConfiguration
from models.user_org_unit import UserOrgUnit

INBOX = test_mailbox.INBOX


class MailboxActionTests(TestCase):
    setUpClass = classmethod(test_mailbox.MailboxTests.setUpClass.__func__)
    local_session = test_mailbox.MailboxTests.local_session
    source = test_mailbox.MailboxTests.source
    imported = test_mailbox.MailboxTests.imported

    def setUp(self):
        test_mailbox.MailboxTests.setUp(self)
        self.enterContext(patch("core.mailbox_actions.SessionLocal", self.sessions))

    def secretary(self):
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")

    def disposition(self, message_id, kind="spam", version=1):
        return self.client.post(INBOX + f"/messages/{message_id}/disposition", headers=self.origin,
            json={"version": version, "kind": kind, "reason": "Synthetic reviewed disposition"})

    def convert(self, document_id):
        return self.client.post(INBOX + f"/documents/{document_id}/invoice", headers=self.origin,
            json={"version": 1, "reviewed": True, "review_reason": "Checked synthetic document",
                  "invoice": {"invoice_number": "MAIL-ACTION", "supplier_name": "Synthetic", "description": "Checked",
                              "amount": "100.00", "budget_id": 1, "is_outgoing": False, "currency": "EUR"}})

    def test_irrelevant_hides_message_and_documents_but_keeps_original_without_remote_action(self):
        message_id, document_id = self.imported()
        self.secretary()
        self.assertEqual(self.disposition(message_id, "irrelevant").status_code, 200)
        self.assertEqual(self.client.get(INBOX + "/messages").json()["total"], 0)
        self.assertEqual(self.client.get(INBOX + "/messages?state=all").json()["total"], 1)
        self.assertEqual(self.client.get(INBOX + "/documents").json()["total"], 0)
        original = self.client.get(INBOX + f"/messages/{message_id}/original").content
        with self.sessions() as db:
            self.assertEqual(original, db.get(InboxMessage, message_id).raw_message)
            self.assertEqual(db.get(InboxDocument, document_id).status, "ignored")
            self.assertEqual(db.get(InboxMessage, message_id).version, 2)
            self.assertEqual(db.query(InboxMailboxAction).count(), 0)

    def test_no_attachment_mail_can_be_marked_fraud_and_only_secretariat_can_dispose(self):
        config, lease, _ = acquire()
        mail = EmailMessage()
        mail["Subject"] = "Synthetic question"
        mail.set_content("Synthetic message without attachments")
        message_id = store(config, lease, "empty", mail.as_bytes())
        self.local_session(roles=["treasurer"], username="treasurer", subject="treasurer")
        self.assertEqual(self.disposition(message_id, "fraud").status_code, 403)
        self.secretary()
        self.assertEqual(self.disposition(message_id, "fraud", version=2).status_code, 409)
        self.assertEqual(self.disposition(message_id, "fraud").status_code, 200)
        self.assertEqual(self.disposition(message_id, "fraud").status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.get(InboxMessage, message_id).status, "fraud")
            self.assertEqual(db.get(InboxMailboxAction, message_id).target, "Spam")

    def test_conversion_waits_for_all_attachments_and_then_enqueues_once(self):
        message_id, document_id = self.imported()
        second_id = str(uuid4())
        with self.sessions() as db:
            db.add(InboxDocument(id=second_id, message_id=message_id, filename="logo.bin", media_type="application/octet-stream",
                sha256="0" * 64, content=b"logo", status="quarantined", error_code="UNSUPPORTED_ATTACHMENT",
                created_at=utcnow(), modified_at=utcnow()))
            db.commit()
        self.secretary()
        self.assertEqual(self.convert(document_id).status_code, 201)
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMailboxAction).count(), 0)
        self.assertEqual(self.disposition(message_id).status_code, 409)
        result = self.client.post(INBOX + f"/documents/{second_id}/ignore", headers=self.origin,
                                  json={"version": 1, "reason": "Synthetic irrelevant logo"})
        self.assertEqual(result.status_code, 200, result.text)
        with self.sessions() as db:
            self.assertEqual(db.get(InboxMessage, message_id).status, "processed")
            self.assertEqual(db.get(InboxMailboxAction, message_id).target, "Bearbeitet")
        self.assertEqual(self.convert(document_id).status_code, 409)

    def test_failed_conversion_rolls_back_mailbox_intent_together_with_invoice(self):
        message_id, document_id = self.imported()
        self.secretary()
        from core.mailbox_actions import complete_message

        def fail_after_enqueue(db, message_id):
            complete_message(db, message_id)
            raise RuntimeError("Synthetic rollback after enqueue")

        with patch("api.inbox.complete_message", side_effect=fail_after_enqueue):
            response = self.convert(document_id)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        with self.sessions() as db:
            self.assertIsNone(db.get(InboxMailboxAction, message_id))
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.get(InboxMessage, message_id).status, "review")

    def test_mail_text_uses_current_invoice_budget_and_never_exposes_other_attachments(self):
        message_id, document_id = self.imported()
        self.secretary()
        invoice_id = self.convert(document_id).json()["invoice_id"]
        member = self.local_session(roles=[], username="member", subject="member")
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=member, org_unit_id=1, responsible=False))
            db.commit()
        doc_path = INBOX + f"/documents/{document_id}/message-text"
        path = INBOX + f"/invoices/{invoice_id}/message-text"
        self.assertEqual(self.client.get(path).status_code, 403)
        with self.sessions() as db:
            db.query(UserOrgUnit).filter_by(user_id=member).one().responsible = True
            db.commit()
        data = self.client.get(path)
        self.assertEqual(data.status_code, 200, data.text)
        self.assertIn("Private mail body", data.text)
        self.assertEqual(set(data.json()), {"subject", "sender", "preview_text", "imported_at"})
        self.assertEqual(self.client.get(doc_path).status_code, 200)
        self.assertEqual(self.client.get(INBOX + f"/messages/{message_id}").status_code, 403)
        self.assertEqual(self.client.get(INBOX + f"/messages/{message_id}/original").status_code, 403)
        with self.sessions() as db:
            db.get(Invoice, invoice_id).budget_id = 2
            db.commit()
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get(doc_path).status_code, 403)
        self.local_session(roles=["treasurer"], username="treasurer", subject="treasurer")
        self.assertEqual(self.client.get(path).status_code, 200)

    def test_worker_retries_errors_and_processes_only_the_original_active_source(self):
        message_id, _ = self.imported()
        self.secretary()
        self.assertEqual(self.disposition(message_id).status_code, 200)
        with self.sessions() as db:
            config = db.get(MailboxConfiguration, 1)
            config.active = {**self.active, "source_key": "another-source"}
            db.commit()
        with patch("core.mailbox_actions.GraphMailbox") as graph:
            self.assertFalse(process_one())
            graph.assert_not_called()
        with self.sessions() as db:
            db.get(MailboxConfiguration, 1).active = self.active
            db.commit()
        with patch("core.mailbox_actions.GraphMailbox.mark_read_and_move", side_effect=MailboxError("GRAPH_THROTTLED")):
            self.assertTrue(process_one())
            self.assertFalse(process_one())
        with self.sessions() as db:
            action = db.get(InboxMailboxAction, message_id)
            self.assertEqual((action.state, action.attempts), ("queued", 1))
            action.next_attempt_at = utcnow() - timedelta(seconds=1)
            db.commit()
        with patch("core.mailbox_actions.GraphMailbox.mark_read_and_move") as move:
            self.assertTrue(process_one())
            move.assert_called_once_with("RemoteID", "Spam")
            self.assertFalse(process_one())
        with self.sessions() as db:
            self.assertEqual(db.get(InboxMailboxAction, message_id).state, "done")

    def test_action_lease_blocks_double_worker_and_expired_lease_recovers(self):
        message_id, _ = self.imported()
        self.secretary()
        self.disposition(message_id)
        with self.sessions() as db:
            action = db.get(InboxMailboxAction, message_id)
            action.state, action.lease_id, action.lease_until = "running", "old", utcnow() + timedelta(minutes=1)
            db.commit()
        self.assertFalse(process_one())
        with self.sessions() as db:
            db.get(InboxMailboxAction, message_id).lease_until = utcnow() - timedelta(seconds=1)
            db.commit()
        with patch("core.mailbox_actions.GraphMailbox.mark_read_and_move", side_effect=MailboxError("GRAPH_NOT_FOUND")):
            self.assertTrue(process_one())
        detail = self.client.get(INBOX + f"/messages/{message_id}").json()
        self.assertEqual(detail["mailbox_action"]["state"], "failed")
        response = self.client.post(INBOX + f"/messages/{message_id}/retry-move", headers=self.origin,
                                   json={"version": detail["version"]})
        self.assertEqual(response.status_code, 200, response.text)


class MoveTransportTests(TestCase):
    def graph(self, values):
        client = GraphMailbox({"address": "invoices@example.org"})
        self.calls = self.enterContext(patch.object(client, "call", side_effect=[
            SimpleNamespace(body=json.dumps(value).encode()) for value in values]))
        return client

    def test_graph_creates_child_folder_marks_read_then_moves(self):
        client = self.graph([{"id": "inbox"}, {"value": []}, {"id": "target"},
            {"id": "stable", "parentFolderId": "inbox", "isRead": False}, {},
            {"id": "stable", "parentFolderId": "target"}])
        client.mark_read_and_move("stable", "Bearbeitet")
        calls = self.calls.call_args_list
        self.assertEqual(calls[2].kwargs["payload"], {"displayName": "Bearbeitet"})
        self.assertEqual(calls[4].kwargs["payload"], {"isRead": True})
        self.assertEqual(calls[5].kwargs["payload"], {"destinationId": "target"})

    def test_graph_lost_response_replay_does_not_move_again(self):
        client = self.graph([{"id": "inbox"}, {"value": [{"id": "target", "displayName": "Spam"}]},
                             {"id": "stable", "parentFolderId": "target", "isRead": True}])
        client.mark_read_and_move("stable", "Spam")
        self.assertTrue(all("method" not in call.kwargs for call in self.calls.call_args_list))

    def test_graph_refuses_ambiguous_folders_and_manually_moved_messages(self):
        client = self.graph([{"id": "inbox"}, {"value": [{"id": "a"}, {"id": "b"}]}])
        with self.assertRaises(MailboxError):
            client.mark_read_and_move("stable", "Spam")
        client = self.graph([{"id": "inbox"}, {"value": [{"id": "target", "displayName": "Spam"}]},
                             {"parentFolderId": "other", "isRead": False}])
        with self.assertRaisesRegex(MailboxError, ".*") as raised:
            client.mark_read_and_move("stable", "Spam")
        self.assertEqual(raised.exception.code, "MESSAGE_FOLDER_CHANGED")

    def imap(self):
        connection = Mock()
        connection.response.return_value = ("UIDVALIDITY", [b"19"])
        connection.capability.return_value = ("OK", [b"IMAP4rev1 MOVE UIDPLUS"])
        connection.uid.side_effect = [("OK", [b"1 (UID 7)"]), ("OK", []), ("OK", [])]
        connection.list.return_value = ("OK", [b'(\\Noselect) "." ""'])
        connection.status.return_value = ("OK", [])
        self.context = self.enterContext(patch("core.mailbox_actions.imap_connection"))
        self.context.return_value.__enter__.return_value = connection
        return connection

    def test_imap_uses_writable_connection_seen_and_uid_move_with_server_delimiter(self):
        connection = self.imap()
        connection.status.side_effect = [("NO", []), ("OK", [])]
        connection.create.return_value = ("OK", [])
        imap_mark_read_and_move({"imap_folder": "INBOX"}, "19:7", "Bearbeitet")
        self.context.assert_called_once_with({"imap_folder": "INBOX"}, readonly=False)
        connection.create.assert_called_once_with('"INBOX.Bearbeitet"')
        connection.uid.assert_any_call("STORE", "7", "+FLAGS.SILENT", r"(\Seen)")
        connection.uid.assert_any_call("MOVE", "7", '"INBOX.Bearbeitet"')
        connection.expunge.assert_not_called()

    def test_imap_changed_validity_missing_source_and_unsupported_move_never_touch_other_mail(self):
        for case, code in [("validity", "IMAP_UIDVALIDITY_CHANGED"), ("missing", "IMAP_MOVE_SOURCE_MISSING"),
                           ("capability", "IMAP_MOVE_UNSUPPORTED")]:
            with self.subTest(case=case):
                connection = self.imap()
                if case == "validity":
                    connection.response.return_value = ("UIDVALIDITY", [b"20"])
                elif case == "missing":
                    connection.uid.side_effect = [("OK", [None])]
                else:
                    connection.capability.return_value = ("OK", [b"IMAP4rev1"])
                with self.assertRaises(MailboxError) as raised:
                    imap_mark_read_and_move({"imap_folder": "INBOX"}, "19:7", "Spam")
                self.assertEqual(raised.exception.code, code)
                self.assertFalse(any(call.args[0] in {"STORE", "MOVE"} for call in connection.uid.call_args_list))
                connection.expunge.assert_not_called()
