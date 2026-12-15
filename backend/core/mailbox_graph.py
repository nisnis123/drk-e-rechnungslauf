"""Microsoft Graph app-only mail transport with pinned HTTPS and fixed origins."""
import base64
import json
import re
import time
from urllib.parse import quote, unquote, urlencode, urlsplit
from uuid import UUID

from core.config import settings
from core.mailbox_connections import MailboxError
from core.outbound_http import OutboundError, request_bytes, request_json
from core.secrets import decrypt

GRAPH = "https://graph.microsoft.com"


def folder_resource(path, *, delta=False):
    """Parse Graph's segment and OData key forms, without normalizing opaque IDs."""
    parts = [unquote(part) for part in path.split('/')]
    suffix = ['messages', 'delta'] if delta else []
    if parts[:2] != ['', 'v1.0']:
        raise MailboxError('GRAPH_UNSAFE_URL')
    parts = parts[2:]
    identifiers = []
    for collection in ('users', 'mailFolders'):
        if parts and parts[0].casefold() == collection.casefold() and len(parts) >= 2:
            identifiers.append(parts[1])
            parts = parts[2:]
        else:
            match = re.fullmatch(collection + r"\('((?:[^']|'')+)'\)", parts[0] if parts else '', re.IGNORECASE)
            if not match:
                raise MailboxError('GRAPH_UNSAFE_URL')
            identifiers.append(match[1].replace("''", "'"))
            parts = parts[1:]
    if [part.casefold() for part in parts] != suffix:
        raise MailboxError('GRAPH_UNSAFE_URL')
    return tuple(identifiers)


def checked_identifier(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(ord(char) < 33 for char in value):
        raise MailboxError("GRAPH_INVALID_RESPONSE", "Microsoft hat eine ungültige Ressourcenkennung geliefert.")
    return value


def decode_object(content):
    try:
        value = json.loads(content)
    except (ValueError, UnicodeError, RecursionError):
        raise MailboxError("GRAPH_INVALID_RESPONSE")
    if not isinstance(value, dict):
        raise MailboxError("GRAPH_INVALID_RESPONSE")
    return value


def checked_origin(url, host):
    if not isinstance(url, str) or len(url) > 16384 or any(ord(char) < 33 for char in url):
        raise MailboxError("GRAPH_UNSAFE_URL")
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname != host or parsed.port not in (None, 443)
                or parsed.username or parsed.password or parsed.fragment):
            raise MailboxError("GRAPH_UNSAFE_URL")
    except ValueError:
        raise MailboxError("GRAPH_UNSAFE_URL")
    return parsed


