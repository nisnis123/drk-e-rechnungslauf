"""Pure MIME parsing. Incoming parsing runs in a separate resource-limited process."""
import base64
import hashlib
import re
from datetime import timezone
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePosixPath

from email_validator import validate_email

from core.config import settings
from core.uploads import parse_invoice_xml


class MimeError(ValueError):
    pass


def plain(value, maximum):
    text = str(value or "")
    return "".join(char if ord(char) >= 32 or char in "\n\t" else " " for char in text)[:maximum]


def address(value):
    try:
        values = getaddresses([str(value or "")])
        if len(values) != 1:
            return None
        return validate_email(values[0][1], check_deliverability=False, allow_smtputf8=False).normalized
    except (ValueError, TypeError):
        return None


def safe_filename(value, index):
    value = PurePosixPath(str(value or "").replace("\\", "/")).name
    value = re.sub(r"[\x00-\x1f\x7f]", "_", value).strip(" .")[:255]
    return value or f"anhang-{index}.bin"


class HtmlText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.length = 0
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "br", "div", "li", "tr"}:
            self.handle_data("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and self.length < 32000:
            value = data[:32000 - self.length]
            self.parts.append(value)
            self.length += len(value)


def document_type(name, content):
    """Identify eligible document formats, without claiming PDF safety/conformance."""
    suffix = PurePosixPath(name).suffix.lower()
    signatures = {".pdf": (b"%PDF-", "application/pdf"),
                  ".png": (b"\x89PNG\r\n\x1a\n", "image/png"),
                  ".jpg": (b"\xff\xd8\xff", "image/jpeg"), ".jpeg": (b"\xff\xd8\xff", "image/jpeg")}
    if suffix in signatures:
        signature, media_type = signatures[suffix]
        return (media_type, None, None) if content.startswith(signature) else (
            "application/octet-stream", "CONTENT_TYPE_MISMATCH", None)
    if suffix == ".xml":
        try:
            root = parse_invoice_xml(content)
            if root.tag not in {
                "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice",
                "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote",
                "{urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100}CrossIndustryInvoice",
            }:
                return "application/xml", "UNSUPPORTED_XML_DOCUMENT", None
            # This is a routing reference only, not an EN 16931 validation result.
            namespaces = {
                "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
                "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
                "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
            }
            reference = root.findtext("cbc:BuyerReference", namespaces=namespaces)
            if reference is None:
                reference = root.findtext(
                    "rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeAgreement/ram:BuyerReference",
                    namespaces=namespaces)
            return "application/xml", None, plain(reference, 100).strip() or None
        except Exception:
            return "application/xml", "INVALID_XML", None
    return "application/octet-stream", "UNSUPPORTED_ATTACHMENT", None


def parse_incoming(raw):
    if len(raw) > settings.MAX_MAIL_MESSAGE_SIZE or raw.count(b"\n--") > 200:
        raise MimeError("MESSAGE_LIMIT")
    # A huge initial header block is never needed for invoice ingestion.
    header_end = re.search(rb"\r?\n\r?\n", raw[:65538])
    if header_end is None:
        raise MimeError("HEADER_LIMIT")
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        # Do not descend into attached messages: their documents belong to a
        # different sender/context and must not inherit the outer routing rule.
        parts, pending = [], [(message, 0)]
        while pending:
            part, depth = pending.pop()
            parts.append(part)
            if len(parts) > 100 or depth > 20:
                raise MimeError("PART_LIMIT")
            if part.is_multipart() and part.get_content_maintype() != "message" and (
                    part is message or (part.get_content_disposition() != "attachment" and not part.get_filename())):
                pending.extend((child, depth + 1) for child in reversed(part.get_payload()))
    except (ValueError, RecursionError):
        raise MimeError("INVALID_MIME")
    if len(parts) > 100:
        raise MimeError("PART_LIMIT")
    subject = plain(message.get("Subject"), 500)
    sender = address(message.get("From"))
    sent_at = None
    try:
        sent_at = parsedate_to_datetime(str(message.get("Date", "")))
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        sent_at = sent_at.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
    except (ValueError, TypeError, OverflowError):
        pass
    from core.delivery_reports import delivery_report
    report = delivery_report(message)
    if report is not None:
        return {"subject": subject, "sender": sender, "message_id": plain(message.get("Message-ID"), 998) or None,
                "sent_at": sent_at, "preview_text": report.get("reason", ""), "delivery_report": report,
                "documents": [], "errors": []}
    body = message.get_body(preferencelist=("plain", "html"))
    preview = ""
    if body is not None:
        try:
            value = body.get_content()
            if isinstance(value, str):
                if body.get_content_type() == "text/html":
                    parser = HtmlText()
                    parser.feed(value[:200000])
                    preview = "".join(parser.parts)
                else:
                    preview = value
        except (ValueError, LookupError):
            pass
    documents, errors, total = [], [], 0
    for part in parts:
        filename = part.get_filename()
        attached = part.get_content_disposition() == "attachment" or filename is not None
        if not attached:
            continue
        if part.is_multipart():
            errors.append("NESTED_MESSAGE_ATTACHMENT")
            continue
        if len(documents) >= 30:
            errors.append("ATTACHMENT_COUNT_LIMIT")
            break
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes) or not content:
            errors.append("EMPTY_ATTACHMENT")
            continue
        total += len(content)
        if len(content) > settings.MAX_UPLOAD_SIZE or total > settings.MAX_MAIL_MESSAGE_SIZE:
            errors.append("ATTACHMENT_SIZE_LIMIT")
            continue
        name = safe_filename(filename, len(documents) + 1)
        media_type, error, reference = document_type(name, content)
        inline = (part.get_content_maintype() == 'image' and
                  (part.get_content_disposition() == 'inline' or
                   (part.get_content_disposition() != 'attachment' and bool(part.get('Content-ID')))))
        documents.append({"filename": name, "media_type": media_type,
                          "sha256": hashlib.sha256(content).hexdigest(),
                          "content_base64": base64.b64encode(content).decode(),
                          "error_code": error, "buyer_reference": reference, "inline_image": inline})
    if not any(not document["error_code"] and not document['inline_image'] for document in documents):
        errors.append("NO_SUPPORTED_DOCUMENT")
    return {"subject": subject, "sender": sender, "message_id": plain(message.get("Message-ID"), 998) or None,
            "sent_at": sent_at, "preview_text": plain(preview, 32000),
            "documents": documents, "errors": sorted(set(errors))}


