"""Mailbox/admin/import contracts. No external tenant or email recipients."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
import hashlib
from email.message import EmailMessage
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import test_identity
from core.browser_sessions import utcnow
from core.budget_year import period, today
from core.mailbox_config import MailboxInput, from_input
from core.mailbox_import import acquire, poll_one, store
from core.mailbox_connections import MailboxError
from core.mailbox_mime import parse_incoming
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxDocument, InboxMessage, InboxRule, MailboxConfiguration, MailboxCursor
from models.mail_outbox import MailOutbox
from models.organizational_unit import OrganizationalUnit
from models.user_org_unit import UserOrgUnit
from models.workflows import Workflows
from workflows.mail import Mail
from core.incoming_documents import IncomingDocument


async def synthetic_document_check(data, filename):
    """Transport fixtures are not PDFs; validator contracts are tested separately."""
    xml = filename.endswith(".xml")
    return IncomingDocument(data, filename, ".xml" if xml else ".pdf", data if xml else None,
        {"kundennummer": "EXACT-123"} if xml else {},
        {"status": "gueltig" if xml else "nicht_unterstuetzt", "partial_profile": False,
         "input_sha256": hashlib.sha256(data).hexdigest()}, "synthetic")

ADMIN = "/api/v1/admin/mailbox"
INBOX = "/api/v1/inbox"


class MailboxTests(TestCase):
    local_session = test_identity.IdentityTests.local_session

    @classmethod
    def setUpClass(cls):
        test_identity.IdentityTests.setUpClass.__func__(cls)

    def setUp(self):
        test_identity.IdentityTests.setUp(self)
        self.enterContext(patch("core.mailbox_import.SessionLocal", self.sessions))
        self.enterContext(patch("app.mail_worker.SessionLocal", self.sessions))
        self.enterContext(patch("core.mailbox_import.check_incoming", side_effect=synthetic_document_check))
        self.enterContext(patch("api.inbox.check_incoming", side_effect=synthetic_document_check))
        self.admin_id = self.local_session(roles=["admin"])
        with self.sessions() as db:
            from process_fixture import install
            install(db, self.admin_id)
            db.commit()
        self.input = MailboxInput(kind="microsoft", label="Synthetic mailbox", address="invoices@example.org",
            tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret="synthetic-secret")
        self.active = from_input(self.input)
        with self.sessions() as db:
            db.add(MailboxConfiguration(id=1, revision=1, active=self.active))
            db.add(MailboxCursor(source_key=self.active["source_key"]))
            db.add_all([OrganizationalUnit(id=1, name="A"), OrganizationalUnit(id=2, name="B")])
            db.flush()
            for i in (1, 2):
                db.add(Budget(id=i, name=f"Budget {i}", org_unit_id=i, total_amount=1000, remaining_amount=1000,
                    outgoing_amount=0, start_date=period(today().year)[0], end_date=period(today().year)[1]))
            db.commit()

    def request(self, method, path, **body):
        revision = self.client.get(ADMIN).json()["revision"]
        return self.client.request(method, ADMIN + path, headers=self.origin, json={"revision": revision, **body})

    def source(self, xml=False):
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = "supplier@example.org", self.active["address"], "Synthetic"
        mail.set_content("Private mail body")
        data = b'''<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
          xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
          <cbc:BuyerReference>EXACT-123</cbc:BuyerReference></Invoice>''' if xml else b"%PDF-synthetic"
        mail.add_attachment(data, maintype="application", subtype="xml" if xml else "pdf",
                            filename="invoice.xml" if xml else "invoice.pdf")
        return mail.as_bytes()

    def imported(self, xml=False, remote="RemoteID"):
        config, lease, _ = acquire()
        message_id = store(config, lease, remote, self.source(xml))
        with self.sessions() as db:
            return message_id, db.query(InboxDocument).filter_by(message_id=message_id).one().id

    def test_navigation_counts_only_visible_open_mails_once_and_does_not_extend_idle_sessions(self):
        from models.identity import BrowserSession
        url = "/api/v1/workspace/counts"
        self.assertEqual(self.client.get(url).status_code, 403)  # Administration alone has no finance access.
        message_id, original_id = self.imported()
        member_id = self.local_session(roles=[], username="member", subject="member")
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=member_id, org_unit_id=1, responsible=False))
            original = db.get(InboxDocument, original_id)
            for index, (budget, status, related) in enumerate([
                (1, "assigned", None), (1, "assigned", None), (1, "assigned", original_id),
                (2, "assigned", None), (1, "converted", None), (1, "ignored", None),
            ]):
                db.add(InboxDocument(id=str(uuid4()), message_id=message_id, filename=f"demo-{index}.pdf",
                    media_type=original.media_type, sha256=original.sha256, content=original.content,
                    created_at=original.created_at, modified_at=original.modified_at,
                    budget_id=budget, status=status, related_to=related))
            db.commit()
            last_seen = {s.token_hash: s.last_seen_at for s in db.query(BrowserSession)}
        self.assertEqual(self.client.get(url).json(), {"tasks": 0, "inbox": 1})
        refreshed = self.client.get("/api/v1/workspace/refresh", params={"task_filter": "approval"})
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["tasks"]["counts"]["all"], 0)
        with self.sessions() as db:
            self.assertEqual({s.token_hash: s.last_seen_at for s in db.query(BrowserSession)}, last_seen)
            db.query(InboxDocument).filter_by(budget_id=1, status="assigned", related_to=None).update({"status": "ignored"})
            db.commit()
        self.assertEqual(self.client.get(url).json(), {"tasks": 0, "inbox": 0})
        with self.sessions() as db:
            db.query(UserOrgUnit).filter_by(user_id=member_id).delete()
            db.commit()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotIn("tasks", self.client.get("/api/v1/workspace/refresh").json())
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        self.assertEqual(self.client.get(url).json(), {"tasks": 0, "inbox": 1})

    def test_navigation_count_disappears_after_last_inbox_case_is_closed(self):
        _, doc_id = self.imported()
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        url = "/api/v1/workspace/counts"
        self.assertEqual(self.client.get(url).json()["inbox"], 1)
        self.assertEqual(self.client.get(INBOX + "/documents?group_by_mail=true").json()["total"], 1)
        self.assertEqual(self.client.get(url).json()["inbox"], 1)
        response = self.client.post(f"{INBOX}/documents/{doc_id}/ignore", headers=self.origin,
                                    json={"version": 1, "reason": "Synthetic test case"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get(url).json()["inbox"], 0)

    def test_admin_redacts_secrets_and_activation_requires_current_successful_test(self):
        result = self.request("put", "/candidate", mailbox=self.input.model_dump(mode="json"))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn("synthetic-secret", self.client.get(ADMIN).text)
        self.assertEqual(self.request("post", "/activate").status_code, 409)
        with patch("api.mailbox_admin.GraphMailbox.test", return_value={"message_sent": False}):
            self.assertEqual(self.request("post", "/candidate/test").status_code, 200)
        with patch("api.mailbox_admin.GraphMailbox.test", side_effect=MailboxError("GRAPH_AUTH_FAILED")):
            self.assertEqual(self.request("post", "/candidate/test").status_code, 422)
        self.assertEqual(self.request("post", "/activate").status_code, 409)
        with patch("api.mailbox_admin.GraphMailbox.test", return_value={"message_sent": False}):
            self.assertEqual(self.request("post", "/candidate/test").status_code, 200)
        tested = self.client.get(ADMIN).json()
        with self.sessions() as db:
            row = db.get(MailboxConfiguration, 1)
            row.tested_at = utcnow() - timedelta(hours=1)
            db.commit()
        self.assertEqual(self.request("post", "/activate").status_code, 409)
        with patch("api.mailbox_admin.GraphMailbox.test", return_value={"message_sent": False}):
            self.assertEqual(self.request("post", "/candidate/test").status_code, 200)
        self.assertEqual(self.client.post(ADMIN + "/activate", headers=self.origin,
                                        json={"revision": tested["revision"]}).status_code, 409)
        self.assertEqual(self.request("post", "/activate").status_code, 200)
        self.assertIsNone(self.client.get(ADMIN).json()["candidate"])
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        self.assertEqual(self.client.get(ADMIN).status_code, 403)

    def test_transport_change_cannot_reroute_queued_mail_without_explicit_confirmation(self):
        with self.sessions() as db:
            mail = Mail("Synthetic", text_body="Synthetic", db=db)
            mail.add_address("to", "recipient@example.org")
            mail.send()
            db.commit()
            queued = db.query(MailOutbox).one()
            self.assertEqual(queued.sender, self.active["address"])
            self.assertEqual(queued.transport_key, self.active["transport_key"])
            self.assertIn(queued.id.encode(), queued.message)
        value = self.input.model_dump(mode="json")
        value["client_id"] = str(uuid4())
        self.request("put", "/candidate", mailbox=value)
        with patch("api.mailbox_admin.GraphMailbox.test", return_value={}):
            self.request("post", "/candidate/test")
        self.assertEqual(self.request("post", "/activate").status_code, 409)
        self.assertEqual(self.request("post", "/activate", confirm_queued_migration=True).status_code, 200)

    def test_no_automatic_retry_after_graph_send_acknowledgement_is_lost(self):
        from app.mail_worker import deliver_one
        with self.sessions() as db:
            mail = Mail("Synthetic", text_body="Synthetic", db=db)
            mail.add_address("to", "recipient@example.org")
            mail.send()
            db.commit()
        def send(_, __, progress):
            progress({"provider_message_id": "ImmutableID", "phase": "send_requested"})
            raise TimeoutError("private remote response")
        with patch("app.mail_worker.GraphMailbox.send", side_effect=send) as sending:
            self.assertTrue(deliver_one())
            self.assertFalse(deliver_one())
        self.assertEqual(sending.call_count, 1)
        with self.sessions() as db:
            mail = db.query(MailOutbox).one()
            self.assertEqual(mail.state, "uncertain")
            self.assertEqual(mail.attempt_count, 1)
            self.assertEqual(mail.provider_reference["provider_message_id"], "ImmutableID")
            self.assertNotIn("private", mail.error_code)
        self.local_session(roles=["treasurer"], username="treasurer", subject="treasurer")
        body = {"attempt_id": mail.attempt_id, "action": "retry", "reason": "Checked external sent folder",
                "confirmed_external_check": False}
        self.assertEqual(self.client.post(f"/api/v1/mail-outbox/{mail.id}/resolve", headers=self.origin, json=body).status_code, 422)
        body["confirmed_external_check"] = True
        self.assertEqual(self.client.post(f"/api/v1/mail-outbox/{mail.id}/resolve", headers=self.origin, json=body).status_code, 200)
        with patch("app.mail_worker.GraphMailbox.send", return_value={"provider_message_id": "NewID", "accepted": True}):
            self.assertTrue(deliver_one())
        with self.sessions() as db:
            self.assertEqual(db.get(MailOutbox, mail.id).state, "sent")
            self.assertEqual(db.get(MailOutbox, mail.id).attempt_count, 2)

    def test_replayed_graph_page_preserves_one_original_and_encrypted_cursor(self):
        raw = self.source()
        cursor = "https://graph.microsoft.com/v1.0/users/invoices%40example.org/mailFolders/inbox/messages/delta?$deltatoken=opaque"
        with patch("core.mailbox_import.GraphMailbox.delta_page", return_value=([{"id": "ID"}], cursor, True)), \
                patch("core.mailbox_import.GraphMailbox.mime", return_value=raw):
            self.assertTrue(poll_one())
            with self.sessions() as db:
                row = db.get(MailboxCursor, self.active["source_key"])
                self.assertNotIn("opaque", row.cursor_encrypted)
                row.next_poll_at = None
                db.commit()
            self.assertTrue(poll_one())
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMessage).count(), 1)
            self.assertEqual(db.query(InboxDocument).count(), 1)
            self.assertEqual(db.query(InboxMessage).one().raw_message, raw)

    def test_lease_and_config_changes_prevent_stale_worker_writes(self):
        config, lease, _ = acquire()
        self.assertIsNone(acquire())
        with self.sessions() as db:
            row = db.get(MailboxConfiguration, 1)
            row.active = {**row.active, "revision": str(uuid4())}
            db.commit()
        with self.assertRaises(MailboxError):
            store(config, lease, "late", self.source())
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMessage).count(), 0)

    def test_unassigned_and_message_body_are_secretariat_only_and_rules_do_not_approve(self):
        with self.sessions() as db:
            db.add(InboxRule(id=str(uuid4()), label="Synthetic", sender="supplier@example.org",
                buyer_reference="EXACT-123", budget_id=1, active=True, version=1, created_at=utcnow()))
            db.commit()
        message_id, document_id = self.imported(xml=True)
        member_id = self.local_session(roles=[], username="member", subject="member")
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=member_id, org_unit_id=1, responsible=False))
            db.commit()
        result = self.client.get(INBOX + "/documents").json()
        self.assertEqual(result["items"][0]["status"], "assigned")
        self.assertIsNone(result["items"][0]["message_id"])
        self.assertEqual(self.client.get(INBOX + f"/messages/{message_id}").status_code, 403)
        self.assertEqual(self.client.get(INBOX + f"/messages/{message_id}/original").status_code, 403)
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.query(Workflows).count(), 0)
            row = db.get(InboxDocument, document_id)
            row.budget_id, row.status = None, "new"
            db.commit()
        self.assertEqual(self.client.get(INBOX + "/documents").json()["total"], 0)
        self.assertEqual(self.client.get(INBOX + f"/documents/{document_id}/file").status_code, 404)
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        self.assertEqual(self.client.get(INBOX + "/documents").json()["total"], 1)
        self.assertIn("Private mail body", self.client.get(INBOX + f"/messages/{message_id}").text)

    def test_mailbox_conversion_enforces_signed_capture_fields(self):
        from test_incoming_policy import publish, IBAN
        with self.sessions() as db:
            publish(db, ['iban'], self.admin_id)
        _, document_id = self.imported()
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        body = {'version': 1, 'reviewed': True, 'review_reason': 'Synthetic original reviewed.',
            'invoice': {'invoice_number': 'REQUIRED', 'supplier_name': 'Synthetic', 'description': 'Checked',
                        'amount': '100.00', 'budget_id': 1, 'is_outgoing': False, 'currency': 'EUR'}}
        path = INBOX + f'/documents/{document_id}/invoice'
        result = self.client.post(path, headers=self.origin, json=body)
        self.assertEqual(result.status_code, 422, result.text)
        self.assertIn('iban', result.json()['detail']['field_errors'])
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.get(InboxDocument, document_id).status, 'new')
            self.assertEqual(db.get(Budget, 1).remaining_amount, 1000)
        body['invoice']['iban'] = IBAN
        result = self.client.post(path, headers=self.origin, json=body)
        self.assertEqual(result.status_code, 201, result.text)

    def test_standalone_credit_from_mail_keeps_original_and_requires_approval(self):
        _, document_id = self.imported()
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        body = dict(version=1, reviewed=True, review_reason='Original geprüft', is_supplier_credit=True,
                    invoice=dict(invoice_number='MAIL-GS-1', supplier_name='DRK Musterstadt',
                                 description='Sanitätsdienst', amount='100.00', budget_id=1,
                                 is_outgoing=False, currency='EUR'))
        path = INBOX + f'/documents/{document_id}/invoice'
        result = self.client.post(path, headers=self.origin, json=body)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(self.client.post(path, headers=self.origin, json=body).status_code, 409)
        with self.sessions() as db:
            invoice = db.get(Invoice, result.json()['invoice_id'])
            self.assertTrue(invoice.is_supplier_credit)
            self.assertFalse(invoice.expense_reduction)
            self.assertEqual(invoice.file_blob, b'%PDF-synthetic')
            self.assertFalse(any(step.completed for step in invoice.workflows))
            self.assertEqual(db.get(Budget, 1).remaining_amount, 1000)
            self.assertEqual(db.get(InboxDocument, document_id).invoice_id, invoice.id)

    def test_invoice_conversion_is_atomic_and_cannot_double_reserve_budget(self):
        _, document_id = self.imported()
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        body = {"version": 1, "reviewed": True, "review_reason": "Synthetic original reviewed.",
                "invoice": {"invoice_number": "MAIL-1", "supplier_name": "Synthetic supplier", "description": "Reviewed synthetic invoice",
            "amount": "100.00", "budget_id": 1, "is_outgoing": False, "currency": "EUR"}}
        with patch("api.invoices.Workflow.init", side_effect=RuntimeError("simulated database failure")):
            response = self.client.post(INBOX + f"/documents/{document_id}/invoice", headers=self.origin, json=body)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()['request_id'], response.headers['x-request-id'])
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.get(Budget, 1).remaining_amount, 1000)
            self.assertEqual(db.get(InboxDocument, document_id).status, "new")
        result = self.client.post(INBOX + f"/documents/{document_id}/invoice", headers=self.origin, json=body)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(self.client.post(INBOX + f"/documents/{document_id}/invoice", headers=self.origin, json=body).status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 900)
            invoice = db.query(Invoice).one()
            self.assertEqual(invoice.file_blob, b"%PDF-synthetic")
            self.assertFalse(any(step.completed for step in invoice.workflows))

    def test_inbox_clarification_keeps_mail_open_for_finance(self):
        _, document_id = self.imported()
        member = self.local_session(roles=[], username='member', subject='member')
        with self.sessions() as db:
            db.add(UserOrgUnit(user_id=member, org_unit_id=1))
            row = db.get(InboxDocument, document_id)
            row.budget_id, row.status = 1, 'assigned'
            db.commit()
        url = INBOX + '/documents/' + document_id
        note = {'version': 1, 'reason': 'Bitte zweiten Beleg prüfen.'}
        response = self.client.post(url+'/duplicate-request', headers=self.origin, json=note)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.post(url+'/duplicate-request', headers=self.origin, json=note).status_code, 409)
        body = dict(version=2, reviewed=True, review_reason='Original kontrolliert', invoice=dict(
            invoice_number='M-1', supplier_name='Example', description='Synthetic',
            amount='100.00', budget_id=1, is_outgoing=False, currency='EUR'))
        self.assertEqual(self.client.post(url+'/invoice', headers=self.origin, json=body).status_code, 409)
        queue = INBOX + '/documents?group_by_mail=true'
        self.assertIsNone(self.client.get(queue).json()['items'][0]['duplicate_request']['reason'])
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        inbox = self.client.get(queue).json()
        self.assertEqual(inbox['duplicate_requests'][0]['document_id'], document_id)
        self.assertEqual(inbox['items'][0]['duplicate_request']['reason'], note['reason'])
        self.assertEqual(self.client.post(url+'/ignore', headers=self.origin, json=note | {'version': 2}).status_code, 200)
        self.assertEqual(self.client.get(queue).json()['duplicate_requests'], [])
        self.assertEqual(self.client.get('/api/v1/workspace/counts').json()['inbox'], 0)

    def test_plain_pdf_and_earlier_xml_require_review_and_preserve_it_after_capture(self):
        from models.invoice import InvoiceStatus
        _, document_id = self.imported()
        self.local_session(roles=['secretary'], username='secretary', subject='secretary')
        values = dict(invoice_number='MAIL-4', supplier_name='Example Supplier', description='Synthetic',
                      amount='100.00', budget_id=1, is_outgoing=False, currency='EUR')
        with self.sessions() as db:
            row = db.get(InboxDocument, document_id)
            row.extracted = dict(pdf_hints=values)
            prior = Invoice(**(values | {'amount': 120}), xml_blob=b'<Invoice/>', vat_id='DE123456789',
                status=InvoiceStatus.REJECTED, is_archived=True)
            db.add(prior)
            db.commit()
            previous_id = prior.id
        item = self.client.get(INBOX+'/documents?group_by_mail=true').json()['groups'][0]['items'][0]
        self.assertEqual(item['duplicate_check']['matches'][0]['id'], previous_id)
        url = INBOX + f'/documents/{document_id}/invoice'
        body = dict(version=1, reviewed=True, review_reason='Original kontrolliert', invoice=values)
        self.assertEqual(self.client.post(url, headers=self.origin, json=body).status_code, 409)
        report = self.client.post('/api/v1/incoming-e-invoices/duplicate-check', headers=self.origin,
            json=dict(**values, document_id=document_id)).json()['report']
        body['duplicate_decision'] = dict(kind='correction', fingerprint=report['fingerprint'],
                                           reason='Betrag vom Lieferanten korrigiert')
        response = self.client.post(url, headers=self.origin, json=body)
        self.assertEqual(response.status_code, 201, response.text)
        detail = self.client.get('/api/v1/invoices/'+response.json()['invoice_id']).json()
        self.assertFalse(detail['duplicate_check']['blocked'])
        self.assertEqual(detail['duplicate_check']['review']['kind'], 'correction')
        self.assertEqual(detail['duplicate_check']['matches'][0]['id'], previous_id)
        with self.sessions() as db:
            self.assertEqual(db.get(Budget, 1).remaining_amount, 900)

    def test_pdf_conversion_assigns_budget_shares_before_the_first_approval(self):
        with patch("core.mailbox_import.parse_message", side_effect=parse_incoming):
            _, document_id = self.imported()
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        result = self.client.post(INBOX + f"/documents/{document_id}/invoice", headers=self.origin, json={
            "version": 1, "reviewed": True, "review_reason": "Synthetic original reviewed.",
            "invoice": {"invoice_number": "MAIL-SPLIT", "supplier_name": "Synthetic supplier", "description": "Reviewed invoice",
                "amount": "100.00", "budget_id": 1, "is_outgoing": False, "currency": "EUR", "payment_method": "direct_debit",
                "budget_distribution": [{"position": "manual:fuel", "description": "Fuel", "amount": "60.00",
                    "shares": [{"budget_id": 1, "amount": "20.00"}, {"budget_id": 2, "amount": "40.00"}]}]}})
        self.assertEqual(result.status_code, 201, result.text)
        invoice_id = result.json()["invoice_id"]
        with self.sessions() as db:
            invoice = db.get(Invoice, invoice_id)
            self.assertEqual({a.budget_id: a.amount for a in invoice.budget_allocations}, {1: Decimal("60"), 2: Decimal("40")})
            self.assertEqual(db.get(Budget, 1).remaining_amount, Decimal("940"))
            self.assertEqual(db.get(Budget, 2).remaining_amount, Decimal("960"))
            self.assertEqual(db.get(InboxDocument, document_id).invoice_id, invoice_id)

        path = f"/api/v1/workflows/invoice/{invoice_id}"
        for budget_id in (2, 1):
            user = self.local_session(roles=[], username=f"owner-{budget_id}", subject=f"owner-{budget_id}")
            with self.sessions() as db:
                db.add(UserOrgUnit(user_id=user, org_unit_id=budget_id, responsible=True))
                db.commit()
            invoice = self.client.get(f"/api/v1/invoices/{invoice_id}")
            self.assertEqual(invoice.status_code, 200, invoice.text)
            steps = self.client.get(path)
            self.assertEqual(steps.status_code, 200, steps.text)
            step = next(s for s in steps.json() if not s["completed"])
            self.assertIn(step["step_id"], {"BUDGET_APPROVAL", "BUDGET_ALLOCATION_APPROVAL"})
            response = self.client.post(path + "/execute", headers=self.origin, json={
                "expected_invoice_version": invoice.json()["version"], "expected_step_id": step["step_id"],
                "expected_step_position": step["step_position"]})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["completed"], budget_id == 1)

    def test_structured_conversion_checks_distributed_positions_against_original(self):
        async def checked_with_position(data, filename):
            checked = await synthetic_document_check(data, filename)
            return replace(checked, metadata={**checked.metadata, "posten": [{
                "positionsnummer": "1", "positions_gesamtpreis_netto": "60.00"}]})

        with patch("core.mailbox_import.parse_message", side_effect=parse_incoming), \
                patch("core.mailbox_import.check_incoming", side_effect=checked_with_position):
            _, document_id = self.imported(xml=True)
        self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        position = {"position": "1", "description": "Synthetic position", "amount": "50.00",
                    "shares": [{"budget_id": 2, "amount": "50.00"}]}
        body = {"version": 1, "reviewed": True, "invoice": {"invoice_number": "MAIL-STRUCTURED-SPLIT",
            "supplier_name": "Synthetic supplier", "description": "Reviewed invoice", "amount": "100.00",
            "budget_id": 1, "is_outgoing": False, "currency": "EUR", "budget_distribution": [position]}}
        path = INBOX + f"/documents/{document_id}/invoice"
        with patch("api.inbox.check_incoming", side_effect=checked_with_position):
            response = self.client.post(path, headers=self.origin, json=body)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIn("weicht vom Rechnungsoriginal ab", response.json()["detail"])
            position["amount"] = position["shares"][0]["amount"] = "60.00"
            response = self.client.post(path, headers=self.origin, json=body)
            self.assertEqual(response.status_code, 201, response.text)

    def test_unavailable_validation_keeps_original_for_secretariat_and_does_not_assign(self):
        from fastapi import HTTPException
        with self.sessions() as db:
            db.add(InboxRule(id=str(uuid4()), label="Synthetic", sender="supplier@example.org",
                buyer_reference="EXACT-123", budget_id=1, active=True, version=1, created_at=utcnow()))
            db.commit()
        with patch("core.mailbox_import.check_incoming", side_effect=HTTPException(503, "Unavailable")):
            message_id, document_id = self.imported(xml=True)
        with self.sessions() as db:
            doc = db.get(InboxDocument, document_id)
            self.assertIsNone(doc.budget_id)
            self.assertEqual(doc.status, "new")
            self.assertEqual(doc.extracted["validation_error"], "DOCUMENT_CHECK_UNAVAILABLE")
            self.assertTrue(db.get(InboxMessage, message_id).raw_message)
            self.assertEqual(db.query(Invoice).count(), 0)

    def test_document_preview_rechecks_scope_after_worker_finishes(self):
        _, document_id = self.imported()
        user_id = self.local_session(roles=["secretary"], username="secretary", subject="secretary")
        async def revoke(data, filename):
            result = await synthetic_document_check(data, filename)
            from models.user import User
            with self.sessions() as db:
                db.get(User, user_id).is_active = False
                db.commit()
            return result
        with patch("core.incoming_check_cache.read", return_value=None), patch("api.inbox.check_incoming", side_effect=revoke):
            response = self.client.post(INBOX + f"/documents/{document_id}/preview",
                                         headers=self.origin, json={"version": 1})
        self.assertIn(response.status_code, {401, 403})

    def test_imap_bounded_uid_checkpoint_does_not_mark_messages_read(self):
        from core.mailbox_import import imap_page
        config, lease, _ = acquire()
        server = Mock()
        server.response.side_effect = lambda name: (name, [b"123" if name == "UIDVALIDITY" else b"3"])
        raw = self.source()
        def uid(command, *args):
            if command == "SEARCH":
                return "OK", [b"1 2"]
            if args[1] == "(UID RFC822.SIZE)":
                return "OK", [f"1 (UID {args[0]} RFC822.SIZE {len(raw)})".encode()]
            self.assertEqual(args[1], "(UID BODY.PEEK[])")
            return "OK", [(f"1 (UID {args[0]} BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        server.uid.side_effect = uid
        with patch("core.mailbox_import.imap_connection") as connection:
            connection.return_value.__enter__.return_value = server
            checkpoint, complete = imap_page(config, lease, {"validity": 12, "last_uid": 999})
        self.assertEqual(checkpoint, {"validity": 123, "last_uid": 2})
        self.assertTrue(complete)
        self.assertEqual(server.uid.call_args_list[0].args[3], "1:2")
        with self.sessions() as db:
            self.assertEqual(db.query(InboxMessage).count(), 2)
