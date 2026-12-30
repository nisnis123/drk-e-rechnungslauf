"""Reconcile current tasks and enqueue digests atomically with durable receipts.

The singleton schedule row serializes workers. It never performs external mail
delivery; the existing outbox handles confirmed and ambiguous delivery separately.
"""
from core.board import board_name
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256

from sqlalchemy.orm import defer
from sqlalchemy import and_, or_

from core.browser_sessions import get_configuration, utcnow
from core.config import settings
from core.notification_policy import BERLIN, KINDS, delivery_interval, effective_interval, hourly_cutoff, is_due
from core.access import FINANCE_ROLES
from models.budget import Budget
from core.mailbox_state import transport
from core import failed_delivery
from core.notification_recipients import recipients
from core.org_memberships import responsible_users
from models.invoice import Invoice, InvoiceStatus
from models.mail_outbox import MailOutbox
from core.operations import on_commit
from models.notifications import (NotificationSchedule, NotificationWindow,
                                  OutgoingCompletionNotice, TaskNotificationReceipt, NotificationEvent)
from models.user import User
from models.workflows import Workflows
from workflows.action_validaton_utils import ActionValidationUtils
from workflows.notifications import internal_mail
from core.payment_detection import block_pending, collection_step, invoice_has_discount, restored_transfer

CLOSED = {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
          InvoiceStatus.OUT_PROCESS_CLOSED, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED}
PAID = {InvoiceStatus.PAID, InvoiceStatus.OUT_PROCESS_CLOSED, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED}
TASK_KINDS = {'task', 'tasks', 'outgoing_send'}
COMPLETION_ACTIONS = {'workflow.paid', 'workflow.MARK_AS_PAID', 'workflow.PROCESS_CLOSED', 'invoice.balance_settled'}


def queue_completion(db, invoice, action, *, actor_id=None):
    """Called in the financial transaction; snapshot the immediate owners + creator."""
    if invoice.status in CLOSED:
        from workflows.notification_events import discard_progress
        discard_progress(db, invoice)
    elif action == 'payment.method_changed' and invoice.payment_method == 'transfer':
        from workflows.notification_events import discard_events
        discard_events(db, invoice, ['direct_debit_info'])
    elif action.startswith('workflow.') or action == 'payment.method_changed':
        from processes.rules import current_step
        step = current_step(db, invoice.id)
        if collection_step(invoice, step) and not invoice.bank_review:
            from core.role_recipients import treasury_bcc
            change = 'Zahlungsart von Überweisung auf Lastschrift geändert. ' if action == 'payment.method_changed' else ''
            mail = internal_mail(db=db, invoice=invoice, kind='direct_debit_info', actor_id=actor_id,
                subject='Lastschrift zur Kenntnis: ' + invoice.invoice_number,
                text_body=change + 'Die Rechnung ist freigegeben und wird automatisch eingezogen. Keine Überweisung tätigen. '
                          'Den tatsächlichen Einzug können Sie nach Abgleich mit dem Konto bestätigen.')
            mail.add_address('to', treasury_bcc(db))
            mail.send()
    if action not in COMPLETION_ACTIONS or not invoice.is_outgoing or invoice.status not in PAID:
        return
    from core.org_memberships import effective_responsible_users
    users = effective_responsible_users(db, invoice.budget.org_unit) if invoice.budget else []
    creator = db.get(User, invoice.creator_id) if invoice.creator_id else None
    if creator and creator.is_active:
        users.append(creator)
    from workflows.notification_events import actor_address
    email = actor_address(db, actor_id)
    for user_id in {u.id for u in users if u.id != actor_id and
                    (not email or (u.email or '').strip().casefold() != email)}:
        if not db.get(OutgoingCompletionNotice, (invoice.id, user_id)):
            db.add(OutgoingCompletionNotice(invoice_id=invoice.id, user_id=user_id, completed_at=utcnow()))


