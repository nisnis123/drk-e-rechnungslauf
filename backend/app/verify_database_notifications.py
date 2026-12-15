"""Exercise concurrent scheduler transactions in the disposable integration DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4


def verify_diagnostics(client):
    """Run on the empty outbox of the fresh integration database, without a network transport."""
    import database
    from app.mail_worker import deliver_one
    from core.config import settings
    from core.operations import operation
    from workflows.mail import Mail

    def timeout(*_args):
        raise TimeoutError('Synthetic timeout')

    with patch.object(settings, 'LOCAL_DEMO_MODE', True), patch.object(settings, 'MAIL_ENABLED', True):
        with operation('api') as origin, database.SessionLocal() as db:
            mail = Mail('Synthetic', text_body='Synthetic', db=db)
            mail.add_address('to', 'diagnostic@example.org')
            mail.send()
            db.commit()
        outbox = '/api/v1/mail-outbox'
        path = f'{outbox}/{mail.outbox_id}/diagnostics/'
        reason = {'reason': 'Synthetischer Funktionstest'}
        enabled = client.post(path + 'enable', json=reason)
        assert enabled.status_code == 200 and not enabled.json()['entries'], enabled.status_code
        assert deliver_one(timeout)
        row, = client.get(outbox, params={'request_id': origin}).json()['items']
        assert row['state'] == 'uncertain' and row['id'] == mail.outbox_id
        viewed = client.post(path + 'view', json=reason)
        first, last = viewed.json()['entries']
        assert first['state'] == 'sending' and last['exception'] == 'TimeoutError'
        assert first['attempt_id'] == last['attempt_id'] == row['attempt_id']
        confirmed = client.post(f'{outbox}/{mail.outbox_id}/resolve', json={
            **reason, 'action': 'confirm_sent', 'attempt_id': row['attempt_id'], 'confirmed_external_check': True})
        assert confirmed.status_code == 200 and confirmed.json()['state'] == 'sent'
    print('PASS: Versanddiagnose verknüpft Vorgang, simulierten Timeout und manuelle Klärung.')


def verify():
    import database
    from core.config import settings
    from core.notification_recipients import Recipient
    from models.invoice import Invoice, InvoiceStatus
    from models.mail_outbox import MailOutbox
    from models.notifications import NotificationSchedule, OutgoingCompletionNotice
    from workflows.notification_dispatch import queue_completion, run_notifications
    from workflows.notification_batch import notification_kinds
    from workflows.workflows import Workflow

    # Treasury digests run daily at 17:00 Berlin time. Use two winter days
    # with a known UTC offset, independent of the test runner's clock.
    now = datetime(2026, 12, 14, 16)
    with database.SessionLocal() as db:
        invoice = Invoice(invoice_number='NOTIFICATIONS-' + uuid4().hex, description='Synthetic scheduler race',
                          amount=1, currency='EUR', budget_id=1, creator_id=1, is_outgoing=False)
        db.add(invoice)
        db.flush()
        Workflow(invoice, db).init()
        completed = Invoice(invoice_number='COMPLETION-' + uuid4().hex, description='Synthetic completed invoice',
                            amount=1, currency='EUR', budget_id=1, creator_id=1, is_outgoing=True,
                            status=InvoiceStatus.PAID, is_archived=True)
        db.add(completed)
        db.flush()
        queue_completion(db, completed, 'workflow.paid')
        invoice.created_at = invoice.updated_at = now - timedelta(hours=12)
        for notice in db.query(OutgoingCompletionNotice).filter_by(invoice_id=completed.id):
            notice.completed_at = now - timedelta(hours=12)
        db.commit()

    def run(at):
        with database.SessionLocal() as db:
            count = run_notifications(db, now=at)
            db.commit()
            return count

    def messages(db, kind):
        return [mail for mail in db.query(MailOutbox) if kind in notification_kinds(mail)]

    with patch.object(settings, 'LOCAL_DEMO_MODE', True), patch.object(settings, 'MAIL_ENABLED', True), \
         patch('workflows.notification_dispatch.recipients', return_value=[
             Recipient(1, 'scheduler-test@example.org', {'treasurer'}, {1})]):
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run, [now] * 6))
        with database.SessionLocal() as db:
            assert len(messages(db, 'tasks')) == 1
            assert len(messages(db, 'completed')) == 1
            assert messages(db, 'tasks')[0].id == messages(db, 'completed')[0].id
            assert db.query(OutgoingCompletionNotice).filter_by(processed_at=None).count() == 0
            assert db.get(NotificationSchedule, 1).last_checked_at == now
            for mail in messages(db, 'tasks'):
                mail.state, mail.sent_at = 'sent', now + timedelta(hours=2)
            db.commit()
        run(now + timedelta(hours=23))
        with database.SessionLocal() as db:
            assert len(messages(db, 'tasks')) == 1
        run(now + timedelta(days=1))
        with database.SessionLocal() as db:
            assert len(messages(db, 'tasks')) == 2
    print('PASS: Sechs parallele Läufe bündeln Aufgaben und Abschlüsse je Empfänger. Die nächste Kassenübersicht folgt am Folgetag um 17 Uhr.')

    from core.browser_sessions import get_configuration
    from models.mailbox import InboxDocument, InboxMessage
    at = now + timedelta(days=1, minutes=2)
    document_id, message_id = str(uuid4()), str(uuid4())
    with database.SessionLocal() as db:
        config = get_configuration(db)
        config.organization = {**config.organization, 'notification_policies': {
            **config.organization.get('notification_policies', {}), 'inbox_reminder': {'interval': 'immediate'}}}
        db.add(InboxMessage(id=message_id, source_key='synthetic-reminder', remote_key=message_id,
                            remote_id=message_id, subject='Synthetic intake', status='review',
                            imported_at=at - timedelta(days=4)))
        db.flush()
        db.add(InboxDocument(id=document_id, message_id=message_id, filename='Synthetic.pdf',
            media_type='application/pdf', sha256='0' * 64, content=b'%PDF synthetic',
            created_at=at - timedelta(days=4), modified_at=at - timedelta(days=4)))
        db.commit()
    with patch.object(settings, 'LOCAL_DEMO_MODE', True), patch.object(settings, 'MAIL_ENABLED', True), \
         patch('workflows.notification_dispatch.recipients', return_value=[
             Recipient(1, 'secretariat-test@example.org', {'secretary'}, {1})]):
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run, [at] * 6))
        with database.SessionLocal() as db:
            assert len(messages(db, 'inbox_reminder')) == 1
            db.get(InboxDocument, document_id).status = 'converted'
            db.commit()
        run(at + timedelta(minutes=1))
        with database.SessionLocal() as db:
            assert messages(db, 'inbox_reminder')[0].state == 'cancelled'
    print('PASS: Sechs parallele Posteingangserinnerungen ergeben eine Sammelmail; abgeschlossene Eingänge stoppen den unversuchten Versand.')
