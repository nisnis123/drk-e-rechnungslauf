"""Mailbox transport contracts: no real Microsoft tenant or external SMTP server."""
import json
import smtplib
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
from pydantic import ValidationError

from core.config import settings
from core.mailbox_config import MailboxInput, from_input, public_config
from core.mailbox_connections import (
    MailboxError, PinnedIMAP, PinnedSMTPSSL, imap_connection, imap_folder, resolve_public, smtp_connection,
)
from core.mailbox_graph import GraphMailbox
from core.outbound_http import HttpResponse, OutboundError
from core.secrets import decrypt


class MailboxTransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(settings, "CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode()))
        self.enterContext(patch.object(settings, "MAIL_ALLOWED_PRIVATE_HOSTS", []))
        self.microsoft = MailboxInput(kind="microsoft", label="Synthetic mailbox", address="invoices@example.org",
                                     tenant_id=str(uuid4()), client_id=str(uuid4()), client_secret="synthetic-client-secret")
        self.imap = MailboxInput(kind="imap_smtp", label="Synthetic mailbox", address="invoices@example.org",
            imap_host="imap.example.org", imap_user="invoices@example.org", imap_password="synthetic-imap-password",
            smtp_host="smtp.example.org", smtp_user="invoices@example.org", smtp_password="synthetic-smtp-password")

    def graph(self):
        client = GraphMailbox(from_input(self.microsoft))
        self.enterContext(patch.object(client, "token", return_value="synthetic-access-token"))
        return client

    def test_secrets_encrypted_redacted_and_retained_only_for_same_credential_target(self):
        config = from_input(self.imap)
        self.assertNotIn("synthetic-imap-password", json.dumps(config))
        self.assertEqual(decrypt(config["imap_password_encrypted"]), "synthetic-imap-password")
        public = public_config(config)
        self.assertTrue(public["imap_password_configured"])
        self.assertFalse(any(key.endswith("_encrypted") for key in public))
        changed = self.imap.model_copy(update={"imap_password": None, "smtp_password": None})
        rotated = from_input(changed, config)
        self.assertEqual(rotated["source_key"], config["source_key"])
        self.assertEqual(rotated["transport_key"], config["transport_key"])
        self.assertEqual(rotated["imap_password_encrypted"], config["imap_password_encrypted"])
        with self.assertRaises(ValueError):
            from_input(changed.model_copy(update={"imap_host": "other.example.org"}), config)
        with self.assertRaises(ValueError):
            from_input(self.microsoft.model_copy(update={"client_secret": None, "tenant_id": str(uuid4())}),
                       from_input(self.microsoft))

    def test_malformed_configuration_and_imap_command_injection_rejected(self):
        original = self.imap.model_dump()
        for change in [{"imap_host": "https://imap.example.org"}, {"smtp_host": "host:587"},
                       {"imap_host": "user@host"}, {"imap_folder": 'INBOX\r\nDELETE x'},
                       {"imap_user": "u\np"}, {"imap_password": "p\r\nLOGOUT"},
                       {"smtp_security": "none"}, {"address": "x@example.org\r\nBcc:other@example.org"}]:
            with self.subTest(change=list(change)), self.assertRaises(ValidationError):
                MailboxInput(**{**original, **change})
        self.assertEqual(imap_folder('A " & B'), '"A \\" &- B"')
        self.assertEqual(imap_folder("Entwürfe"), '"Entw&APw-rfe"')

    def test_private_mixed_ipv6_and_reserved_dns_fail_closed(self):
        for addresses in [["127.0.0.1"], ["169.254.169.254"], ["::1"], ["8.8.8.8", "10.0.0.1"]]:
            with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", (ip, 993)) for ip in addresses]), \
                    self.assertRaises(MailboxError):
                resolve_public("imap.example.org", 993)
        with patch.object(settings, "MAIL_ALLOWED_PRIVATE_HOSTS", ["imap.example.org"]), \
                patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 993))]):
            self.assertEqual(resolve_public("imap.example.org", 993), "10.0.0.1")
            with self.assertRaises(MailboxError):
                resolve_public("other.example.org", 993)

    def test_smtp_socket_pinned_and_tls_keeps_original_hostname(self):
        raw, context = Mock(), Mock()
        smtp = object.__new__(PinnedSMTPSSL)
        smtp.pinned_ip, smtp.tls_context = "8.8.8.8", context
        with patch("socket.create_connection", return_value=raw) as connect:
            smtp._get_socket("smtp.example.org", 465, 20)
        connect.assert_called_once_with(("8.8.8.8", 465), 20)
        context.wrap_socket.assert_called_once_with(raw, server_hostname="smtp.example.org")
        imap = object.__new__(PinnedIMAP)
        imap.pinned_ip, imap.host, imap.port, imap.ssl_context = "8.8.4.4", "imap.example.org", 993, context
        context.reset_mock()
        with patch("socket.create_connection", return_value=raw) as connect:
            imap._create_socket(20)
        connect.assert_called_once_with(("8.8.4.4", 993), 20)
        context.wrap_socket.assert_called_once_with(raw, server_hostname="imap.example.org")

    def test_starttls_is_required_before_credentials(self):
        server = Mock()
        server.starttls.side_effect = smtplib.SMTPNotSupportedError("STARTTLS unavailable")
        with patch("core.mailbox_connections.resolve_public", return_value="8.8.8.8"), \
                patch("core.mailbox_connections.PinnedSMTP", return_value=server), self.assertRaises(MailboxError):
            with smtp_connection(from_input(self.imap)):
                self.fail("Unsafe SMTP connection was exposed")
        server.login.assert_not_called()
        server.close.assert_called_once()

    def test_imap_is_readonly_and_oversized_literal_is_rejected_before_read(self):
        server = Mock()
        server.select.return_value = ("OK", [b"5"])
        with patch("core.mailbox_connections.resolve_public", return_value="8.8.8.8"), \
                patch("core.mailbox_connections.PinnedIMAP", return_value=server):
            with imap_connection(from_input(self.imap)) as connected:
                self.assertIs(connected, server)
        server.select.assert_called_once_with('"INBOX"', readonly=True)
        server.shutdown.assert_called_once()
        imap = object.__new__(PinnedIMAP)
        with patch("imaplib.IMAP4_SSL.read") as read:
            with self.assertRaises(MailboxError):
                imap.read(settings.MAX_MAIL_MESSAGE_SIZE + 1)
            read.assert_not_called()

    def test_graph_uses_fixed_tenant_app_only_token_and_memory_cache(self):
        config = from_input(self.microsoft)
        client = GraphMailbox(config)
        with patch("core.mailbox_graph.request_json", return_value={
            "access_token": "synthetic-access-token", "expires_in": 3600}) as request:
            self.assertEqual(client.token(), client.token())
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0],
                         f'https://login.microsoftonline.com/{config["tenant_id"]}/oauth2/v2.0/token')
        self.assertEqual(request.call_args.kwargs["form"]["grant_type"], "client_credentials")
        self.assertEqual(request.call_args.kwargs["form"]["scope"], "https://graph.microsoft.com/.default")

    def test_graph_delta_rejects_foreign_origin_mailbox_and_endpoint_before_network(self):
        client = self.graph()
        for url in ["https://evil.example/token", "http://graph.microsoft.com" + client.delta_path,
                    "https://graph.microsoft.com:444" + client.delta_path,
                    "https://graph.microsoft.com/v1.0/users/other%40example.org/mailFolders/inbox/messages/delta",
                    "https://graph.microsoft.com" + client.prefix + "/sendMail",
                    "https://user@graph.microsoft.com" + client.delta_path]:
            with self.subTest(url=url), patch("core.mailbox_graph.request_bytes") as request, self.assertRaises(MailboxError):
                client.delta_page(url)
            request.assert_not_called()

    def test_graph_delta_preserves_cursor_and_immutable_id_preference(self):
        client = self.graph()
        cursor = "https://graph.microsoft.com" + client.delta_path + "?$deltatoken=opaque%2Bvalue"
        body = json.dumps({"value": [{"id": "CaseSensitive-ID"}], "@odata.deltaLink": cursor}).encode()
        with patch("core.mailbox_graph.request_bytes", return_value=HttpResponse(200, {}, body)) as request:
            messages, result_cursor, complete = client.delta_page()
        self.assertTrue(complete)
        self.assertEqual(result_cursor, cursor)
        self.assertEqual(messages[0]["id"], "CaseSensitive-ID")
        self.assertIn('IdType="ImmutableId"', request.call_args.kwargs["headers"]["Prefer"])
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer synthetic-access-token")
        self.assertIn("receivedDateTime", request.call_args.args[0])

    def test_graph_errors_are_typed_without_remote_content(self):
        client = self.graph()
        for status, code in [(410, "GRAPH_CURSOR_EXPIRED"), (404, "GRAPH_NOT_FOUND"),
                             (429, "GRAPH_THROTTLED"), (403, "GRAPH_ACCESS_DENIED")]:
            with patch("core.mailbox_graph.request_bytes",
                       side_effect=OutboundError("sensitive remote body", status_code=status)):
                with self.assertRaises(MailboxError) as caught:
                    client.mime("MessageID")
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("sensitive", str(caught.exception))

    def test_graph_delta_accepts_odata_and_encoded_resource_spellings(self):
        for path in ["/v1.0/users('invoices%40example.org')/mailfolders('inbox')/messages/delta",
                     '/v1.0/users/INVOICES@example.org/mailfolders/inbox/messages/delta',
                     '/v1.0/users%28%27invoices%40example.org%27%29/mailFolders%28%27inbox%27%29/messages/delta']:
            with self.subTest(path=path):
                client = self.graph()
                cursor = 'https://graph.microsoft.com' + path + '?$skiptoken=opaque%2Bvalue%3D'
                with patch('core.mailbox_graph.request_bytes', return_value=HttpResponse(200, {},
                        json.dumps({'value': [], '@odata.deltaLink': cursor}).encode())) as request:
                    client.delta_page(cursor)
                self.assertEqual(request.call_args.args[0], cursor)

    def test_graph_delta_resolves_canonical_inbox_and_mailbox_once(self):
        client = self.graph()
        mailbox, folder = str(uuid4()), 'AQMkCaseSensitive+ID/with=='
        from urllib.parse import quote
        resource = f"https://graph.microsoft.com/v1.0/users('{mailbox}')/mailFolders('{quote(folder, safe='')}')"
        cursor = resource + '/messages/delta?$deltatoken=opaque%2Bvalue'
        replies = [HttpResponse(200, {}, json.dumps({'id': folder, '@odata.id': resource}).encode()),
                   HttpResponse(200, {}, json.dumps({'value': [], '@odata.deltaLink': cursor}).encode())]
        with patch('core.mailbox_graph.request_bytes', side_effect=replies) as request:
            self.assertEqual(client.delta_page(cursor), ([], cursor, True))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0].args[0], 'https://graph.microsoft.com' + client.prefix + '/mailFolders/inbox?$select=id')
        self.assertIn('odata.metadata=full', request.call_args_list[0].kwargs['headers']['Accept'])
        self.assertEqual(request.call_args_list[1].args[0], cursor)

    def test_graph_delta_foreign_folder_or_object_id_never_receives_token(self):
        from urllib.parse import quote
        for mailbox, folder in [('invoices@example.org', 'ForeignFolder'), (str(uuid4()), 'KnownFolder'),
                                ('invoices@example.org', 'knownfolder')]:
            client = self.graph()
            cursor = f"https://graph.microsoft.com/v1.0/users('{quote(mailbox)}')/mailFolders('{folder}')/messages/delta?$deltatoken=x"
            with patch('core.mailbox_graph.request_bytes', return_value=HttpResponse(200, {}, b'{"id":"KnownFolder"}')) as request, self.assertRaises(MailboxError):
                client.delta_page(cursor)
            # Only a read of our configured inbox; never the untrusted target.
            request.assert_called_once()
            self.assertEqual(request.call_args.args[0], 'https://graph.microsoft.com' + client.prefix + '/mailFolders/inbox?$select=id')

    def test_graph_inbox_id_without_optional_odata_metadata(self):
        client = self.graph()
        cursor = "https://graph.microsoft.com/v1.0/users('invoices@example.org')/mailFolders('KnownFolder')/messages/delta?$skiptoken=opaque"
        with patch('core.mailbox_graph.request_bytes', side_effect=[HttpResponse(200, {}, b'{"id":"KnownFolder"}'),
                HttpResponse(200, {}, json.dumps({'value': [], '@odata.deltaLink': cursor}).encode())]) as request:
            self.assertEqual(client.delta_page(cursor), ([], cursor, True))
        self.assertEqual(request.call_args.args[0], cursor)

    def test_graph_large_attachment_upload_never_sends_graph_token_to_upload_url(self):
        client = self.graph()
        upload = "https://outlook.office.com/api/v2.0/Users('x')/Messages('x')/AttachmentSessions('x')?authtoken=opaque"
        requests, progress = [], []
        content = b"x" * (3 * 1024 * 1024 + 1)

        def respond(url, **kwargs):
            requests.append((url, kwargs))
            if url.endswith("/messages"):
                return HttpResponse(201, {}, b'{"id":"DraftID"}')
            if url.endswith("/attachments/createUploadSession"):
                return HttpResponse(201, {}, json.dumps({"uploadUrl": upload}).encode())
            if url == upload:
                self.assertNotIn("Authorization", kwargs["headers"])
                if kwargs["headers"]["Content-Range"].startswith("bytes 0-"):
                    return HttpResponse(200, {}, json.dumps({"nextExpectedRanges": [str(3 * 1024 * 1024)]}).encode())
                return HttpResponse(201, {}, b"")
            if url.endswith("/send"):
                self.assertEqual(progress[-1]["phase"], "send_requested")
                return HttpResponse(202, {}, b"")
            self.fail("Unexpected request")

        with patch("core.mailbox_graph.request_bytes", side_effect=respond):
            result = client.send({"subject": "Synthetic"}, [
                {"name": "test.pdf", "content_type": "application/pdf", "content": content}], progress.append)
        self.assertTrue(result["accepted"])
        self.assertEqual(progress[0], {"provider_message_id": "DraftID", "phase": "draft_created"})
        self.assertEqual(sum(url.endswith("/send") for url, _ in requests), 1)

    def test_graph_lost_send_response_is_not_retried(self):
        client = self.graph()
        calls = []

        def respond(url, **kwargs):
            calls.append(url)
            if url.endswith("/messages"):
                return HttpResponse(201, {}, b'{"id":"DraftID"}')
            raise OutboundError("lost response")

        with patch("core.mailbox_graph.request_bytes", side_effect=respond), self.assertRaises(MailboxError):
            client.send({"subject": "Synthetic"}, [], lambda value: None)
        self.assertEqual(sum(url.endswith("/send") for url in calls), 1)

    def test_graph_connection_test_only_reads(self):
        client = self.graph()
        cursor = 'https://graph.microsoft.com' + client.delta_path + '?$deltatoken=example'
        with patch("core.mailbox_graph.request_bytes", side_effect=[HttpResponse(200, {}, b'{"id":"inbox"}'),
                HttpResponse(200, {}, json.dumps({'value': [], '@odata.deltaLink': cursor}).encode())]) as request:
            result = client.test()
        self.assertFalse(result["message_sent"])
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(call.kwargs['method'] == 'GET' for call in request.call_args_list))