@dataclass
class Task:
    invoice: Invoice
    step: Workflows
    key: str
    last_activity: datetime
    assigned_at: datetime
    actor_id: int | None = None
    payment_change: str | None = None
    discount_options: tuple[dict, ...] = ()

    @property
    def outgoing_send(self):
        return self.invoice.is_outgoing and self.step.step_id == 'SENT2CUSTOMER'

    @property
    def available_at(self):
        return self.assigned_at + timedelta(hours=1) if self.outgoing_send else self.assigned_at

    @property
    def awaiting_payment(self):
        return self.invoice.is_outgoing and self.step.step_id in {
            'REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED'}

    def reminder_at(self):
        if self.awaiting_payment:
            # A date-only payment term includes the whole due day. No guessed
            # deadline for legacy records without a due date.
            due = self.invoice.due_date
            if not due:
                return None
            earliest = due.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None) + timedelta(days=1)
            if (self.invoice.return_review or {}).get('pending'):
                return None
            until = (self.invoice.return_review or {}).get('pause_until')
            return max(earliest, datetime.fromisoformat(until)) if until else earliest
        days = ((getattr(self.step, 'auth_rules', None) or {}).get('review') or {}).get('reminder_days')
        return workdays(self.last_activity, days) if days else self.last_activity + timedelta(days=4)

    def escalation_at(self):
        days = ((getattr(self.step, 'auth_rules', None) or {}).get('review') or {}).get('escalation_days')
        return workdays(self.reminder_at(), days) if days else self.reminder_at() + timedelta(days=3)

    def detail(self, now):
        from processes.rules import question
        if question(self.step):
            return 'Rückfrage zur Prüfung beantworten. Die Freigabe bleibt offen.'
        if self.invoice.bank_review:
            if self.step.step_id == 'MARK_AS_PAID':
                return 'Kontoauszug bestätigen. Zahlung bereits erfolgt. Keine neue Zahlung veranlassen.'
            if self.step.step_id == 'LEAD_APPROVAL':
                return 'Leitungsfreigabe ausstehend · Zahlung bereits erfasst'
            if self.step.step_id == 'BUDGET_APPROVAL':
                return 'Sachliche Nachprüfung · Zahlung bereits erfasst'
            return 'Sachliche Nachprüfung nach Zahlung · ' + self.step.action
        if self.awaiting_payment:
            detail = 'Zahlungsfrist abgelaufen am ' + self.invoice.due_date.strftime('%d.%m.%Y') + '. Zahlungseingang prüfen.'
            if self.step.step_id == 'REMINDER_1_SENT':
                detail += ' Bei Bedarf die erste Erinnerung versenden.'
            return detail
        days = max(0, (now - self.last_activity).days)
        age = f' · {days} T. offen' if days else ''
        action = failed_delivery.LABEL if failed_delivery.pending(self.invoice) else self.step.action
        lines = [f'Nächster Schritt: {action}{age}']
        if self.payment_change:
            reason = ' wegen Skonto automatisch' if self.payment_change == 'payment.method_migrated' else ''
            lines.append(f'Zahlungsart{reason} von Lastschrift auf Überweisung geändert. '
                         'Vor der Überweisung prüfen, ob der Lieferant bereits eingezogen hat oder noch einziehen wird.')
        if self.discount_options:
            today = now.replace(tzinfo=timezone.utc).astimezone(BERLIN).date()
            valid = [o for o in self.discount_options if date.fromisoformat(o['deadline']) >= today]
            for option in valid[:3]:
                rate = format(Decimal(option['percent']).normalize(), 'f').replace('.', ',')
                day = date.fromisoformat(option['deadline']).strftime('%d.%m.%Y')
                amount = f"{Decimal(option['amount']):.2f}".replace('.', ',')
                lines.append(f'{rate} % Skonto bis {day} · Zahlbetrag {amount} {self.invoice.currency}')
            if len(valid) > 3:
                lines.append('Weitere Skontostufen in der Rechnung.')
            if not valid:
                lines.append('Skontofrist abgelaufen. Bitte den regulären Zahlbetrag prüfen.')
        return '\n'.join(lines)


def workdays(start, days):
    while days:
        start += timedelta(days=1)
        if start.weekday() < 5:
            days -= 1
    return start


