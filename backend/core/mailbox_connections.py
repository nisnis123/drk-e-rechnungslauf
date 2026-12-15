"""TLS-only, DNS-pinned IMAP/SMTP connections with bounded IMAP literals."""
import base64
from contextlib import contextmanager, suppress
import imaplib
import ipaddress
import smtplib
import socket
import ssl

from core.config import settings
from core.mailbox_config import hostname
from core.secrets import decrypt


class MailboxError(Exception):
    def __init__(self, code, message="Die Postfachverbindung konnte nicht abgeschlossen werden."):
        self.code = code
        super().__init__(message)


def resolve_public(host, port):
    host = hostname(host)
    allowed = {hostname(value) for value in settings.MAIL_ALLOWED_PRIVATE_HOSTS}
    try:
        addresses = sorted({row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    except OSError:
        raise MailboxError("DNS_FAILED", "Der Postfachserver konnte nicht aufgelöst werden.")
    if not addresses or (host not in allowed and any(not ipaddress.ip_address(ip).is_global for ip in addresses)):
        raise MailboxError("PRIVATE_ADDRESS", "Interne Postfachserver müssen vom Betreiber ausdrücklich freigegeben werden.")
    return addresses[0]


class PinnedSMTP(smtplib.SMTP):
    def __init__(self, host, port, *, ip, **kwargs):
        self.pinned_ip = ip
        super().__init__(host, port, **kwargs)

    def _get_socket(self, host, port, timeout):
        return socket.create_connection((self.pinned_ip, port), timeout)


class PinnedSMTPSSL(PinnedSMTP):
    def __init__(self, host, port, *, context, **kwargs):
        self.tls_context = context
        super().__init__(host, port, **kwargs)

    def _get_socket(self, host, port, timeout):
        raw = super()._get_socket(host, port, timeout)
        try:
            return self.tls_context.wrap_socket(raw, server_hostname=host)
        except BaseException:
            raw.close()
            raise


class PinnedIMAP(imaplib.IMAP4_SSL):
    def __init__(self, host, port, *, ip, **kwargs):
        self.pinned_ip = ip
        super().__init__(host, port, **kwargs)

    def _create_socket(self, timeout):
        raw = socket.create_connection((self.pinned_ip, self.port), timeout)
        try:
            return self.ssl_context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise

    def read(self, size):
        if size > settings.MAX_MAIL_MESSAGE_SIZE:
            raise MailboxError("MESSAGE_TOO_LARGE", "Die Nachricht überschreitet die zulässige Größe.")
        return super().read(size)


def imap_folder(value):
    """Quoted modified UTF-7 mailbox name (RFC 3501); no command interpolation."""
    result, pending = [], []

    def flush():
        if pending:
            encoded = base64.b64encode("".join(pending).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            result.append("&" + encoded + "-")
            pending.clear()
    for character in value:
        if 32 <= ord(character) <= 126:
            flush()
            result.append("&-" if character == "&" else character)
        else:
            pending.append(character)
    flush()
    return '"' + "".join(result).replace("\\", "\\\\").replace('"', '\\"') + '"'


@contextmanager
def smtp_connection(config):
    connection = None
    try:
        host, port = config["smtp_host"], config["smtp_port"]
        ip = resolve_public(host, port)
        context = ssl.create_default_context()
        if config["smtp_security"] == "tls":
            connection = PinnedSMTPSSL(host, port, ip=ip, context=context, timeout=20)
        else:
            connection = PinnedSMTP(host, port, ip=ip, timeout=20)
            connection.ehlo()
            connection.starttls(context=context)  # Fails closed if STARTTLS is unavailable.
        connection.ehlo()
        connection.login(config["smtp_user"], decrypt(config["smtp_password_encrypted"]))
        yield connection
    except smtplib.SMTPAuthenticationError:
        raise MailboxError("SMTP_AUTH_FAILED", "Die SMTP-Anmeldung wurde abgelehnt.")
    except (OSError, smtplib.SMTPException):
        raise MailboxError("SMTP_CONNECTION_FAILED", "Die geschützte SMTP-Verbindung ist fehlgeschlagen.")
    finally:
        if connection is not None:
            # Closing after a confirmed DATA response must not turn a lost QUIT
            # response into an ambiguous delivery or cause a resend.
            connection.close()


@contextmanager
def imap_connection(config, *, readonly=True):
    connection = None
    try:
        host, port = config["imap_host"], config["imap_port"]
        ip = resolve_public(host, port)
        connection = PinnedIMAP(host, port, ip=ip, ssl_context=ssl.create_default_context(), timeout=20)
        connection.login(config["imap_user"], decrypt(config["imap_password_encrypted"]))
        status, _ = connection.select(imap_folder(config["imap_folder"]), readonly=readonly)
        if status != "OK":
            raise MailboxError("IMAP_FOLDER_FAILED", "Der IMAP-Ordner konnte nicht geöffnet werden.")
        yield connection
    except (OSError, imaplib.IMAP4.error):
        raise MailboxError("IMAP_CONNECTION_FAILED", "Die geschützte IMAP-Verbindung oder Anmeldung ist fehlgeschlagen.")
    finally:
        if connection is not None:
            with suppress(Exception):
                connection.shutdown()


def test_connections(config):
    """Authentication and read-only mailbox access; never sends a test message."""
    if config["incoming_enabled"]:
        with imap_connection(config) as connection:
            uidvalidity(connection)
    if config["outgoing_enabled"]:
        with smtp_connection(config) as connection:
            if connection.noop()[0] != 250:
                raise MailboxError("SMTP_NOOP_FAILED")
    return {"incoming": config["incoming_enabled"], "smtp_authenticated": config["outgoing_enabled"],
            "message_sent": False}


def uidvalidity(connection):
    response = connection.response("UIDVALIDITY")
    try:
        value = int(response[1][0])
        if not 1 <= value <= 4294967295:
            raise ValueError
        return value
    except (TypeError, ValueError, IndexError):
        raise MailboxError("IMAP_UIDVALIDITY_MISSING", "Der IMAP-Server liefert keine stabile Ordnerkennung.") from None
