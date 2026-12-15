"""Validated mailbox configuration; secrets never appear in read responses."""
import json
import re
from datetime import date, timedelta
from typing import Literal
from uuid import UUID, uuid4

from email_validator import validate_email
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.secrets import encrypt, secret_hash


class MailboxInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["microsoft", "imap_smtp"]
    label: str = Field(min_length=1, max_length=80)
    address: str = Field(max_length=254)
    incoming_enabled: bool = True
    outgoing_enabled: bool = True
    import_since: date = Field(default_factory=lambda: date.today() - timedelta(days=30))
    tenant_id: str | None = Field(default=None, max_length=36)
    client_id: str | None = Field(default=None, max_length=36)
    client_secret: str | None = Field(default=None, max_length=4096)
    imap_host: str | None = Field(default=None, max_length=253)
    imap_port: int = Field(default=993, ge=1, le=65535)
    imap_user: str | None = Field(default=None, max_length=254)
    imap_password: str | None = Field(default=None, max_length=4096)
    imap_folder: str = Field(default="INBOX", min_length=1, max_length=255)
    smtp_host: str | None = Field(default=None, max_length=253)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "tls"] = "starttls"
    smtp_user: str | None = Field(default=None, max_length=254)
    smtp_password: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def valid(self):
        if not date(1970, 1, 1) <= self.import_since <= date.today():
            raise ValueError("Der Importbeginn muss zwischen 1970 und heute liegen.")
        self.label = self.label.strip()
        if not self.label or any(ord(char) < 32 for char in self.label):
            raise ValueError("Ungültige Postfachbezeichnung.")
        try:
            self.address = validate_email(self.address, check_deliverability=False, allow_smtputf8=False).normalized
        except ValueError:
            raise ValueError("Ungültige Absenderadresse.")
        if self.kind == "microsoft":
            try:
                self.tenant_id = str(UUID(self.tenant_id or ""))
                self.client_id = str(UUID(self.client_id or ""))
            except ValueError:
                raise ValueError("Tenant- und Client-ID müssen gültige Microsoft-UUIDs sein.")
        else:
            self.imap_host = hostname(self.imap_host)
            self.smtp_host = hostname(self.smtp_host)
            for value in (self.imap_user, self.smtp_user, self.imap_folder):
                if not value or not value.strip() or any(ord(char) < 32 for char in value):
                    raise ValueError("Postfachname und Benutzernamen dürfen nicht leer sein oder Steuerzeichen enthalten.")
            if self.imap_password and any(ord(char) < 32 or ord(char) == 127 for char in self.imap_password):
                raise ValueError("Das IMAP-Passwort darf keine Steuerzeichen enthalten.")
        return self


def hostname(value):
    if not isinstance(value, str) or not value or any(char in value for char in "/\\:@[]?#%"):
        raise ValueError("Bitte einen DNS-Hostnamen ohne Protokoll oder Port angeben.")
    try:
        value = value.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError("Ungültiger Servername.")
    if len(value) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                  for label in value.split(".")):
        raise ValueError("Ungültiger Servername.")
    return value


def binding_key(*values):
    return secret_hash(json.dumps(values, ensure_ascii=False, separators=(",", ":")))


def from_input(value: MailboxInput, previous=None):
    previous = previous or {}
    result = {"revision": str(uuid4()), "kind": value.kind, "label": value.label, "address": value.address,
              "incoming_enabled": value.incoming_enabled, "outgoing_enabled": value.outgoing_enabled,
              "import_since": value.import_since.isoformat()}

    def secret(name, identity_fields):
        supplied = getattr(value, name)
        if supplied:
            return encrypt(supplied)
        same = (previous.get("kind") == value.kind and
                all(previous.get(key) == getattr(value, key) for key in identity_fields))
        existing = previous.get(name + "_encrypted") if same else None
        if not existing:
            raise ValueError("Bitte die Zugangsdaten für dieses Postfach vollständig eingeben.")
        return existing

    if value.kind == "microsoft":
        result.update(tenant_id=value.tenant_id, client_id=value.client_id,
                      client_secret_encrypted=secret("client_secret", ("tenant_id", "client_id")))
        result["source_key"] = binding_key("microsoft", value.tenant_id, value.address.casefold(), "inbox")
        result["transport_key"] = binding_key("microsoft", value.tenant_id, value.client_id, value.address.casefold())
    else:
        fields = ("imap_host", "imap_port", "imap_user", "imap_folder",
                  "smtp_host", "smtp_port", "smtp_security", "smtp_user")
        result.update({key: getattr(value, key) for key in fields})
        result["imap_password_encrypted"] = secret("imap_password", ("imap_host", "imap_port", "imap_user"))
        result["smtp_password_encrypted"] = secret("smtp_password", ("smtp_host", "smtp_port", "smtp_user", "smtp_security"))
        result["source_key"] = binding_key("imap", value.imap_host, value.imap_port, value.imap_user, value.imap_folder)
        result["transport_key"] = binding_key("smtp", value.smtp_host, value.smtp_port, value.smtp_user,
                                             value.smtp_security, value.address.casefold())
    return result


def public_config(value):
    if value is None:
        return None
    result = {key: item for key, item in value.items()
              if not key.endswith("_encrypted") and key not in {"source_key", "transport_key"}}
    for name in ("client_secret", "imap_password", "smtp_password"):
        result[name + "_configured"] = bool(value.get(name + "_encrypted"))
    return result