def open_tasks(db):
    pending_mail = {row[0] for row in db.query(MailOutbox.invoice_id).filter(
        MailOutbox.invoice_id.is_not(None), MailOutbox.state.notin_(['sent', 'cancelled']))}
    tasks = []
    for invoice in db.query(Invoice).options(defer(Invoice.file_blob), defer(Invoice.xml_blob)).filter(or_(
            and_(Invoice.is_archived.is_(False), Invoice.status.notin_(CLOSED)),
            and_(Invoice.is_outgoing.is_(False), Invoice.payment_method == 'direct_debit',
                 Invoice.status == InvoiceStatus.REJECTED, Invoice.direct_debit_blocked_at.is_(None)))).order_by(Invoice.created_at, Invoice.id):
        if invoice.id in pending_mail or not invoice.budget or not invoice.process_version_id:
            continue
        if invoice.is_outgoing and invoice.status == InvoiceStatus.OUT_DRAFT_CREATED:
            continue
        steps = db.query(Workflows).filter_by(invoice_id=invoice.id).order_by(Workflows.step_position).all()
        from processes.rules import current as current_review_step
        step = current_review_step(steps)
        issue = failed_delivery.pending(invoice)
        if issue:
            step = next((s for s in steps if s.step_id == 'SENT2CUSTOMER' and s.completed), None)
        from core.budget_monitoring import board_task
        if board_task(db, invoice, step):
            step = Workflows(step_id='BUDGET_LIMIT_APPROVAL', step_position=0,
                             action='Einzelausgabe genehmigen', description=f'Budget gesperrt · Freigabe durch {board_name(db, invoice.budget)}')
        from core.customer_refunds import delivery_action
        from core.self_billing import delivery
        if action := delivery_action(invoice, step):
            if delivery(invoice):
                continue
            step = Workflows(step_id='REFUND_DELIVERY', step_position=0, action=action, description=action)
        if block_pending(invoice):
            # An operational follow-up to rejection, outside the signed approval
            # process. This virtual task is never persisted as an approval step.
            step = Workflows(step_id='BLOCK_DIRECT_DEBIT', step_position=0,
                             action='Lastschrift blockieren', description='Lastschrift blockieren')
        elif collection_step(invoice, step) and not invoice.bank_review:
            continue
        from core.receipt_waiver import pending as pending_waiver
        if pending_waiver(invoice):
            step = Workflows(step_id='WAIVER_APPROVAL', step_position=0,
                             action='Verzicht auf Restbetrag prüfen', description='Verzicht auf Restbetrag prüfen')
        if not step:
            continue
        completed = [s.completed_at for s in steps if s.completed and s.completed_at]
        assigned_at = max([v for v in [invoice.created_at, *completed] if v], default=invoice.updated_at)
        if issue:
            assigned_at = datetime.fromisoformat(issue['at'])
        last_activity = max(assigned_at, invoice.updated_at or assigned_at)
        # Edits reset inactivity, but do not resend the same task. A new process,
        # budget, preceding approval or next step is a new assignment.
        identity = (invoice.process_version_id, invoice.process_branch, invoice.budget_id,
                    step.step_id, step.step_position, max(completed).isoformat() if completed else '',
                    tuple(sorted((a.budget_id, a.approved_by or 0, a.lead_approved_by or 0) for a in invoice.budget_allocations)))
        if invoice.is_outgoing and step.step_id == 'REMINDER_1_SENT':
            # The treasury digest quotes this date, including when both dates are overdue.
            identity += (invoice.due_date.date() if invoice.due_date else None,)
        exchange = (getattr(step, 'review_evidence', None) or {}).get('exchange')
        if exchange:
            identity += ('review', len(exchange), exchange[-1]['at'])
        if step.step_id == 'WAIVER_APPROVAL':
            identity += (invoice.version,)
            assigned_at = datetime.fromisoformat(invoice.waiver_request['requested_at'])
            last_activity = max(last_activity, assigned_at)
        if issue:
            identity += (issue['message_id'],)
        from core.budget_monitoring import requirements, PAYMENT_STEPS
        if step.step_id in PAYMENT_STEPS | {'BUDGET_LIMIT_APPROVAL'}:
            controls = requirements(db, invoice)
            if controls:
                identity += (tuple((r['budget_id'], r['monitoring']['policy_revision'],
                                    r['required'], str(r['approved_at'])) for r in controls),)
        from models.audit import AuditEvent
        latest = db.query(AuditEvent.actor_id).filter_by(entity_type='invoice', entity_id=str(invoice.id)).order_by(AuditEvent.id.desc()).first()
        actor_id = latest.actor_id if latest else next((s.completed_by for s in reversed(steps) if s.completed), invoice.creator_id)
        if step.step_id == 'BUDGET_LIMIT_APPROVAL':
            actor_id = None
        change, options = None, ()
        if (step.step_id in PAYMENT_STEPS and not invoice.is_outgoing and not invoice.bank_review
                and invoice.payment_method == 'transfer' and not invoice.is_supplier_credit):
            change = restored_transfer(db, invoice)
            if change:
                identity += (change.id,)
                # The restored payment task must reach treasury even when the cashier made the change.
                actor_id = None
            if invoice_has_discount(invoice):
                from core.invoice_balance import balance
                from core.payment_discount import payment_options
                options = tuple(sorted(payment_options(invoice, balance(db, invoice)), key=lambda o: o['deadline']))
        tasks.append(Task(invoice, step, sha256(repr(identity).encode()).hexdigest(), last_activity, assigned_at,
                          actor_id, change.action if change else None, options))
    return tasks