def outgoing_graph_message(sender, recipients, raw, outbox_id):
    if len(raw) > settings.MAX_MAIL_MESSAGE_SIZE:
        raise MimeError("MESSAGE_LIMIT")
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if address(message.get("From")) != sender:
        raise MimeError("SENDER_MISMATCH")
    envelope = set(recipients)

    def addresses(name):
        found = []
        for _, candidate in getaddresses([str(value) for value in message.get_all(name, [])]):
            normalized = address(candidate)
            if normalized not in envelope:
                raise MimeError("RECIPIENT_MISMATCH")
            if normalized not in found:
                found.append(normalized)
        return found
    to, cc = addresses("To"), addresses("Cc")
    bcc = sorted(envelope - set(to) - set(cc))
    body = message.get_body(preferencelist=("html", "plain"))
    text = body.get_content() if body is not None else ""
    if not isinstance(text, str) or len(text) > 1024 * 1024:
        raise MimeError("BODY_LIMIT")
    result = {
        "subject": plain(message.get("Subject"), 500),
        "body": {"contentType": "HTML" if body and body.get_content_type() == "text/html" else "Text", "content": text},
        "from": {"emailAddress": {"address": sender}},
        "toRecipients": [{"emailAddress": {"address": value}} for value in to],
        "ccRecipients": [{"emailAddress": {"address": value}} for value in cc],
        "bccRecipients": [{"emailAddress": {"address": value}} for value in bcc],
        "internetMessageHeaders": [{"name": "x-drk-outbox-id", "value": outbox_id}],
    }
    attachments = []
    for part in message.iter_attachments():
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes) or len(content) > settings.MAX_UPLOAD_SIZE or len(attachments) >= 30:
            raise MimeError("ATTACHMENT_LIMIT")
        attachments.append({"name": safe_filename(part.get_filename(), len(attachments) + 1),
                            "content": content, "content_type": part.get_content_type()})
    return result, attachments
