"""Explicit signed fixtures for tests; never used by application startup."""
import time
from cryptography.fernet import Fernet
from core.config import settings
from models.identity import UserIdentity
from processes import store


def install(db, user_id, *, policy=1):
    if not settings.CONFIG_ENCRYPTION_KEY:
        settings.CONFIG_ENCRYPTION_KEY = Fernet.generate_key().decode()
    version = store.create_draft(db, user_id)
    if policy == 1:
        from processes.standard_v1 import standard_document
        version.document = standard_document()
        store.store_bindings(db, version)
    elif policy == 2:
        from processes.standard_v2 import standard_document
        version.document = standard_document()
        store.store_bindings(db, version)
    else:
        from processes.standard import standard_document
        version.document = standard_document()
        store.store_bindings(db, version)
    # Most historical regression cases exercise pre-policy invoices. New
    # capture-policy tests explicitly install the desired signed requirements.
    version.document = {k: v for k, v in version.document.items() if k != 'incoming_required_fields'}
    identity = UserIdentity(id='test-process-signer', provider_key='test-only', subject='test-process-signer',
                            user_id=user_id, local_roles=['admin'], active=True)
    db.add(identity); db.flush()
    store.activate(db, version, identity, int(time.time()))
    return version