def task_recipients(db, task, people):
    if task.step.step_id == 'REFUND_DELIVERY':
        from core.self_billing import delivery_role
        from workflows.approval_policy import payment_permission
        return [person for person in people if person.can_read(task.invoice)
                and delivery_role(db, task.invoice, person.user_id, person.roles, direct_only=True)
                and payment_permission(db, task.invoice, person.user_id, before_self_billing_delivery=True)[0]]
    if task.step.step_id == 'WAIVER_APPROVAL':
        from core.receipt_waiver import reviewers
        allowed = reviewers(db, task.invoice)
        return [person for person in people if person.user_id in allowed and person.can_read(task.invoice)]
    result = []
    for person in people:
        from processes.units import assigned
        if not person.can_read(task.invoice) and not assigned(db, person.user_id, task.step):
            continue
        from processes.rules import question
        if question(task.step):
            if person.user_id and person.user_id == task.invoice.creator_id:
                result.append(person)
            continue
        if task.step.step_id == 'BUDGET_LIMIT_APPROVAL':
            from core.budget_monitoring import requirements
            if any(r['required'] and r['can_approve'] for r in requirements(db, task.invoice, person.user_id)):
                result.append(person)
            continue
        if task.invoice.bank_review and task.step.step_id == 'MARK_AS_PAID':
            from core.bank_review import admission
            if 'treasurer' in person.roles and person.user_id and admission(db, task.invoice, person.user_id) == (True, '', False):
                result.append(person)
            continue
        if task.step.step_id == 'BLOCK_DIRECT_DEBIT':
            if 'treasurer' in person.roles and block_pending(task.invoice):
                result.append(person)
            continue
        validator = ActionValidationUtils(db, person.user_id if person.user_id is not None else -1,
            task.invoice, task.step, 'treasurer' in person.roles, roles=person.roles)
        allowed, _ = validator.validate_step_permissions(direct_responsibility=True)
        if allowed:
            result.append(person)
    return result


def task_assignments(db, tasks, people):
    assigned = defaultdict(dict)
    for task in tasks:
        for person in task_recipients(db, task, people):
            assigned[person.key][task.invoice.id] = task
    return assigned


def actionable_assignments(db, assigned, *, treasury=(), now=None):
    from workflows.notification_events import actor_address
    cutoff = hourly_cutoff(now or utcnow())

    def actionable(email, task):
        if not task.awaiting_payment:
            return email != actor_address(db, task.actor_id)
        # The deadline creates a new task even for the cashier who sent the invoice.
        if email not in treasury or task.step.step_id != 'REMINDER_1_SENT':
            return False
        earliest = task.reminder_at()
        return earliest is not None and earliest <= cutoff

    return {email: {id: task for id, task in portfolio.items() if actionable(email, task)}
            for email, portfolio in assigned.items()}


