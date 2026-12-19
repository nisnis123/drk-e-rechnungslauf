"""One transactional outbox snapshot per recipient, across notification kinds."""
from collections import defaultdict
from functools import cached_property

from sqlalchemy.orm import defer

from core.access import FINANCE_ROLES
from core.operations import discard_provisional_mail
from core.notification_policy import KINDS, delivery_hour, delivery_interval, hourly_cutoff, in_delivery_slot
from models.budget import Budget
from models.invoice import Invoice
from models.mail_outbox import MailOutbox
from models.notifications import NotificationEvent, NotificationWindow, OutgoingCompletionNotice
from workflows.notifications import internal_mail
from workflows.notification_dispatch import TASK_KINDS


ACTION_KINDS = TASK_KINDS | {'approval'}


def notification_kinds(mail):
    if mail.notification_kinds:
        return set(mail.notification_kinds)
    return {mail.purpose.removeprefix('notification.')} if (mail.purpose or '').startswith('notification.') else set()


class NotificationBatch:
    def __init__(self, db, people, assigned, now):
        self.db = db
        self.people = {person.key: person for person in people}
        self.assigned, self.now = assigned, now
        self.parts = defaultdict(list)
        self.mails = {}

    def add(self, email, kind, subject, body, items):
        email = email.strip().casefold()
        items = list(items)
        if email not in self.mails:
            # Reserve the real outbox ID so events, windows and completion
            # notices all reference the same mail in this transaction.
            mail = internal_mail(db=self.db, subject=subject, text_body=body,
                                 items=items, purpose='notification.' + kind)
            mail.add_address('to', email)
            mail.send()
            self.mails[email] = self.db.get(MailOutbox, mail.outbox_id)
        self.parts[email].append((kind, subject, body, items))
        return self.mails[email].id

    def flush(self):
        # Production sessions disable autoflush. Event dispatch may have added
        # the last window after the final outbox insert; get() cannot see a
        # pending row until it is flushed. Keep everything in this transaction.
        self.db.flush()
        for email, parts in self.parts.items():
            rows = {}
            alerts = []
            for kind, _, body, items in parts:
                for item, detail in items:
                    if kind == 'bank_warning':
                        alerts.append((item, detail))
                        continue
                    key = (type(item), item.id)
                    entry = rows.setdefault(key, {'item': item, 'action': False, 'details': []})
                    task = self.assigned.get(email, {}).get(item.id) if isinstance(item, Invoice) else None
                    entry['action'] |= (
                        kind in ACTION_KINDS or (kind == 'reminder' and task is not None)
                        or (kind == 'inbox_reminder' and 'secretary' in self.people[email].roles)
                    )
                    if kind == 'approval' and task:
                        detail = task.detail(self.now)
                    if kind == 'incoming_cancellation' and 'treasurer' in self.people[email].roles:
                        from models.incoming_cancellation import IncomingCancellation
                        refund = self.db.query(IncomingCancellation).filter_by(
                            original_invoice_id=item.id, state='refund_pending').first()
                        if refund:
                            entry['action'] = True
                            detail = f'Rückzahlung von {refund.amount:.2f} {refund.currency} prüfen und bestätigen.'
                    text = detail.strip() or body.strip()
                    if text and text not in entry['details']:
                        entry['details'].append(text)
            from core.bank_review import WARNING_TITLE
            sections = [(WARNING_TITLE, alerts)] if alerts else []
            for action, title in ((True, 'Handlungsbedarf'), (False, 'Zur Information')):
                items = [(entry['item'], '\n\n'.join(entry['details']))
                         for entry in rows.values() if entry['action'] == action]
                if items:
                    sections.append((title, items))
            snapshot = self.mails[email]
            kinds = sorted({part[0] for part in parts})
            snapshot.notification_kinds = {kind: self.db.get(
                NotificationWindow, (email, kind)).content_key for kind in kinds}
            snapshot.purpose = 'notification.' + kinds[0] if len(kinds) == 1 else 'notification.digest'
            subject = parts[0][1] if len(kinds) == 1 else 'Ihre Vorgangsübersicht'
            mail = internal_mail(db=self.db, subject=subject,
                text_body='Ihre Aufgaben und Statusmeldungen im Überblick.' if any(title == 'Handlungsbedarf' for title, _ in sections)
                else 'Informationen zu aktuellen Vorgängen.',
                sections=sections, purpose=snapshot.purpose)
            mail.add_address('to', email)
            snapshot.recipients, snapshot.message = mail.build(snapshot.sender, snapshot.id)
        self.db.flush()
        return len(self.mails)


