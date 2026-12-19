"""Treasurers may change thresholds, while other process editing stays admin-only."""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from api.provisioning_admin import configuration_editor
from core.access import roles_for
from database import get_db
from models.process import ProcessVersion
from processes import store


def editor(request: Request, db: Session = Depends(get_db)):
    return configuration_editor(request, db, {'admin', 'treasurer'})


def thresholds_only(document, active):
    keys = {'thresholds'}
    if active and active.document.get('outgoing_thresholds'):
        if not document.get('outgoing_thresholds'):
            return False
        keys.add('outgoing_thresholds')
    return bool(active and active.document.get('policy_version') in {3, 4}
                and {k: v for k, v in document.items() if k not in keys}
                == {k: v for k, v in active.document.items() if k not in keys})


def require_edit_scope(db, claims, document):
    roles = roles_for(claims)
    if 'admin' in roles:
        return
    current = store.head(db)
    active = store.require_verified(db, db.get(ProcessVersion, current.active_id)) if current.active_id else None
    if 'treasurer' not in roles or not thresholds_only(document, active):
        raise HTTPException(403, 'Kassiere dürfen ausschließlich die Wertgrenzen des aktiven Standardprozesses ändern. Andere Prozessänderungen benötigen einen Admin.')