def task_snapshot_is_current(db, mail, assigned):
    """Check the whole immutable digest; stale digests must be rebuilt, not sent."""
    windows = [w for w in db.query(NotificationWindow).filter_by(mail_id=mail.id) if w.kind in TASK_KINDS]
    if not windows or any(mail.recipients != [w.recipient] for w in windows):
        return False
    kinds = {w.kind for w in windows}
    for window in windows:
        receipts = db.query(TaskNotificationReceipt).filter_by(
            recipient=window.recipient, queued_at=window.queued_at).all()
        current = assigned.get(window.recipient, {})
        if not receipts or any(not (task := current.get(row.invoice_id)) or task.key != row.task_key or
                               (task.outgoing_send and ('outgoing_send' not in kinds or task.available_at > window.queued_at))
                               for row in receipts):
            return False
    return True


def reconcile_task_snapshots(db, assigned):
    # Includes snapshots queued by an older release with inherited recipients.
    # Never withdraw a message that may already have reached the mail server.
    from workflows.notification_events import withdraw_snapshot
    for mail in db.query(MailOutbox).options(defer(MailOutbox.message)).filter(
            MailOutbox.purpose.in_(['notification.' + kind for kind in TASK_KINDS]),
            MailOutbox.state == 'queued', MailOutbox.attempt_count == 0).with_for_update():
        if not task_snapshot_is_current(db, mail, assigned):
            withdraw_snapshot(db, mail)
    db.flush()


def supervisors(db, task, people):
    # Escalate above the responsible leadership for a leadership approval;
    # otherwise start above the invoice's immediate budget unit.
    from core.org_memberships import responsibility_unit
    own = task.invoice.budget.org_unit
    unit = (responsibility_unit(db, own.parent if own else None, elected_only=True)
            if task.step.step_id in {'LEAD_APPROVAL', 'PENDING_GL_APPROVAL'} else responsibility_unit(db, own))
    unit = unit.parent if unit else None
    visited = set()
    by_user = defaultdict(list)
    for person in people:
        by_user[person.user_id].append(person)
    while unit and unit.id not in visited:
        visited.add(unit.id)
        if not unit.is_archived:
            result = [person for user in responsible_users(db, unit.id)
                      for person in by_user[user.id] if person.can_read(task.invoice)]
            if result:
                return result
        unit = unit.parent
    return []


def local_time(value):
    return value.replace(tzinfo=timezone.utc).astimezone()


def available(db, email, kind, now, *, interval, first_at=None, content_key=None, hour=16):
    window = db.get(NotificationWindow, (email, kind))
    latest = None
    if window:
        mail = db.get(MailOutbox, window.mail_id) if window.mail_id else None
        if mail and mail.state not in {'sent', 'cancelled'}:
            return False
        latest = max(window.queued_at, mail.sent_at or window.queued_at) if mail else window.queued_at
        if interval == 'immediate' and content_key and window.content_key == content_key and (not mail or mail.state == 'sent'):
            return False
    return is_due(interval, now, first_at or now, latest, hour=hour)


def send(db, email, kind, now, subject, body, items, content_key=None, *, batch=None):
    if batch is not None:
        mail_id = batch.add(email, kind, subject, body, items)
    else:
        mail = internal_mail(db=db, subject=subject, text_body=body, items=items, purpose='notification.' + kind)
        mail.add_address('to', email)
        mail.send()
        mail_id = mail.outbox_id
    window = db.get(NotificationWindow, (email, kind))
    if window is None:
        window = NotificationWindow(recipient=email, kind=kind)
        db.add(window)
    window.queued_at, window.mail_id, window.content_key = now, mail_id, content_key
    return mail_id


def receipt(db, email, task, now):
    row = db.get(TaskNotificationReceipt, (task.invoice.id, email))
    if row is None:
        row = TaskNotificationReceipt(invoice_id=task.invoice.id, recipient=email)
        db.add(row)
    row.task_key, row.queued_at = task.key, now


