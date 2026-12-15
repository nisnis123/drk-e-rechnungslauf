"""Reminder digests for the intake queue, before an invoice workflow exists."""
from datetime import timedelta
from hashlib import sha256

from sqlalchemy.orm import defer

from core.inbox_reminders import open_inbox_tasks, board_portfolios
from core.notification_policy import delivery_hour, effective_interval, hourly_cutoff
from models.mail_outbox import MailOutbox
from models.notifications import NotificationWindow
from workflows.notification_events import withdraw_snapshot

KIND = 'inbox_reminder'


def portfolios(db, people, now):
    tasks = open_inbox_tasks(db)
    boards = board_portfolios(tasks, now)
    secretary_due = any(now - task.last_activity >= timedelta(days=4) for task in tasks)
    result = {}
    for person in people:
        secretary = 'secretary' in person.roles
        escalated = bool(boards.get(person.user_id))
        if not (secretary and secretary_due) and not escalated:
            continue
        entry = result.setdefault(person.key, {'tasks': {}, 'escalated': False, 'first_at': now,
                                              'user_id': person.user_id, 'hour': 16})
        entry['hour'] = min(entry['hour'], delivery_hour(KIND, person.roles))
        rows = tasks if secretary else [task for task in boards[person.user_id] if now - task.last_activity >= timedelta(days=7)]
        entry['tasks'].update({task.document.id: task for task in rows})
        entry['escalated'] |= escalated
        entry['first_at'] = min(entry['first_at'], min(task.last_activity for task in rows)
                               + timedelta(days=4 if secretary else 7))
    for entry in result.values():
        cutoff = now if effective_interval(db, KIND, entry['user_id']) == 'immediate' else hourly_cutoff(now)
        entry['tasks'] = {id: task for id, task in entry['tasks'].items() if task.last_activity <= cutoff}
        entry['key'] = sha256(repr((entry['escalated'], sorted(
            (task.document.id, task.revisions, task.last_activity.isoformat())
            for task in entry['tasks'].values()))).encode()).hexdigest()
    return result


def snapshot_is_current(db, mail, current):
    window = db.query(NotificationWindow).filter_by(mail_id=mail.id, kind=KIND).first()
    entry = current.get(window.recipient) if window else None
    return bool(entry and mail.recipients == [window.recipient] and window.content_key == entry['key'])


def dispatch_inbox_reminders(db, people, now, *, batch=None):
    from workflows.notification_dispatch import available, send
    current = portfolios(db, people, now)
    for mail in db.query(MailOutbox).options(defer(MailOutbox.message)).filter_by(
            purpose='notification.' + KIND, state='queued', attempt_count=0).with_for_update():
        if not snapshot_is_current(db, mail, current):
            withdraw_snapshot(db, mail)
    db.flush()
    count = 0
    for email, entry in sorted(current.items()):
        interval = effective_interval(db, KIND, entry['user_id'])
        if not available(db, email, KIND, now, interval=interval, first_at=entry['first_at'],
                         content_key=entry['key'], hour=entry['hour']):
            continue
        cutoff = now if interval == 'immediate' else hourly_cutoff(now)
        secretary = entry['hour'] == 10
        items = [(task.document, task.detail(cutoff) if secretary else
                  'Eskalation zur Kenntnis · Seit mindestens 7 Tagen offen. Zuständig: Sekretariat.')
                 for task in entry['tasks'].values() if task.last_activity <= cutoff]
        send(db, email, KIND, now, 'Offene Rechnungseingänge', '', items, content_key=entry['key'], batch=batch)
        count += 1
    return count
