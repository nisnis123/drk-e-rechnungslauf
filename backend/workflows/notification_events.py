"""Record internal notifications in the same transaction as the business change."""
from core.browser_sessions import utcnow
from core.mail_diagnostics import record
from core.notification_policy import KINDS
from core.operations import on_commit, request_id
from models.notifications import NotificationEvent
from models.user import User
from workflows.mail import Mail


def actor_address(db, actor_id):
    actor = db.get(User, actor_id) if actor_id is not None else None
    return (actor.email or '').strip().casefold() if actor else ''


class NotificationMail(Mail):
    def __init__(self, *args, kind, detail, actor_id=None, invoice=None, budget=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind, self.invoice, self.budget = kind, invoice, budget
        self.detail = detail
        self.actor_id = actor_id
        self.source_mail_id = None

    def send(self):
        if self.kind not in KINDS:
            raise ValueError('Unbekannte interne Mail-Art.')
        addresses = {a.casefold() for a in self.to_addrs + self.cc_addrs + self.bcc_addrs}
        if not addresses:
            raise RuntimeError('E-Mail wurde nicht vorgemerkt: Empfänger fehlt.')
        # Own actions do not trigger information or assignment mail.
        # Later inactivity/payment reminders remain independently deliverable.
        if not KINDS[self.kind].notify_actor:
            addresses.discard(actor_address(self.db, self.actor_id))
        for email in addresses:
            self.db.add(NotificationEvent(recipient=email, kind=self.kind, request_id=request_id(),
                invoice_id=self.invoice.id if self.invoice is not None else None,
                budget_id=self.budget.id if self.budget is not None else None,
                detail=self.detail, created_at=utcnow(), source_mail_id=self.source_mail_id))
        self.db.flush()
        on_commit(self.db, "notification.recorded", count=len(addresses), step=self.kind.upper(),
                  state="pending" if addresses else "skipped", code=None if addresses else "ACTOR_EXCLUDED")
        self.status = 'Für Benachrichtigung vorgemerkt'


def withdraw_snapshot(db, mail):
    """Cancel an unattempted digest and restore its events and last sent window."""
    from models.mail_outbox import MailOutbox
    from models.notifications import NotificationWindow, OutgoingCompletionNotice, TaskNotificationReceipt
    from workflows.notification_batch import notification_kinds
    from workflows.notification_dispatch import TASK_KINDS
    if mail.state != 'queued' or mail.attempt_count:
        return False
    mail.state = 'cancelled'
    record(db, mail, 'snapshot')
    for event in db.query(NotificationEvent).filter_by(mail_id=mail.id):
        event.processed_at = event.mail_id = None
    for notice in db.query(OutgoingCompletionNotice).filter_by(mail_id=mail.id):
        notice.processed_at = notice.mail_id = None
    windows = db.query(NotificationWindow).filter_by(mail_id=mail.id).all()
    if notification_kinds(mail) & TASK_KINDS:
        for window in (w for w in windows if w.kind in TASK_KINDS):
            db.query(TaskNotificationReceipt).filter_by(recipient=window.recipient, queued_at=window.queued_at).delete(synchronize_session=False)
    for window in windows:
        previous = next((m for m in db.query(MailOutbox).filter(
            MailOutbox.state == 'sent', MailOutbox.purpose.like('notification.%'))
            .order_by(MailOutbox.sent_at.desc()) if window.recipient in m.recipients and
            window.kind in notification_kinds(m)), None)
        if previous:
            content_key = (previous.notification_kinds or {}).get(window.kind)
            window.mail_id, window.queued_at, window.content_key = previous.id, previous.sent_at, content_key
        else:
            db.delete(window)
    return True


def discard_progress(db, invoice, *, returning_to_draft=False):
    """A closed or withdrawn invoice supersedes unattempted progress messages."""
    kinds = ['status', 'approval', 'direct_debit_info']
    if returning_to_draft:
        kinds.extend(['leadership_info', 'sent_copy', 'process_info'])
    discard_events(db, invoice, kinds)


def discard_events(db, invoice, kinds):
    from core.mailbox_state import transport
    from models.mail_outbox import MailOutbox
    transport(db, locked=True)
    obsolete = db.query(NotificationEvent).filter(NotificationEvent.invoice_id == invoice.id,
        NotificationEvent.kind.in_(kinds)).all()
    for mail_id in {e.mail_id for e in obsolete if e.mail_id}:
        mail = db.query(MailOutbox).filter_by(id=mail_id).with_for_update().first()
        if mail:
            withdraw_snapshot(db, mail)
    for event in obsolete:
        event.processed_at = utcnow()