def dispatch_tasks(db, tasks_by_email, treasury, now, people, *, batch=None):
    count = 0
    by_email = {p.key: p for p in people}
    for email, assigned in sorted(tasks_by_email.items()):
        groups = defaultdict(list)
        for task in assigned.values():
            kind = 'outgoing_send' if task.outgoing_send else 'tasks' if email in treasury else 'task'
            groups[kind].append(task)
        for kind, tasks in groups.items():
            interval = delivery_interval(db, kind, by_email[email])
            if interval != 'immediate':
                tasks = [task for task in tasks if task.available_at <= hourly_cutoff(now)]
            if kind != 'tasks':
                tasks = [t for t in tasks if not (previous := db.get(TaskNotificationReceipt, (t.invoice.id, email)))
                         or previous.task_key != t.key]
            if not tasks or not available(db, email, kind, now, interval=interval,
                                          first_at=min(t.available_at for t in tasks)):
                continue
            send(db, email, kind, now, 'Offene Rechnungsaufgaben', '',
                 [(t.invoice, t.detail(now)) for t in tasks], batch=batch)
            for task in tasks:
                receipt(db, email, task, now)
            count += 1
    return count


def dispatch_completions(db, people, now, *, batch=None):
    by_user = defaultdict(list)
    for person in people:
        by_user[person.user_id].append(person)
    by_email = defaultdict(list)
    for notice in db.query(OutgoingCompletionNotice).filter_by(processed_at=None).order_by(
            OutgoingCompletionNotice.completed_at, OutgoingCompletionNotice.invoice_id):
        invoice = db.get(Invoice, notice.invoice_id)
        allowed = [p for p in by_user[notice.user_id] if invoice and p.can_read(invoice)]
        if not allowed or invoice.status not in PAID:
            notice.processed_at = now
            continue
        for person in allowed:
            by_email[person.key].append((notice, invoice))
    count = 0
    users = {p.key: p.user_id for p in people}
    for email, entries in sorted(by_email.items()):
        interval = effective_interval(db, 'completed', users[email])
        if interval == 'never':
            for notice, _ in entries:
                notice.processed_at = now
            continue
        if not available(db, email, 'completed', now, interval=interval, first_at=min(n.completed_at for n, _ in entries)):
            continue
        if interval != 'immediate':
            entries = [(notice, invoice) for notice, invoice in entries if notice.completed_at <= hourly_cutoff(now)]
        unique = {i.id: i for _, i in entries}
        mail_id = send(db, email, 'completed', now, 'Abgeschlossene Ausgangsrechnungen',
            'Diese Ausgangsrechnungen sind abgeschlossen.',
            [(i, 'Zahlungseingang bestätigt.') for i in unique.values()], batch=batch)
        for notice, _ in entries:
            notice.processed_at, notice.mail_id = now, mail_id
        count += 1
    return count


def reminder_portfolios(db, tasks, assigned, people, now):
    cutoff = hourly_cutoff(now)
    eligible = {task.invoice.id for task in tasks if task.available_at <= cutoff and
                (not task.awaiting_payment or (task.reminder_at() is not None and cutoff >= task.reminder_at()))}
    supervisory = defaultdict(dict)
    for task in tasks:
        if task.invoice.id not in eligible or cutoff < task.escalation_at():
            continue
        for person in supervisors(db, task, people):
            if task.invoice.id not in assigned.get(person.key, {}):
                supervisory[person.key][task.invoice.id] = task
    result = {}
    for person in people:
        email = person.key
        own = {id: t for id, t in assigned.get(email, {}).items() if id in eligible}
        escalation = supervisory[email]
        due = [task.reminder_at() for task in own.values() if cutoff >= task.reminder_at()]
        due += [task.escalation_at() for task in escalation.values()]
        if not due:
            continue
        portfolio = {**escalation, **own}
        key = sha256(repr(sorted((t.invoice.id, t.key, t.last_activity.isoformat(),
            t.reminder_at().isoformat(), t.invoice.id in escalation) for t in portfolio.values())).encode()).hexdigest()
        result[email] = {'tasks': portfolio, 'key': key, 'person': person,
                         'first_at': min(due), 'escalation': escalation}
    return result


def reminder_snapshot_is_current(db, mail, current):
    window = db.query(NotificationWindow).filter_by(mail_id=mail.id, kind='reminder').first()
    entry = current.get(window.recipient) if window else None
    return bool(entry and mail.recipients == [window.recipient] and window.content_key == entry['key'])


