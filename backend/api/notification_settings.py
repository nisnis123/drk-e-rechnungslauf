"""Validated administrator policy and per-account notification preferences."""
from core.board import board_name
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from api.provisioning_admin import admin, check_revision
from core.access import roles_for
from core.browser_sessions import get_configuration
from core.notification_policy import (FIXED_INTERVALS, INTERVALS, KINDS, TREASURY_ONLY,
                                      allowed_interval, effective_interval, policies, treasury_schedule)
from core.provisioning import security_event
from core.security import valid_access_token
from database import get_db
from models.user import User
from models.notifications import NotificationPreference

router = APIRouter(tags=['Benachrichtigungen'])


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Policy(Strict):
    interval: str
    user_overridable: bool


class AdminUpdate(Strict):
    revision: int = Field(ge=1)
    policies: dict[str, Policy]


class PersonalUpdate(Strict):
    revision: int = Field(ge=0)
    policy_revision: int = Field(ge=1)
    intervals: dict[str, str]


def catalog(db):
    configured = policies(db)
    board = board_name(db)
    return [{'kind': kind, 'label': spec.label, 'description': spec.description.format(board=board),
             'personal': spec.personal, 'important': spec.important, 'treasury_daily': kind in TREASURY_ONLY,
             'fixed_interval': kind in FIXED_INTERVALS, **configured[kind]}
            for kind, spec in KINDS.items()]


def admin_view(db, config):
    return {'revision': config.revision, 'intervals': INTERVALS, 'types': catalog(db)}


def reconsider_queued(db, kinds, email=None):
    """Withdraw only unattempted snapshots. Never replay an ambiguous delivery."""
    from models.notifications import NotificationSchedule
    from models.mail_outbox import MailOutbox
    from core.mailbox_state import transport
    from workflows.notification_events import withdraw_snapshot
    from workflows.notification_batch import notification_kinds
    db.query(NotificationSchedule).filter_by(id=1).with_for_update().one()
    transport(db, locked=True)
    rows = db.query(MailOutbox).filter(MailOutbox.state == 'queued', MailOutbox.attempt_count == 0,
        MailOutbox.purpose.like('notification.%')).with_for_update().all()
    for mail in rows:
        if not notification_kinds(mail) & set(kinds):
            continue
        if email and email.casefold() not in {a.casefold() for a in mail.recipients}:
            continue
        withdraw_snapshot(db, mail)


@router.get('/admin/notifications')
def read_admin(context=Depends(admin)):
    db, config, _ = context
    result = admin_view(db, config)
    db.commit()
    return result


@router.put('/admin/notifications')
def update_admin(value: AdminUpdate, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    if set(value.policies) != set(KINDS):
        raise HTTPException(422, 'Bitte genau die bekannten Mail-Arten übergeben.')
    for kind, policy in value.policies.items():
        if kind in FIXED_INTERVALS and (policy.interval != FIXED_INTERVALS[kind] or policy.user_overridable):
            raise HTTPException(422, f'Das Versandintervall für „{KINDS[kind].label}“ ist fest vorgegeben.')
        if not allowed_interval(kind, policy.interval) or (policy.user_overridable and not KINDS[kind].personal):
            raise HTTPException(422, 'Ungültiges Intervall oder persönliche Freigabe für eine Aufgabenmail.')
    saved = {kind: policy.model_dump() for kind, policy in value.policies.items()}
    changed = {kind for kind, before in policies(db).items() if before != saved[kind]}
    reconsider_queued(db, changed)
    config.organization = {**(config.organization or {}), 'notification_policies': saved}
    config.revision += 1
    security_event(db, 'notifications.policy_updated', actor_id=claims['_user_id'], details=saved)
    db.flush()
    result = admin_view(db, config)
    db.commit()
    return result


def own_context(token=Depends(valid_access_token), db: Session = Depends(get_db)):
    config = get_configuration(db, locked=True)
    user = db.query(User).filter_by(keycloak_id=token['sub'], is_active=True).with_for_update().first()
    if not user:
        raise HTTPException(403, 'Aktives Benutzerkonto erforderlich.')
    return db, config, user, roles_for(token)


def personal_view(db, config, user, roles):
    pref = db.get(NotificationPreference, user.id)
    types = catalog(db)
    for item in types:
        value = (pref.intervals or {}).get(item['kind']) if pref else None
        item['override'] = value if allowed_interval(item['kind'], value) else None
        item['effective_interval'] = effective_interval(db, item['kind'], user.id)
        if treasury_schedule(item['kind'], roles) and item['interval'] != 'never':
            item['treasury_daily'] = True
            item['interval'] = 'daily'
            if item['effective_interval'] != 'never':
                item['effective_interval'] = 'daily'
    return {'revision': pref.revision if pref else 0, 'policy_revision': config.revision,
            'intervals': INTERVALS, 'types': types}


@router.get('/users/me/notifications')
def read_personal(context=Depends(own_context)):
    db, config, user, roles = context
    result = personal_view(db, config, user, roles)
    db.commit()
    return result


@router.put('/users/me/notifications')
def update_personal(value: PersonalUpdate, context=Depends(own_context)):
    db, config, user, roles = context
    pref = db.get(NotificationPreference, user.id)
    if value.revision != (pref.revision if pref else 0) or value.policy_revision != config.revision:
        raise HTTPException(409, 'Die Einstellungen wurden geändert. Bitte neu laden.')
    configured = policies(db)
    for kind, interval in value.intervals.items():
        if kind not in KINDS or not allowed_interval(kind, interval):
            raise HTTPException(422, 'Unbekannte Mail-Art oder ungültiges Intervall.')
        if not configured[kind]['user_overridable'] or configured[kind]['interval'] == 'never':
            raise HTTPException(422, 'Persönliche Abweichungen sind für diese Mail-Art nicht freigegeben.')
        if KINDS[kind].important and interval == 'never':
            raise HTTPException(422, 'Wichtige Benachrichtigungen können nur durch die Administration abgeschaltet werden.')
    previous = pref.intervals or {} if pref else {}
    changed = {kind for kind in KINDS if previous.get(kind) != value.intervals.get(kind)}
    reconsider_queued(db, changed, user.email)
    if pref is None:
        pref = NotificationPreference(user_id=user.id, revision=0)
        db.add(pref)
    pref.intervals, pref.revision = value.intervals, pref.revision + 1
    db.flush()
    result = personal_view(db, config, user, roles)
    db.commit()
    return result
