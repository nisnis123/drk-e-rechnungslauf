"""Application secrets are encrypted with an operator-managed key outside MySQL."""
import hashlib
import json
import secrets

from cryptography.fernet import Fernet, InvalidToken
from core.config import settings


def secret_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def random_secret():
    return secrets.token_urlsafe(32)


def cipher():
    if not settings.CONFIG_ENCRYPTION_KEY:
        raise RuntimeError("CONFIG_ENCRYPTION_KEY muss außerhalb der Datenbank gesetzt sein.")
    return Fernet(settings.CONFIG_ENCRYPTION_KEY.encode("ascii"))


def encrypt(value):
    return cipher().encrypt(json.dumps(value, separators=(",", ":")).encode()).decode("ascii")


def decrypt(value):
    try:
        return json.loads(cipher().decrypt(value.encode("ascii")))
    except (InvalidToken, ValueError, UnicodeError) as exc:
        raise RuntimeError("Gespeichertes Geheimnis konnte nicht entschlüsselt werden.") from exc