def dispatch_reminders(db, tasks, assigned, people, now, *, batch=None):
    from workflows.notification_events import withdraw_snapshot
    current = reminder_portfolios(db, tasks, assigned, people, now)
    for mail in db.query(MailOutbox).options(defer(MailOutbox.message)).filter_by(
            purpose='notification.reminder', state='queued', attempt_count=0).with_for_update():
        if not reminder_snapshot_is_current(db, mail, current):
            withdraw_snapshot(db, mail)
    db.flush()
    count = 0
    for email, entry in sorted(current.items()):
        interval = delivery_interval(db, 'reminder', entry['person'])
        if not available(db, email, 'reminder', now, interval=interval,
                         first_at=entry['first_at'], content_key=entry['key']):
            continue
        items = []
        for task in entry['tasks'].values():
            if task.invoice.id in entry['escalation']:
                responsibility = task.step.responsible or 'zuständige Bearbeitung'
                status = ('Zahlungsfrist abgelaufen' if task.awaiting_payment else 'Frist überschritten' if (task.step.auth_rules or {}).get('review') else 'Seit mindestens 7 Tagen offen')
                detail = f'Eskalation zur Kenntnis · {status}. Zuständig: {responsibility}.'
            else:
                detail = task.detail(now)
            items.append((task.invoice, detail))
        send(db, email, 'reminder', now, 'Offene Rechnungsvorgänge', '', items,
             content_key=entry['key'], batch=batch)
        count += 1
    return count


def current_invoice_event(db, event, invoice, assigned):
    if invoice is None:
        return False
    if event.kind in {'status', 'approval', 'direct_debit_info'} and (invoice.is_archived or invoice.status in CLOSED):
        return False
    if event.kind == 'bank_warning':
        from core.bank_review import board_addresses
        return event.recipient in board_addresses(db, invoice)
    if event.kind == 'approval':
        task = assigned.get(event.recipient, {}).get(invoice.id)
        return bool(task and task.step.step_id in {'LEAD_APPROVAL', 'PENDING_GL_APPROVAL'}
                    and task.assigned_at <= event.created_at)
    if event.kind == 'status':
        return not db.query(Workflows.invoice_id).filter_by(invoice_id=invoice.id, completed=True).filter(
            Workflows.completed_at > event.created_at).first()
    if event.kind == 'incoming_cancellation':
        from models.incoming_cancellation import IncomingCancellation
        case = db.query(IncomingCancellation).filter_by(original_invoice_id=invoice.id).first()
        return bool(case and (case.confirmed_at is None or case.confirmed_at <= event.created_at))
    if event.kind == 'direct_debit_info':
        from processes.rules import current_step
        step = current_step(db, invoice.id)
        return not invoice.bank_review and collection_step(invoice, step)
    return True


