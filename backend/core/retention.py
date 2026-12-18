"""Conservative, dependency-aware retention, shared by preview and execution.

All destructive work takes the configuration locks first. Holds and policy edits
use the same lock; a committed hold cannot race a later deletion. Original files
live in the database, so deleting content and its receipt is one transaction.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, or_, text
from sqlalchemy.orm import defer, load_only

from core.browser_sessions import utcnow
from models.audit import AuditEvent, BudgetEntry
from models.budget import Budget
from models.budget_booking import BudgetBooking
from models.identity import AppConfiguration
from models.invoice import Invoice, InvoiceItem, InvoiceStatus
from models.mailbox import InboxMessage, InboxDocument, InboxMailboxAction, MailboxConfiguration
from models.mail_outbox import MailOutbox
from models.outgoing import OutgoingNumber
from models.provisioning import SecurityEvent
from models.retention import RetentionConfiguration, RetentionHold, RetentionRun, DeletedMailboxMessage
from models.workflows import Workflows

DEFAULT_YEARS = {"invoices": 8, "ledger": 10, "correspondence": 6}
KINDS = ("ledger", "inbox", "outbox", "invoices")
MODELS = {"ledger": Budget, "inbox": InboxMessage, "outbox": MailOutbox, "invoices": Invoice}
SCOPES = {"ledger": "budget", "inbox": "inbox", "outbox": "outbox", "invoices": "invoice"}
BERLIN = ZoneInfo("Europe/Berlin")
CLOSED = {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED, InvoiceStatus.OUT_PROCESS_CLOSED}


def validate_policy(policy):
    """Fail closed even for manual SQL edits, old clients or corrupt JSON."""
    years = policy.years
    if (not isinstance(years, dict) or set(years) != set(DEFAULT_YEARS)
            or any(type(years[key]) is not int or not minimum <= years[key] <= 100
                   for key, minimum in DEFAULT_YEARS.items())):
        raise HTTPException(503, "Ungültige Aufbewahrungsfristen: Löschung gesperrt. Gesetzliche Mindestfristen prüfen.")


def calendar_year(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or timezone.utc).astimezone(BERLIN).year
    return value.year


def expiry(values, years):
    """First deletable instant: January 1 after N complete calendar years."""
    values = [value for value in values if value is not None]
    if not values:
        return None  # Never infer an old date for incomplete legacy data.
    year = max(calendar_year(value) for value in values) + years + 1
    if year > 9999:
        return None
    return datetime(year, 1, 1, tzinfo=BERLIN).astimezone(timezone.utc).replace(tzinfo=None)


def configuration(db, *, locked=False):
    query = db.query(RetentionConfiguration).filter_by(id=1).populate_existing()
    row = (query.with_for_update() if locked else query).first()
    if row is None:
        raise HTTPException(503, "Die Löschverwaltung ist noch nicht eingerichtet. Datenbankmigration ausführen.")
    return row


def lock_context(db):
    # Same order as financial API mutations, followed by the mailbox workers'
    # serialization lock. Never disable constraints or triggers globally.
    db.query(AppConfiguration).filter_by(id=1).with_for_update().first()
    db.query(MailboxConfiguration).filter_by(id=1).with_for_update().first()
    return configuration(db, locked=True)


def query_for(db, kind):
    model = MODELS[kind]
    query = db.query(model)
    if kind == "invoices":
        query = query.options(defer(Invoice.file_blob), defer(Invoice.xml_blob), defer(Invoice.document_data), defer(Invoice.validation_report))
    elif kind == "inbox":
        query = query.options(defer(InboxMessage.raw_message))
    elif kind == "outbox":
        query = query.options(defer(MailOutbox.message))
    elif kind == "ledger":
        query = query.filter(Budget.retention_purged_at.is_(None))
    return query


def rows(db, kind, after=None, limit=25, target=None):
    model = MODELS[kind]
    query = query_for(db, kind)
    if after:
        query = query.filter(model.id > (int(after) if kind == "ledger" else after))
    if target:
        query = query.filter(model.id == (int(target) if kind == "ledger" else target))
    return query.order_by(model.id).limit(limit).all()


def event_dates(db, entity_type, ids):
    return list(db.query(func.min(AuditEvent.created_at), func.max(AuditEvent.created_at)).filter(
        AuditEvent.entity_type == entity_type, AuditEvent.entity_id.in_([str(i) for i in ids])).one()) if ids else []


def mail_events(db, prefix, ids):
    return db.query(SecurityEvent).filter(SecurityEvent.action.startswith(prefix), SecurityEvent.target_id.in_(ids))


def invoice_base(db, invoice):
    dates = [invoice.invoice_date, invoice.created_at, invoice.updated_at]
    dates += list(db.query(func.min(Workflows.completed_at), func.max(Workflows.completed_at)).filter_by(invoice_id=invoice.id).one())
    dates += event_dates(db, "invoice", [invoice.id])
    targets = {("invoice", str(invoice.id))}
    budget_ids = {value for value, in db.query(BudgetEntry.budget_id).filter_by(invoice_id=invoice.id)}
    if invoice.budget_id:
        budget_ids.add(invoice.budget_id)
    targets |= {("budget", str(value)) for value in budget_ids}
    # A hold on an original message also protects the invoice created from it.
    for message_id, in db.query(InboxDocument.message_id).filter_by(invoice_id=invoice.id).distinct():
        targets.add(("inbox", message_id))
        message = db.query(InboxMessage.received_at, InboxMessage.imported_at).filter_by(id=message_id).one()
        dates += list(message)
        docs = db.query(InboxDocument.id, InboxDocument.created_at, InboxDocument.modified_at).filter_by(message_id=message_id).all()
        dates += [value for doc in docs for value in (doc.created_at, doc.modified_at)]
        dates += list(mail_events(db, "inbox.", [message_id] + [doc.id for doc in docs]).with_entities(
            func.min(SecurityEvent.occurred_at), func.max(SecurityEvent.occurred_at)).one())
    for mail in db.query(MailOutbox.id, MailOutbox.created_at, MailOutbox.sent_at, MailOutbox.attempted_at).filter_by(invoice_id=invoice.id):
        targets.add(("outbox", mail.id))
        dates += [mail.created_at, mail.sent_at, mail.attempted_at]
        dates += list(mail_events(db, "mail.", [mail.id]).with_entities(
            func.min(SecurityEvent.occurred_at), func.max(SecurityEvent.occurred_at)).one())
    from models.outgoing_cancellation import OutgoingCancellation
    from models.invoice_correction import InvoiceSettlement, OutgoingCredit
    cancellation = db.get(OutgoingCancellation, invoice.id)
    if cancellation:
        dates += [cancellation.created_at, cancellation.completed_at, cancellation.delivered_at]
    credits = db.query(OutgoingCredit.created_at, OutgoingCredit.issued_at, OutgoingCredit.state).filter_by(invoice_id=invoice.id).all()
    dates += [value for created, issued, state in credits if state != 'draft' for value in (created, issued)]
    related_events = db.query(InvoiceSettlement.created_at, InvoiceSettlement.booking_date,
        InvoiceSettlement.invoice_id, InvoiceSettlement.offset_invoice_id).filter(
            or_(InvoiceSettlement.invoice_id == invoice.id, InvoiceSettlement.offset_invoice_id == invoice.id)).all()
    for created, booking, source, target in related_events:
        dates += [created, booking]
        targets.update(('invoice', str(other)) for other in (source, target) if other and other != invoice.id)
    reasons = [] if invoice.status in CLOSED else ["Rechnungsprozess noch offen"]
    if (invoice.return_review or {}).get('pending'):
        reasons.append('Prüfung einer Zahlungsrückgabe noch offen')
    from models.incoming_cancellation import IncomingCancellation
    cancellation_query = db.query(IncomingCancellation).options(load_only(
        IncomingCancellation.id,IncomingCancellation.created_at,IncomingCancellation.applied_at,
        IncomingCancellation.confirmed_at,IncomingCancellation.state))
    related = cancellation_query.filter_by(original_invoice_id=invoice.id).all()
    canonical_ids = [c.id for c in related]
    related += cancellation_query.filter(IncomingCancellation.duplicate_of_id.in_(canonical_ids)).all() if canonical_ids else []
    for case in related:
        dates += [case.created_at,case.applied_at,case.confirmed_at]
        if case.state == 'refund_pending':
            reasons.append('Rückzahlungsprüfung zu einem Lieferantenstorno noch offen')
    if db.query(MailOutbox.id).filter(MailOutbox.invoice_id == invoice.id, MailOutbox.state.notin_(["sent", "cancelled"])).first():
        reasons.append("Versand noch offen oder ungeklärt")
    if cancellation or related or credits:
        from core.invoice_balance import balance
        value = balance(db, invoice)
        if value.refundable or value.correction_pending:
            reasons.append("Ausgleich zur Rechnung noch offen")
    return dates, targets, reasons


def journal_dates(db, budget):
    dates = [budget.created_at, budget.updated_at, budget.end_date]
    dates += list(db.query(func.min(BudgetEntry.created_at), func.max(BudgetEntry.created_at)).filter_by(budget_id=budget.id).one())
    dates += list(db.query(func.min(BudgetBooking.created_at), func.max(BudgetBooking.created_at),
                          func.min(BudgetBooking.booking_date), func.max(BudgetBooking.booking_date)).filter_by(budget_id=budget.id).one())
    dates += event_dates(db, "budget_booking", [i for i, in db.query(BudgetBooking.id).filter_by(budget_id=budget.id)])
    return dates


def assess(db, kind, row, policy, now=None):
    validate_policy(policy)
    now = now or utcnow()
    dates, reasons, deadlines = [], [], []
    targets = {(SCOPES[kind], str(row.id))}
    if kind == "invoices":
        dates, related, reasons = invoice_base(db, row)
        targets |= related
        deadlines.append(expiry(dates, policy.years["invoices"]))
        journal_ids = [i for i, in db.query(BudgetEntry.budget_id).filter_by(invoice_id=row.id).distinct()]
        if journal_ids:
            reasons.append("Verknüpftes Buchungsjournal noch vorhanden")
        for budget_id in journal_ids:
            ledger_dates = journal_dates(db, db.get(Budget, budget_id))
            dates += ledger_dates
            deadlines.append(expiry(ledger_dates, policy.years["ledger"]))
        if db.query(InboxDocument.id).filter_by(invoice_id=row.id).first():
            reasons.append("Zugehörige Eingangsnachricht noch aufbewahrungspflichtig oder gesperrt")
        if db.query(MailOutbox.id).filter_by(invoice_id=row.id).first():
            reasons.append("Zugehörige Ausgangsnachricht noch aufbewahrungspflichtig oder gesperrt")
        label = row.invoice_number or f"Rechnung {row.id}"
    elif kind == "ledger":
        dates = journal_dates(db, row)
        if not row.is_archived:
            reasons.append("Budget noch aktiv")
        if not row.end_date:
            reasons.append("Budgetabschlussdatum fehlt")
        deadlines.append(expiry(dates, policy.years["ledger"]))
        invoice_ids = db.query(BudgetEntry.invoice_id).filter(BudgetEntry.budget_id == row.id, BudgetEntry.invoice_id.is_not(None))
        for invoice in query_for(db, "invoices").filter(
                or_(Invoice.id.in_(invoice_ids), Invoice.budget_id == row.id)):
            child_dates, related, child_reasons = invoice_base(db, invoice)
            dates += child_dates
            targets |= related
            reasons += child_reasons
            deadlines.append(expiry(child_dates, policy.years["invoices"]))
        label = row.name or f"Budget {row.id}"
    else:
        if kind == "inbox":
            dates = [row.received_at, row.imported_at]
            documents = db.query(InboxDocument).options(defer(InboxDocument.content), defer(InboxDocument.extracted)).filter_by(message_id=row.id).all()
            dates += [d.modified_at for d in documents] + [d.created_at for d in documents]
            events = mail_events(db, "inbox.", [row.id] + [d.id for d in documents])
            dates += list(events.with_entities(func.min(SecurityEvent.occurred_at), func.max(SecurityEvent.occurred_at)).one())
            invoice_ids = {d.invoice_id for d in documents if d.invoice_id}
            targets |= {("budget", str(d.budget_id)) for d in documents if d.budget_id}
            if row.status not in {"processed", "irrelevant", "spam", "fraud"} or any(d.status not in {"converted", "ignored"} for d in documents):
                reasons.append("Nachricht oder Anhänge noch nicht abgeschlossen")
            action = db.get(InboxMailboxAction, row.id)
            if action and action.state != "done":
                reasons.append("Postfachaktion noch offen oder ungeklärt")
            label = row.subject or "Eingangsnachricht"
        else:
            dates = [row.created_at, row.sent_at, row.attempted_at]
            dates += list(mail_events(db, "mail.", [row.id]).with_entities(
                func.min(SecurityEvent.occurred_at), func.max(SecurityEvent.occurred_at)).one())
            invoice_ids = {row.invoice_id} if row.invoice_id else set()
            if row.state not in {"sent", "cancelled"}:
                reasons.append("Versand noch offen oder ungeklärt")
            label = "Ausgangsnachricht " + row.id
        deadlines.append(expiry(dates, policy.years["correspondence"]))
        for invoice_id in invoice_ids:
            invoice = query_for(db, "invoices").filter_by(id=invoice_id).first()
            if invoice is None:
                reasons.append("Belegverknüpfung unvollständig")
                continue
            child_dates, related, child_reasons = invoice_base(db, invoice)
            dates += child_dates
            targets |= related
            reasons += child_reasons
            # Mail containing a voucher follows at least the voucher's period.
            deadlines.append(expiry(child_dates, policy.years["invoices"]))
            for budget_id, in db.query(BudgetEntry.budget_id).filter_by(invoice_id=invoice.id).distinct():
                budget = db.get(Budget, budget_id)
                ledger_dates = journal_dates(db, budget)
                dates += ledger_dates
                deadlines.append(expiry(ledger_dates, policy.years["ledger"]))
                if not budget.is_archived:
                    reasons.append("Verknüpftes Budget noch aktiv")
    known_years = [calendar_year(value) for value in dates if value is not None]
    for hold in db.query(RetentionHold).filter(RetentionHold.released_at.is_(None)).all():
        if hold.scope == "all" or (hold.scope, hold.target_id) in targets or (
                hold.scope == "year" and known_years and min(known_years) <= int(hold.target_id) <= max(known_years)):
            reasons.append("Löschsperre: " + hold.reason)
    due = max((value for value in deadlines if value is not None), default=None)
    if None in deadlines or due is None:
        reasons.append("Fristbeginn nicht sicher bestimmbar")
    if due and due > now:
        reasons.append("Aufbewahrungsfrist noch nicht abgelaufen")
    return {"kind": kind, "id": str(row.id), "scope": SCOPES[kind], "label": label,
            "eligible": not reasons, "delete_from": due.replace(tzinfo=timezone.utc).astimezone(BERLIN).date().isoformat() if due else None,
            "reasons": list(dict.fromkeys(reasons))}


def purge(db, kind, row, now):
    """Only called after assess(), under all locks, in the receipt transaction."""
    if kind == "ledger":
        booking_ids = [str(i) for i, in db.query(BudgetBooking.id).filter_by(budget_id=row.id)]
        row.retention_purged_at = now
        db.flush()
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('app.retention_budget', :budget, true)"), {"budget": str(row.id)})
        # Reversals reference original rows; remove those first.
        for reversal in (True, False):
            query = db.query(BudgetBooking).filter_by(budget_id=row.id)
            query = query.filter(BudgetBooking.reversal_of_id.is_not(None) if reversal else BudgetBooking.reversal_of_id.is_(None))
            query.delete(synchronize_session=False)
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('app.retention_budget', '', true)"))
        db.query(AuditEvent).filter(AuditEvent.entity_type == "budget_booking", AuditEvent.entity_id.in_(booking_ids)).delete(synchronize_session=False)
        db.query(BudgetEntry).filter_by(budget_id=row.id).delete(synchronize_session=False)
    elif kind == "inbox":
        db.add(DeletedMailboxMessage(source_key=row.source_key, remote_key=row.remote_key, deleted_at=now))
        document_ids = [i for i, in db.query(InboxDocument.id).filter_by(message_id=row.id)]
        mail_events(db, "inbox.", [row.id] + document_ids).delete(synchronize_session=False)
        db.query(InboxMailboxAction).filter_by(message_id=row.id).delete(synchronize_session=False)
        db.query(InboxDocument).filter_by(message_id=row.id).delete(synchronize_session=False)
        db.query(InboxMessage).filter_by(id=row.id).delete(synchronize_session=False)
    elif kind == "outbox":
        mail_events(db, "mail.", [row.id]).delete(synchronize_session=False)
        db.query(MailOutbox).filter_by(id=row.id).delete(synchronize_session=False)
    else:
        from models.incoming_cancellation import IncomingCancellation
        case_ids = [i for i, in db.query(IncomingCancellation.id).filter_by(original_invoice_id=row.id)]
        if case_ids:
            db.query(IncomingCancellation).filter(IncomingCancellation.duplicate_of_id.in_(case_ids)).delete(synchronize_session=False)
            db.query(IncomingCancellation).filter(IncomingCancellation.id.in_(case_ids)).delete(synchronize_session=False)
        from models.outgoing_cancellation import OutgoingCancellation
        from models.invoice_correction import InvoiceSettlement, OutgoingCredit
        cancellation = db.get(OutgoingCancellation, row.id)
        number_key = cancellation.number_key if cancellation else None
        db.query(OutgoingCancellation).filter_by(invoice_id=row.id).delete(synchronize_session=False)
        if number_key:
            db.query(OutgoingNumber).filter_by(key=number_key).delete(synchronize_session=False)
        credit_keys = [key for key, in db.query(OutgoingCredit.number_key).filter_by(invoice_id=row.id)]
        if credit_keys:
            db.query(OutgoingCredit).filter_by(invoice_id=row.id).delete(synchronize_session=False)
            db.query(OutgoingNumber).filter(OutgoingNumber.key.in_(credit_keys)).delete(synchronize_session=False)
        db.query(InvoiceSettlement).filter(or_(
            (InvoiceSettlement.invoice_id == row.id) & InvoiceSettlement.offset_invoice_id.is_(None),
            (InvoiceSettlement.offset_invoice_id == row.id) & InvoiceSettlement.invoice_id.is_(None)
        )).delete(synchronize_session=False)
        db.query(AuditEvent).filter_by(entity_type="invoice", entity_id=str(row.id)).delete(synchronize_session=False)
        db.query(Workflows).filter_by(invoice_id=row.id).delete(synchronize_session=False)
        db.query(InvoiceItem).filter_by(invoice_id=row.id).delete(synchronize_session=False)
        db.query(OutgoingNumber).filter_by(invoice_id=row.id).delete(synchronize_session=False)
        db.query(Invoice).filter_by(id=row.id).delete(synchronize_session=False)


def run_batch(db, *, now=None, force=False, limit=25):
    now = now or utcnow()
    policy = lock_context(db)
    validate_policy(policy)  # Recheck persisted values before EVERY batch.
    if not policy.enabled or (not force and policy.next_run_at and policy.next_run_at > now):
        db.commit()
        return {"state": "paused" if not policy.enabled else "waiting"}
    kind = KINDS[policy.scan_kind]
    candidates = rows(db, kind, policy.scan_after, limit + 1)
    deleted, blocked = [], 0
    for candidate in candidates[:limit]:
        # Parent locks also serialize the budget APIs which do not take the
        # global financial lock. Refresh after waiting for a concurrent edit.
        candidate = query_for(db, kind).filter_by(id=candidate.id).populate_existing().with_for_update().one()
        decision = assess(db, kind, candidate, policy, now)
        if decision["eligible"]:
            purge(db, kind, candidate, now)
            deleted.append(decision["id"])
        else:
            blocked += 1
    examined = min(len(candidates), limit)
    if len(candidates) > limit:
        policy.scan_after = str(candidates[limit - 1].id)
    else:
        policy.scan_after = None
        policy.scan_kind = (policy.scan_kind + 1) % len(KINDS)
    complete = policy.scan_kind == 0 and policy.scan_after is None
    policy.next_run_at = now + timedelta(days=1) if complete else None
    policy.last_run_at, policy.last_error = now, None
    db.add(RetentionRun(id=str(uuid4()), created_at=now, policy_revision=policy.revision,
        kind=kind, examined=examined, deleted=len(deleted), blocked=blocked, objects=deleted))
    db.commit()
    return {"state": "complete" if complete else "continuing", "kind": kind,
            "examined": examined, "deleted": len(deleted), "blocked": blocked}