class GraphMailbox:
    def __init__(self, config):
        self.config = config
        self.prefix = "/v1.0/users/" + quote(config["address"], safe="")
        self.delta_path = self.prefix + "/mailFolders/inbox/messages/delta"
        self._token = None
        self._expires = 0
        self._inbox_id = None
        self._mailbox_alias = None

    def token(self):
        if self._token and time.monotonic() < self._expires:
            return self._token
        try:
            response = request_json(
                "https://login.microsoftonline.com/" + self.config["tenant_id"] + "/oauth2/v2.0/token",
                method="POST", form={
                    "grant_type": "client_credentials", "scope": "https://graph.microsoft.com/.default",
                    "client_id": self.config["client_id"],
                    "client_secret": decrypt(self.config["client_secret_encrypted"]),
                })
            token = response.get("access_token")
            lifetime = response.get("expires_in")
            if (not isinstance(token, str) or not 1 <= len(token) <= 16384
                    or type(lifetime) is not int or not 60 < lifetime <= 86400):
                raise MailboxError("GRAPH_INVALID_TOKEN_RESPONSE")
            self._token, self._expires = token, time.monotonic() + lifetime - 60
            return token
        except OutboundError:
            raise MailboxError("GRAPH_AUTH_FAILED", "Die Microsoft-App-Anmeldung ist fehlgeschlagen.") from None

    def call(self, path, *, method="GET", payload=None, expected=200, maximum=2 * 1024 * 1024, full_metadata=False):
        if not path.startswith(self.prefix + "/"):
            # Only read-only delta links may use Graph's equivalent OData keys
            # or canonical mailbox ID, verified against our configured inbox.
            if method != 'GET' or payload is not None or self.checked_delta(GRAPH + path) != path:
                raise MailboxError("GRAPH_UNSAFE_URL")
        try:
            response = request_bytes(GRAPH + path, method=method,
                headers={"Authorization": "Bearer " + self.token(), "Content-Type": "application/json",
                         **({"Accept": "application/json;odata.metadata=full"} if full_metadata else {}),
                         "Prefer": 'IdType="ImmutableId", odata.maxpagesize=20'},
                body=json.dumps(payload).encode() if payload is not None else None,
                max_bytes=maximum, return_response=True, read_timeout=30, max_url_length=16384)
        except OutboundError as error:
            if error.code == "RESPONSE_TOO_LARGE":
                raise MailboxError("MESSAGE_TOO_LARGE") from None
            if error.status_code == 410:
                raise MailboxError("GRAPH_CURSOR_EXPIRED") from None
            if error.status_code == 404:
                raise MailboxError("GRAPH_NOT_FOUND") from None
            if error.status_code in {429, 503}:
                raise MailboxError("GRAPH_THROTTLED", "Microsoft begrenzt die Anfragen. Bitte später erneut versuchen.") from None
            if error.status_code in {401, 403}:
                raise MailboxError("GRAPH_ACCESS_DENIED", "Microsoft verweigert den Postfachzugriff. App-Berechtigungen und Postfachbeschränkung prüfen.") from None
            raise MailboxError("GRAPH_CONNECTION_FAILED") from None
        if response.status != expected:
            raise MailboxError("GRAPH_UNEXPECTED_STATUS")
        return response

    def test(self):
        # Does not create drafts or send mail. Sending needs a separate live test.
        self.call(self.prefix + "/mailFolders/inbox?$select=id,totalItemCount")
        # Exercise the actual synchronization protocol too, without storing its
        # cursor or importing messages. An inbox-only check misses link errors.
        self.delta_page()
        return {"incoming": True, "message_sent": False, "sending_verified": False}

    def checked_delta(self, url):
        parsed = checked_origin(url, "graph.microsoft.com")
        mailbox, folder = folder_resource(parsed.path, delta=True)
        same_mailbox = mailbox.casefold() == self.config["address"].casefold()
        if not same_mailbox and mailbox != self._mailbox_alias:
            try:
                UUID(mailbox)
            except ValueError:
                raise MailboxError('GRAPH_UNSAFE_URL') from None
        if (not same_mailbox or folder.casefold() != 'inbox') and self._inbox_id is None:
            # Resolve only the configured mailbox, never an address from a cursor.
            inbox = decode_object(self.call(self.prefix + '/mailFolders/inbox?$select=id', full_metadata=True).body)
            self._inbox_id = checked_identifier(inbox.get('id'))
            if inbox.get('@odata.id'):
                resource = checked_origin(inbox['@odata.id'], 'graph.microsoft.com')
                alias, resource_id = folder_resource(resource.path)
                if resource_id != self._inbox_id:
                    raise MailboxError('GRAPH_INVALID_RESPONSE')
                self._mailbox_alias = alias
        if ((not same_mailbox and mailbox != self._mailbox_alias)
                or (folder.casefold() != 'inbox' and folder != self._inbox_id)):
            raise MailboxError("GRAPH_UNSAFE_URL", "Microsoft hat einen unerwarteten Synchronisierungslink geliefert.")
        # Graph continuation URLs are opaque: preserve both the validated path
        # spelling and the query byte-for-byte, including their encoding.
        return parsed.path + ("?" + parsed.query if parsed.query else "")

    def delta_page(self, cursor=None):
        path = self.checked_delta(cursor) if cursor else self.delta_path + "?" + urlencode({
            "$select": "id,subject,receivedDateTime,from,hasAttachments,internetMessageId",
            "$filter": "receivedDateTime ge " + self.config["import_since"] + "T00:00:00Z",
        })
        value = decode_object(self.call(path).body)
        messages = value.get("value")
        next_link, delta_link = value.get("@odata.nextLink"), value.get("@odata.deltaLink")
        if (not isinstance(messages, list) or len(messages) > 200
                or bool(next_link) == bool(delta_link)):
            raise MailboxError("GRAPH_INVALID_RESPONSE")
        target = next_link or delta_link
        self.checked_delta(target)
        for message in messages:
            if not isinstance(message, dict):
                raise MailboxError("GRAPH_INVALID_RESPONSE")
            checked_identifier(message.get("id"))
        return messages, target, bool(delta_link)

    def mime(self, message_id):
        path = self.prefix + "/messages/" + quote(checked_identifier(message_id), safe="") + "/$value"
        return self.call(path, maximum=settings.MAX_MAIL_MESSAGE_SIZE).body

    def mark_read_and_move(self, message_id, target):
        """Replayable with immutable IDs, including a lost move response."""
        if target not in {"Bearbeitet", "Spam", "Unzustellbar"}:
            raise MailboxError("INVALID_MOVE_TARGET")
        inbox = decode_object(self.call(self.prefix + "/mailFolders/inbox?$select=id").body)
        inbox_id = checked_identifier(inbox.get("id"))
        folders = self.prefix + "/mailFolders/inbox/childFolders"
        result = decode_object(self.call(folders + "?" + urlencode({
            "$filter": "displayName eq '" + target + "'", "$select": "id,displayName", "$top": 2,
        })).body)
        matches = result.get("value")
        if (not isinstance(matches, list) or len(matches) > 1 or result.get("@odata.nextLink")
                or any(not isinstance(row, dict) or row.get("displayName") != target for row in matches)):
            raise MailboxError("GRAPH_FOLDER_AMBIGUOUS")
        folder = matches[0] if matches else decode_object(self.call(
            folders, method="POST", payload={"displayName": target}, expected=201).body)
        destination = checked_identifier(folder.get("id"))
        path = self.prefix + "/messages/" + quote(checked_identifier(message_id), safe="")
        message = decode_object(self.call(path + "?$select=id,parentFolderId,isRead").body)
        if message.get("parentFolderId") not in {inbox_id, destination}:
            raise MailboxError("MESSAGE_FOLDER_CHANGED")
        mutation_path = self.prefix + "/mailFolders/" + quote(message["parentFolderId"], safe="") + "/messages/" + quote(message_id, safe="")
        if message.get("isRead") is not True:
            self.call(mutation_path, method="PATCH", payload={"isRead": True})
        if message.get("parentFolderId") != destination:
            moved = decode_object(self.call(mutation_path + "/move", method="POST",
                payload={"destinationId": destination}, expected=201).body)
            if moved.get("id") != message_id or moved.get("parentFolderId") != destination:
                raise MailboxError("GRAPH_INVALID_RESPONSE")

    def send(self, message, attachments, progress):
        """Create one draft, attach files and request send exactly once.

        No automatic retries: a lost send response is an operator-visible
        uncertain result. The immutable draft ID is persisted before sending.
        """
        draft = decode_object(self.call(self.prefix + "/messages", method="POST", payload=message, expected=201).body)
        draft_id = checked_identifier(draft.get("id"))
        progress({"provider_message_id": draft_id, "phase": "draft_created"})
        path = self.prefix + "/messages/" + quote(draft_id, safe="")
        for attachment in attachments:
            content, name, media_type = attachment["content"], attachment["name"], attachment["content_type"]
            if len(content) < 3_000_000:
                # The create response may include contentBytes again.
                self.call(path + "/attachments", method="POST", expected=201,
                          maximum=4 * 1024 * 1024 + 65536, payload={
                    "@odata.type": "#microsoft.graph.fileAttachment", "name": name, "contentType": media_type,
                    "contentBytes": base64.b64encode(content).decode("ascii"),
                })
            else:
                self.upload_large(path, attachment)
        progress({"provider_message_id": draft_id, "phase": "send_requested"})
        self.call(path + "/send", method="POST", expected=202)
        return {"provider_message_id": draft_id, "accepted": True}

    def upload_large(self, path, attachment):
        content = attachment["content"]
        session = decode_object(self.call(path + "/attachments/createUploadSession", method="POST", expected=201, payload={
            "AttachmentItem": {"attachmentType": "file", "name": attachment["name"],
                               "size": len(content), "contentType": attachment["content_type"]},
        }).body)
        upload_url = session.get("uploadUrl")
        if session.get("nextExpectedRanges", ["0-"]) not in (["0"], ["0-"]):
            raise MailboxError("GRAPH_ATTACHMENT_RANGE_MISMATCH")
        parsed = checked_origin(upload_url, "outlook.office.com")
        if not parsed.path.startswith("/api/v2.0/") or "AttachmentSessions(" not in unquote(parsed.path):
            raise MailboxError("GRAPH_UNSAFE_UPLOAD_URL")
        offset = 0
        # Outlook upload sessions use ordered ranges <4 MiB. No Graph bearer
        # token is sent to the preauthenticated upload URL.
        while offset < len(content):
            chunk = content[offset:offset + 3 * 1024 * 1024]
            try:
                response = request_bytes(upload_url, method="PUT", body=chunk,
                    headers={"Content-Type": "application/octet-stream", "Content-Length": str(len(chunk)),
                             "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{len(content)}"},
                    max_bytes=1024 * 1024, return_response=True, read_timeout=30, max_url_length=16384)
            except OutboundError:
                raise MailboxError("GRAPH_ATTACHMENT_UPLOAD_FAILED") from None
            offset += len(chunk)
            if offset < len(content):
                value = decode_object(response.body)
                ranges = value.get("nextExpectedRanges")
                if response.status != 200 or ranges not in ([str(offset)], [str(offset) + "-"]):
                    raise MailboxError("GRAPH_ATTACHMENT_RANGE_MISMATCH")
            elif response.status != 201:
                raise MailboxError("GRAPH_ATTACHMENT_UPLOAD_FAILED")