def dispatch_events(db, people, now, assigned, *, batch=None):
    by_email = {p.key: p for p in people}
    groups = defaultdict(list)
    info_text = {}

    def skip(event, reason):
        event.processed_at = now
        on_commit(db, "notification.dispatch", origin_id=event.request_id, state="skipped",
                  code=reason, step=event.kind.upper(), count=0)

    for event in db.query(NotificationEvent).filter_by(processed_at=None).order_by(NotificationEvent.created_at, NotificationEvent.id):
        person = by_email.get(event.recipient)
        invoice = db.get(Invoice, event.invoice_id) if event.invoice_id else None
        budget = db.get(Budget, event.budget_id) if event.budget_id else None
        if event.kind in {'budget_warning', 'budget_locked'}:
            from core.budget_monitoring import notice_current
            if not notice_current(db, event, budget):
                skip(event, 'NOTICE_SUPERSEDED')
                continue
        allowed = person and ((invoice and person.can_read(invoice)) or
            (budget and (person.roles & FINANCE_ROLES or budget.org_unit_id in person.org_ids)))
        if event.kind == 'process_info':
            from processes.units import information_text
            info_text[event.id] = information_text(db, invoice, event, person)
            allowed = bool(info_text[event.id])
        if not allowed or event.kind not in KINDS:
            skip(event, 'RECIPIENT_INELIGIBLE' if not allowed else 'UNKNOWN_KIND')
            continue
        if event.invoice_id and not current_invoice_event(db, event, invoice, assigned):
            skip(event, 'NOTICE_SUPERSEDED')
            continue
        interval = delivery_interval(db, event.kind, person)
        if interval == 'never':
            skip(event, 'DELIVERY_DISABLED')
            continue
        first_at = event.created_at
        if event.source_mail_id:
            source = db.get(MailOutbox, event.source_mail_id)
            if not source or source.state == 'cancelled':
                skip(event, 'SOURCE_UNAVAILABLE')
                continue
            if source.state != 'sent':
                continue
            first_at = max(first_at, source.sent_at or first_at)
        if interval == 'immediate' or first_at <= hourly_cutoff(now):
            groups[(event.recipient, event.kind, interval)].append((event, invoice or budget, first_at))
    count = 0
    for (email, kind, interval), entries in sorted(groups.items(), key=lambda item: item[0][1] in {'budget_warning','bank_warning'}):
        joining_digest = kind in {'budget_warning','bank_warning'} and now.minute == 0 and batch is not None and email in batch.mails
        if not joining_digest and not available(db, email, kind, now, interval=interval, first_at=min(e[2] for e in entries)):
            continue
        # Repeated changes to a single transaction form one row, retaining all distinct information.
        rows = {}
        for event, item, _ in entries:
            key = (event.invoice_id, event.budget_id)
            if key not in rows:
                rows[key] = (item, [])
            detail = info_text.get(event.id, event.detail)
            if detail not in rows[key][1]:
                rows[key][1].append(detail)
        if kind == 'process_info':
            # No document link or confidential memo for information-only recipients.
            body = '\n\n'.join(f'Rechnung {item.invoice_number} · ' + '\n'.join(details)
                               for item, details in rows.values())
            mail_id = send(db, email, kind, now, KINDS[kind].label, body, [])
        else:
            mail_id = send(db, email, kind, now, KINDS[kind].label,
                '', [(item, '\n\n'.join(details)) for item, details in rows.values()], batch=batch)
        for event, _, _ in entries:
            event.processed_at, event.mail_id = now, mail_id
        for origin_id in {event.request_id for event, _, _ in entries if event.request_id}:
            on_commit(db, "notification.linked", origin_id=origin_id, mail_id=mail_id)
        count += 1
    return count


def run_notifications(db, *, now=None):
    """Caller commits, including every mail and receipt, or rolls back everything."""
    now = now or utcnow()
    get_configuration(db, locked=True)
    schedule = db.query(NotificationSchedule).filter_by(id=1).with_for_update(skip_locked=True).first()
    if schedule is None or (schedule.last_checked_at and now.replace(second=0, microsecond=0) <= schedule.last_checked_at.replace(second=0, microsecond=0)):
        return 0
    active = transport(db)
    if (active and not active['outgoing_enabled']) or (not active and not (settings.LOCAL_DEMO_MODE and settings.MAIL_ENABLED)):
        return 0
    if not get_configuration(db).active_provider:
        return 0
    people = recipients(db)
    tasks = open_tasks(db)
    assigned = task_assignments(db, tasks, people)
    treasury = {p.key for p in people if 'treasurer' in p.roles}
    actionable = actionable_assignments(db, assigned, treasury=treasury, now=now)
    from workflows.notification_batch import NotificationBatch, reconcile_digests, merge_pending_digests
    reconcile_digests(db, people, now)
    reconcile_task_snapshots(db, actionable)
    from workflows.inbox_notifications import dispatch_inbox_reminders
    from core.incoming_cancellation import queue_notifications
    queue_notifications(db,people)

    def dispatch():
        batch = NotificationBatch(db, people, assigned, now)
        dispatch_tasks(db, actionable, treasury, now, people, batch=batch)
        dispatch_completions(db, people, now, batch=batch)
        dispatch_reminders(db, tasks, assigned, people, now, batch=batch)
        dispatch_inbox_reminders(db, people, now, batch=batch)
        dispatch_events(db, people, now, assigned, batch=batch)
        batch.flush()
        return batch

    batch = dispatch()
    notified = set(batch.mails)
    if merge_pending_digests(db, batch, people, now):
        notified.update(dispatch().mails)
    count = len(notified)
    schedule.last_checked_at = now
    db.flush()
    return count