class DigestValidator:
    """Validate every constituent before an immutable snapshot may be delivered."""
    def __init__(self, db, people, now):
        self.db, self.now = db, now
        self.people = people
        self.by_email = {person.key: person for person in people}

    @cached_property
    def tasks(self):
        from workflows.notification_dispatch import open_tasks
        return open_tasks(self.db)

    @cached_property
    def assigned(self):
        from workflows.notification_dispatch import task_assignments
        return task_assignments(self.db, self.tasks, self.people)

    @cached_property
    def actionable(self):
        from workflows.notification_dispatch import actionable_assignments
        treasury = {p.key for p in self.people if 'treasurer' in p.roles}
        return actionable_assignments(self.db, self.assigned, treasury=treasury, now=self.now)

    @cached_property
    def reminders(self):
        from workflows.notification_dispatch import reminder_portfolios
        return reminder_portfolios(self.db, self.tasks, self.assigned, self.people, self.now)

    @cached_property
    def inbox(self):
        from workflows.inbox_notifications import portfolios
        return portfolios(self.db, self.people, self.now)

    def scheduled(self, mail):
        person = self.by_email.get(mail.recipients[0]) if len(mail.recipients) == 1 else None
        return bool(person and any(kind in KINDS and delivery_interval(self.db, kind, person)
                                   not in {'immediate', 'never'} for kind in notification_kinds(mail)))

    def older_slot(self, mail):
        cutoff = hourly_cutoff(self.now)
        return self.scheduled(mail) and any(
            w.queued_at < cutoff for w in self.db.query(NotificationWindow).filter_by(mail_id=mail.id)
        )

    def in_slot(self, mail):
        person = self.by_email.get(mail.recipients[0]) if len(mail.recipients) == 1 else None
        if not person or (not mail.attempt_count and self.older_slot(mail)):
            return False
        return all(kind in KINDS and
            (interval := delivery_interval(self.db, kind, person)) != 'never' and in_delivery_slot(
                '1h' if kind in {'budget_warning','bank_warning'} and interval != 'immediate' else interval,
                self.now, hour=delivery_hour(kind, person.roles))
            for kind in notification_kinds(mail))

    def current(self, mail):
        from workflows.notification_dispatch import (PAID, current_invoice_event, reminder_snapshot_is_current,
                                                      task_snapshot_is_current)
        from workflows.inbox_notifications import snapshot_is_current
        if len(mail.recipients) != 1 or not (person := self.by_email.get(mail.recipients[0])):
            return False
        windows = self.db.query(NotificationWindow).filter_by(mail_id=mail.id).all()
        kinds = notification_kinds(mail)
        if {w.kind for w in windows} != kinds or any(w.recipient != person.key for w in windows):
            return False
        for kind in kinds:
            if kind not in KINDS or delivery_interval(self.db, kind, person) == 'never':
                return False
            if kind in TASK_KINDS:
                if not task_snapshot_is_current(self.db, mail, self.actionable):
                    return False
            elif kind == 'reminder':
                if not reminder_snapshot_is_current(self.db, mail, self.reminders):
                    return False
            elif kind == 'inbox_reminder':
                if not snapshot_is_current(self.db, mail, self.inbox):
                    return False
            elif kind == 'completed':
                notices = self.db.query(OutgoingCompletionNotice).filter_by(mail_id=mail.id).all()
                if not notices or any(not (invoice := self.db.get(Invoice, notice.invoice_id)) or
                        invoice.status not in PAID or not person.can_read(invoice) for notice in notices):
                    return False
            else:
                events = self.db.query(NotificationEvent).filter_by(mail_id=mail.id, kind=kind).all()
                if not events:
                    return False
                for event in events:
                    invoice = self.db.get(Invoice, event.invoice_id) if event.invoice_id else None
                    budget = self.db.get(Budget, event.budget_id) if event.budget_id else None
                    if kind in {'budget_warning', 'budget_locked'}:
                        from core.budget_monitoring import notice_current
                        if not notice_current(self.db, event, budget):
                            return False
                    if kind == 'process_info':
                        from processes.units import information_text
                        if not information_text(self.db, invoice, event, person):
                            return False
                        continue
                    if not ((invoice and person.can_read(invoice)) or
                            (budget and (person.roles & FINANCE_ROLES or budget.org_unit_id in person.org_ids))):
                        return False
                    if event.invoice_id and not current_invoice_event(self.db, event, invoice, self.assigned):
                        return False
                    if event.source_mail_id:
                        source = self.db.get(MailOutbox, event.source_mail_id)
                        if not source or source.state != 'sent':
                            return False
        return True


def reconcile_digests(db, people, now):
    from workflows.notification_events import withdraw_snapshot
    validator = DigestValidator(db, people, now)
    by_email = defaultdict(list)
    for mail in db.query(MailOutbox).options(defer(MailOutbox.message)).filter(
            MailOutbox.purpose.like('notification.%'), MailOutbox.state == 'queued',
            MailOutbox.attempt_count == 0).with_for_update():
        if ((now.minute == 0 and validator.older_slot(mail))
                or (mail.notification_kinds and not validator.current(mail))):
            withdraw_snapshot(db, mail)
        elif validator.in_slot(mail):
            by_email[mail.recipients[0]].append(mail)
    # Existing unattempted messages from an older release are rebuilt together.
    for mails in by_email.values():
        if len(mails) > 1:
            for mail in mails:
                withdraw_snapshot(db, mail)
    db.flush()


def merge_pending_digests(db, batch, people, now):
    """Replan unattempted mail when another kind becomes due before delivery."""
    from workflows.notification_events import withdraw_snapshot
    validator = DigestValidator(db, people, now)
    by_email = defaultdict(list)
    for mail in db.query(MailOutbox).options(defer(MailOutbox.message)).filter(
            MailOutbox.purpose.like('notification.%'), MailOutbox.state == 'queued',
            MailOutbox.attempt_count == 0).with_for_update():
        if len(mail.recipients) == 1 and mail.recipients[0] in batch.mails and validator.in_slot(mail):
            by_email[mail.recipients[0]].append(mail)
    changed = False
    for mails in by_email.values():
        if len(mails) > 1:
            changed = True
            for mail in mails:
                withdraw_snapshot(db, mail)
                if mail.id == batch.mails[mail.recipients[0]].id:
                    # This provisional row only exists in our transaction.
                    # Retain persisted cancellations as delivery history.
                    discard_provisional_mail(db, mail.id)
                    db.delete(mail)
    db.flush()
    return changed
