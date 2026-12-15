"""Domain-separated application signatures anchored outside the database."""
import base64
import hashlib
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from core.config import settings

DOMAIN = b'drk-invoices/process-signature/v1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def private_key():
    # The operator key is already required for OIDC and kept out of the DB.
    # Independent key material is derived for this purpose only. Key rotation
    # must retain verification keys; never silently re-sign historical versions.
    try:
        master = base64.urlsafe_b64decode(settings.CONFIG_ENCRYPTION_KEY.encode('ascii'))
        if len(master) != 32:
            raise ValueError()
    except (ValueError, UnicodeError) as exc:
        raise ValueError('Der externe Anwendungsschlüssel ist nicht eingerichtet.') from exc
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=DOMAIN).derive(master)
    return Ed25519PrivateKey.from_private_bytes(seed)


def key_id():
    raw = private_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()


def sign(attestation):
    return base64.b64encode(private_key().sign(DOMAIN + b'\x00' + canonical(attestation))).decode('ascii')


def verify(attestation, signature):
    try:
        if attestation['key_id'] != key_id():
            return False
        private_key().public_key().verify(base64.b64decode(signature, validate=True), DOMAIN + b'\x00' + canonical(attestation))
        return True
    except (InvalidSignature, ValueError, TypeError, KeyError):
        return False
