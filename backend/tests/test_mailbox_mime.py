import base64
from email.message import EmailMessage
import unittest
from unittest.mock import patch

from core.config import settings
from core.mailbox_connections import MailboxError
from core.mailbox_mime import MimeError, outgoing_graph_message, parse_incoming
from core.mailbox_parse import parse_message


def message():
    mail = EmailMessage()
    mail["From"] = "Supplier <supplier@example.org>"
    mail["To"] = "invoices@example.org"
    mail["Subject"] = "Synthetic invoice"
    mail.set_content("Please review the attached document.")
    return mail


class MailMimeTests(unittest.TestCase):
    def test_original_bytes_and_safe_filename_survive_resource_limited_process(self):
        mail = message()
        content = b"%PDF-1.7\nsynthetic fixture only"
        mail.add_attachment(content, maintype="application", subtype="pdf", filename="../../invoice.pdf")
        result = parse_message(mail.as_bytes())
        self.assertEqual(result["sender"], "supplier@example.org")
        self.assertEqual(result["documents"][0]["filename"], "invoice.pdf")
        self.assertEqual(base64.b64decode(result["documents"][0]["content_base64"]), content)

    def test_nested_forwarded_sender_documents_never_inherit_outer_context(self):
        nested = message()
        nested.add_attachment(b"%PDF-synthetic", maintype="application", subtype="pdf", filename="hidden.pdf")
        outer = message()
        outer.add_attachment(nested, filename="forward.eml")
        result = parse_incoming(outer.as_bytes())
        self.assertEqual(result["documents"], [])
        self.assertIn("NESTED_MESSAGE_ATTACHMENT", result["errors"])

    def test_xml_entities_unknown_xml_and_disguised_pdf_quarantined(self):
        mail = message()
        for name, value in [
            ("xxe.xml", b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'),
            ("other.xml", b"<configuration><password>synthetic</password></configuration>"),
            ("fake.pdf", b"<html>Not a PDF</html>"),
            ("archive.zip", b"PK\x03\x04"),
        ]:
            mail.add_attachment(value, maintype="application", subtype="octet-stream", filename=name)
        result = parse_incoming(mail.as_bytes())
        self.assertEqual([document["error_code"] for document in result["documents"]],
                         ["INVALID_XML", "UNSUPPORTED_XML_DOCUMENT", "CONTENT_TYPE_MISMATCH", "UNSUPPORTED_ATTACHMENT"])
        self.assertIn("NO_SUPPORTED_DOCUMENT", result["errors"])

    def test_ubl_reference_is_only_routing_metadata(self):
        mail = message()
        xml = b'''<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
          xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
          <cbc:BuyerReference>OV-123</cbc:BuyerReference></Invoice>'''
        mail.add_attachment(xml, maintype="application", subtype="xml", filename="invoice.xml")
        result = parse_incoming(mail.as_bytes())
        self.assertEqual(result["documents"][0]["buyer_reference"], "OV-123")
        self.assertNotIn("validated", result["documents"][0])

    def test_html_preview_is_text_and_never_runs_scripts_or_remote_images(self):
        mail = message()
        mail.set_content('<script>secret()</script><p>Invoice</p><img src="https://evil.example/track">',
                         subtype="html")
        result = parse_incoming(mail.as_bytes())
        self.assertEqual(result["preview_text"].strip(), "Invoice")

    def test_bcc_envelope_preserved_when_graph_converts_immutable_mime(self):
        mail = message()
        recipients = ["invoices@example.org", "blind@example.org"]
        value, attachments = outgoing_graph_message("supplier@example.org", recipients, mail.as_bytes(), "outbox-id")
        self.assertEqual(value["bccRecipients"], [{"emailAddress": {"address": "blind@example.org"}}])
        self.assertNotIn(b"blind@example.org", mail.as_bytes())
        self.assertEqual(attachments, [])
        with self.assertRaises(MimeError):
            outgoing_graph_message("other@example.org", recipients, mail.as_bytes(), "outbox-id")
        with self.assertRaises(MimeError):
            outgoing_graph_message("supplier@example.org", ["blind@example.org"], mail.as_bytes(), "outbox-id")

    def test_header_and_message_limits_apply_before_mime_parser(self):
        with self.assertRaises(MimeError):
            parse_incoming(b"X-Header: " + b"x" * 65536 + b"\r\n\r\n")
        with patch.object(settings, "MAX_MAIL_MESSAGE_SIZE", 1024), self.assertRaises(MailboxError):
            parse_message(b"x" * 1025)
