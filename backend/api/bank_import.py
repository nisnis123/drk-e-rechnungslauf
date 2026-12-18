"""Treasurer-only, stateless review and atomic booking of connected movements."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
import hashlib
import json
from typing import Annotated, Literal
from uuid import uuid4

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.budget_bookings import record_booking
from api.invoice_corrections import Settlement, apply_settlement
from api.invoices import validate_invoice_access
from api.workflows import apply_payment
from core import budget_monitoring, budget_year, secrets
from core.bank_match import PREVIEW_OPTIONS, details, duplicate, find_imports, is_donation, previous_payments, propose, same_direction
from core.bank_statement import MAX_BYTES, MAX_ROWS, Movement, digest, parse_statement
from core.financial_access import locked_financial_context
from core.invoice_balance import balance
from core.invoice_ids import InvoiceId
from core.invoice_integrity import check_revision
from core.invoice_overview import open_invoices
from core.payment_discount import payment_options
from core.payment_returns import ManualReturn, ReturnOrder, apply_return, payments
from core.security import require_role
from database import get_db
from models.audit import AuditEvent
from models.bank_import import ImportedMovement
from models.budget import Budget
from models.invoice import Invoice
from models.invoice_correction import InvoiceSettlement
from models.process import ProcessHead, ProcessVersion
from models.user import User
from processes.store import require_verified
from schema.budget_booking import BookingCreate
from schema.money import Money
from schema.workflows import PaymentRequest

router = APIRouter(prefix='/bank-import', tags=['Bankimport'])
treasury = require_role('treasurer')


@router.get('/examples')
def examples(claims=Depends(treasury), db: Session = Depends(get_db)):
    from core.config import settings
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        return None
    from app.bank_examples import sample_csv, sample_xml, review_csv
    from zoneinfo import ZoneInfo
    year = budget_year.today().year
    budget = db.query(Budget).filter_by(name=f'DEMO · Bankimport {year}').first()
    review = db.query(Budget).filter_by(name=f'DEMO · Bankprüfung {year}').first()

    def created(b):
        return b.created_at.replace(tzinfo=ZoneInfo('UTC')).astimezone(ZoneInfo('Europe/Berlin')).date()

    data = {}
    if budget:
        data.update(csv=sample_csv(created(budget)), xml=sample_xml(created(budget)))
    if review:
        data['review'] = review_csv(created(review))
    return data or None


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Profile(Input):
    columns: dict[str, int] | None = None
    account: str = Field('', max_length=50)
    eur: StrictBool = False
    booked: StrictBool = False


class Allocation(Input):
    id: InvoiceId
    version: int = Field(ge=1)
    amount: Money = Field(gt=0)
    mode: Literal['payment', 'partial', 'discount', 'overpayment'] = 'payment'
    discount_index: int | None = Field(None, ge=0, lt=400)
    reduction: StrictBool | None = None


class Manual(Input):
    budget_id: int = Field(gt=0)
    counterparty: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=3, max_length=2000)
    reference: str = Field(min_length=2, max_length=200)
    authorization_reference: str = Field('', max_length=1000)
    payment_method: Literal['transfer', 'direct_debit', 'other']


class Choice(Input):
    token: str = Field(max_length=64000)
    reviewed: StrictBool = False
    distinct: StrictBool = False
    parts: list[Allocation] = Field(default_factory=list, max_length=50)
    manual: Manual | None = None
    return_order: ReturnOrder | None = None

    @property
    def allocations(self):
        return self.return_order.parts if self.return_order else self.parts


class Confirmation(Input):
    confirmed: StrictBool
    rows: list[Choice] = Field(min_length=1, max_length=MAX_ROWS)
    duplicates: list[Annotated[str, Field(max_length=64000)]] = Field(default_factory=list, max_length=MAX_ROWS)


def allocation_required(db):
    head = db.get(ProcessHead, 1)
    if not head or not head.active_id:
        return False
    active = require_verified(db, db.get(ProcessVersion, head.active_id))
    return active.document.get('bank_require_allocation', False)


@router.get('/policy')
def policy(claims=Depends(treasury), db: Session = Depends(get_db)):
    return dict(require_allocation=allocation_required(db))


@router.post('/preview')
def preview(file: UploadFile = File(...), profile: str = Form('{}'), claims=Depends(treasury),
            db: Session = Depends(get_db)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    if not actor:
        raise HTTPException(403, 'Unbekannte Kasse.')
    data = file.file.read(MAX_BYTES + 1)
    try:
        config = Profile.model_validate_json(profile)
        movements, meta = parse_statement(data, config)
    except ValidationError:
        raise HTTPException(422, 'Bitte die CSV-Spalten prüfen.')
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not movements:
        return dict(**meta, rows=[])
    if budget_year.ensure_year(db):
        db.commit()
    file_key = hashlib.sha256(data).hexdigest()
    rows, catalog = propose(db, actor, claims, movements, file_key)
    donation_id = budget_year.year_policy(db).donation_budget_id
    budgets = db.query(Budget).filter(budget_year.available(),
        or_(Budget.plan_status == 'released', Budget.id == donation_id)).order_by(Budget.name).all()
    default = next((b for b in budgets if b.id == donation_id), None)
    # Bind every eligible row to this preview and its account's full row count.
    # No raw statement or pending import needs to be stored server-side.
    preview_id = uuid4().hex
    counts = Counter(m.account for m, row in zip(movements, rows) if not row['blocked'])
    for m, row in zip(movements, rows):
        source = row.pop('source')
        if not row['blocked']:
            if not m.returned and is_donation(m, row, default):
                row.update(donation_budget_id=default.id, reason='Spende im Verwendungszweck erkannt')
            payload = dict(source=source, actor=actor, position=row['position'], file_key=file_key,
                           preview_id=preview_id, account_count=counts[m.account],
                           movement={k: str(v) if isinstance(v, (date, Decimal)) else v
                           for k, v in vars(m).items()}, possible=row['possible'], exact=row['exact'],
                           auto=row.get('plan'), donation_budget_id=row.get('donation_budget_id'))
            token = secrets.encrypt({'bank_v1': payload})
            row['return_token' if m.returned else 'token'] = token
            if len(token) > 64000:
                raise HTTPException(422, 'Ein Umsatz enthält zu lange Textfelder.')
    states = budget_monitoring.statuses(db, budgets)
    return dict(**meta, rows=rows, require_allocation=allocation_required(db), invoices=catalog,
        budgets=[dict(id=b.id, name=b.name,
        start=b.start_date.date(), end=b.end_date.date(), remaining=str(b.remaining_amount),
        locked=states[b.id]['locked'], provisional=b.plan_status == 'provisional') for b in budgets])


@router.get('/search')
def search(q: str = Query(min_length=2, max_length=120), incoming: bool = True,
           claims=Depends(treasury), db: Session = Depends(get_db)):
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    columns = [Invoice.invoice_number, Invoice.supplier_name, Invoice.customer_name]
    filters = [c.icontains(q, autoescape=True) for c in columns]
    try:
        amount = Decimal(q.replace(',', '.'))
        if amount.is_finite() and 0 < amount < 10**12:
            filters.extend([Invoice.amount == amount, Invoice.payment_amount == amount])
    except ArithmeticError:
        pass
    flow = or_(Invoice.is_outgoing, Invoice.is_supplier_credit)
    query = db.query(Invoice).options(*PREVIEW_OPTIONS).filter(open_invoices(), flow if incoming else ~flow, or_(*filters))
    return [details(db, claims, actor, item) for item in query.order_by(Invoice.created_at.desc()).limit(15)]


@router.get('/return-payments')
def search_payments(q: str = Query(min_length=2, max_length=120), outgoing: bool = True,
                    claims=Depends(treasury), db: Session = Depends(get_db)):
    fields = [Invoice.invoice_number, Invoice.supplier_name, Invoice.customer_name]
    query = db.query(Invoice).options(*PREVIEW_OPTIONS).filter(
        Invoice.is_outgoing == outgoing, or_(Invoice.cash_paid_amount > 0, Invoice.payment_date.is_not(None)),
        or_(*(field.icontains(q, autoescape=True) for field in fields)))
    return [p for i in query.order_by(Invoice.created_at.desc()).limit(25) for p in payments(db, i)]


@router.get('/return-budgets')
def fee_budgets(claims=Depends(treasury), db: Session = Depends(get_db)):
    return [dict(id=b.id, name=b.name, start=b.start_date.date(), end=b.end_date.date())
            for b in db.query(Budget).filter(budget_year.available(), Budget.plan_status == 'released').order_by(Budget.name)]


@router.post('/return/{invoice_id}')
def manual_return(invoice_id: InvoiceId, command: ManualReturn, request: Request,
                  claims=Depends(treasury), db: Session = Depends(get_db)):
    _, current, actor = locked_financial_context(db, request, 'bank.import')
    invoice = validate_invoice_access(db, invoice_id, actor, True, for_update=True)
    for part in command.parts:
        if part.id != invoice_id:
            raise HTTPException(422, 'Bitte nur Zahlungen dieses Vorgangs auswählen.')
        check_revision(invoice, str(part.version))
    try:
        targets = apply_return(db, current, actor, {invoice_id: invoice}, command, command.day,
                               command.evidence, command.method)
        db.commit()
        return targets
    except ValidationError:
        raise HTTPException(422, 'Bitte die Angaben zur Bankgebühr und Buchungsgrundlage prüfen.')


def unpack(choice, actor):
    try:
        data = json.loads(secrets.cipher().decrypt(choice.token.encode(), ttl=7200))['bank_v1']
        if data['actor'] != actor:
            raise ValueError()
        m = data.pop('movement')
        m['amount'] = Decimal(m['amount'])
        for key in ('day', 'value_day'):
            if m[key]:
                m[key] = date.fromisoformat(m[key])
        return data, Movement(**m), choice
    except (InvalidToken, KeyError, TypeError, ValueError):
        raise HTTPException(409, 'Vorschau ungültig oder abgelaufen. Bitte die Datei erneut einlesen.')


def groups(records):
    """Transitive closure: a split and all further payments on its invoices commit together."""
    owners, grouped = {}, defaultdict(list)
    parent = list(range(len(records)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for n, (_, _, choice) in enumerate(records):
        for part in choice.allocations:
            parent[root(n)] = root(owners.setdefault(part.id, n))
    for n, row in enumerate(records):
        grouped[root(n)].append(row)
    return grouped.values()


def allocate(db, claims, invoice, part, m, evidence):
    if not same_direction(invoice, m) or (invoice.currency or 'EUR') != 'EUR':
        raise HTTPException(409, 'Zahlungsrichtung oder Währung passt nicht zum Beleg.')
    from core.bank_review import applicable, post
    if applicable(db, invoice):
        return post(db, claims, invoice, part, m, evidence)
    value = balance(db, invoice)
    difference = part.amount - value.outstanding
    mode = part.mode
    if mode == 'discount' and not invoice.is_outgoing:
        option = next((o for o in payment_options(invoice, value) if o['index'] == part.discount_index), None)
        if not option or Decimal(option['amount']) != part.amount:
            raise HTTPException(409, 'Skontobetrag stimmt nicht mehr.')
        apply_payment(db, invoice, claims, True, PaymentRequest(payment_date=m.day,
                      discount_index=part.discount_index, comment=evidence))
    else:
        expected = 'overpayment' if difference > 0 else 'payment' if not difference else 'partial'
        if mode != expected and not (mode == 'discount' and invoice.is_outgoing and difference < 0):
            raise HTTPException(409, 'Restbetrag geändert. Teilzahlung oder Überzahlung ausdrücklich prüfen.')
        apply_settlement(db, claims, invoice, Settlement(expected_invoice_version=invoice.version,
            amount=part.amount, booking_date=m.day, evidence=evidence, kind='payment',
            confirm_overpayment=mode == 'overpayment', expense_reduction=part.reduction,
            close_with='discount' if mode == 'discount' else None))


def book_group(db, actor, claims, group):
    imports = find_imports(db, [m for _, m, _ in group], [p['source'] for p, _, _ in group])
    previous = previous_payments(db, {m.day for _, m, _ in group})
    decisions = {p['source']: digest(actor, c.model_dump(exclude={'token'} if c.return_order else {'token','return_order'}),
                                    m.signature) for p, m, c in group}
    done = {}
    for p, m, c in group:
        old = duplicate(m, p['source'], imports)
        if old:
            if old.source != p['source'] or old.decision != decisions[p['source']]:
                raise HTTPException(409, 'Dieser Umsatz ist bereits verbucht. Bitte die Vorschau aktualisieren.')
            done[p['source']] = old.targets
    if done:
        if len(done) != len(group):
            raise HTTPException(409, 'Ein Teil dieser Gruppe wurde bereits verbucht. Bitte neu einlesen.')
        return done
    invoices = {key: validate_invoice_access(db, key, actor, True, for_update=True)
                for key in sorted({part.id for _, _, c in group for part in c.allocations})}
    for _, _, c in group:
        for part in c.allocations:
            check_revision(invoices[part.id], str(part.version))
    linked = {}
    has_returns = any(c.return_order for _, _, c in group)
    for p, m, c in sorted(group, key=lambda x: (x[1].day, x[1].returned, x[0].get('position', 0))):
        if m.blocked(budget_year.today(), allow_return=True) or bool(c.return_order) != m.returned:
            raise HTTPException(409, 'Dieser Umsatz kann nicht gebucht werden.')
        if (p['possible'] or any(old.scope == m.scope for old in imports)
                or (m.day, m.amount) in previous) and not c.distinct:
            raise HTTPException(409, 'Mögliche Doppelbuchung. Bitte die Zahlung einzeln prüfen.')
        if c.return_order:
            if not c.reviewed or c.parts or c.manual:
                raise HTTPException(422, 'Die Rückgabe muss einzeln im Direktvergleich bestätigt werden.')
            targets = apply_return(db, claims, actor, invoices, c.return_order, m.day,
                'Kontoauszug · ' + p['source'][:16], m.method, movement=m, linked=linked.get(p['file_key']))
        elif c.manual:
            if c.parts or p['exact']:
                raise HTTPException(409, 'Ein bestehender Beleg darf nicht zusätzlich im Budget gebucht werden.')
            values = c.manual.model_dump(exclude={'budget_id'})
            booking = BookingCreate(**values, kind='income' if m.amount > 0 else 'expense', amount=abs(m.amount),
                booking_date=m.day, confirmed=True, request_id=uuid4())
            donation = c.manual.budget_id == p.get('donation_budget_id')
            if donation and budget_year.year_policy(db, lock=True).donation_budget_id != c.manual.budget_id:
                raise HTTPException(409, 'Das Standardbudget für Spenden hat sich geändert. Bitte neu einlesen.')
            result = record_booking(db, claims, actor, c.manual.budget_id, booking, statement_donation=donation)
            targets = dict(budget_id=result.budget_id, booking_id=result.id)
        else:
            if not c.parts or len({a.id for a in c.parts}) != len(c.parts) or sum(a.amount for a in c.parts) != abs(m.amount):
                raise HTTPException(422, 'Betrag vollständig und je Rechnung nur einmal verteilen.')
            if not c.reviewed:
                plan = [Allocation.model_validate(a) for a in p['auto'] or []]
                if plan != c.parts:
                    raise HTTPException(422, 'Die automatische Zuordnung wurde geändert. Bitte nochmals prüfen.')
            for part in c.parts:
                if has_returns:
                    entries = db.query(InvoiceSettlement.id).filter_by(invoice_id=part.id, kind='payment')
                    before = set(db.scalars(entries.statement))
                allocate(db, claims, invoices[part.id], part, m, 'Kontoauszug · ' + p['source'][:16])
                if has_returns and 'file_key' in p:
                    db.flush()
                    added = set(db.scalars(entries.statement)) - before
                    if len(added) == 1:
                        linked.setdefault(p['file_key'], {})[('row:' + str(p['position']), part.id)] = added.pop()
            targets = dict(invoices=[dict(id=a.id, outgoing=invoices[a.id].is_outgoing,
                                          amount=str(a.amount), mode=a.mode) for a in c.parts])
        if m.parent_key:
            targets['parent_key'] = m.parent_key
        db.add(ImportedMovement(source=p['source'], bank_key=m.stable, signature=m.signature,
            scope=m.scope, decision=decisions[p['source']], actor_id=actor, targets=targets))
        db.add(AuditEvent(actor_id=actor, entity_type='bank_import', entity_id=p['source'],
            action='bank_import.booked', data=dict(targets=targets, day=m.day.isoformat(),
                                                  amount=str(m.amount), distinct=c.distinct)))
        done[p['source']] = targets
        db.flush()
    return done


def check_completeness(records, duplicates):
    # Source uniqueness and account equality are checked across both sets first.
    preview = records[0][0].get('preview_id')
    if not preview or any(p.get('preview_id') != preview or p.get('account_count') != len(records) + len(duplicates)
                          for p, _, _ in records + duplicates):
        raise HTTPException(409, 'Bitte alle buchbaren Umsätze des Kontos zuordnen oder Dopplungen bestätigen. '
                                 'Bei einer älteren Vorschau bitte die Datei neu einlesen.')
    for p, m, choice in records:
        if (sum(bool(kind) for kind in (choice.parts, choice.manual, choice.return_order)) != 1
                or (p['possible'] and not choice.distinct)
                or bool(choice.return_order) != m.returned
                or (choice.return_order and not choice.reviewed)
                or (choice.manual and (p['exact'] or (m.amount < 0 and len(choice.manual.authorization_reference) < 5)))
                or (choice.parts and sum(a.amount for a in choice.parts) != abs(m.amount))):
            raise HTTPException(422, 'Bitte alle Umsätze vollständig zuordnen.')


@router.post('/confirm')
def confirm(request: Request, data: Confirmation, claims=Depends(treasury), db: Session = Depends(get_db)):
    if not data.confirmed:
        raise HTTPException(422, 'Bitte die Auswahl verbindlich bestätigen.')
    actor = User.get_internal_id_by_keycloak_id(db, claims['sub'])
    records = [unpack(c, actor) for c in data.rows]
    duplicates = [unpack(Choice(token=token), actor) for token in data.duplicates]
    if any(not p['possible'] for p, _, _ in duplicates):
        raise HTTPException(422, 'Nur erkannte mögliche Dopplungen können bestätigt werden.')
    if len({m.account for _, m, _ in records + duplicates}) != 1:
        raise HTTPException(422, 'Bitte jedes Konto einzeln bestätigen.')
    keys = [m.stable for _, m, _ in records if m.stable]
    if len(set(keys)) != len(keys) or set(keys).intersection(m.parent_key for _, m, _ in records):
        raise HTTPException(422, 'Eine Bankreferenz wurde mehrfach ausgewählt.')
    if len({p['source'] for p, _, _ in records + duplicates}) != len(records) + len(duplicates):
        raise HTTPException(422, 'Eine Zeile wurde mehrfach ausgewählt.')
    results = {}
    for index, group in enumerate(groups(records)):
        _, current, user_id = locked_financial_context(db, request, 'bank.import')
        if actor != user_id:
            raise HTTPException(403, 'Anmeldung geändert.')
        # Check the active signed rule once, under the configuration lock and before any group commits.
        if index == 0 and allocation_required(db):
            check_completeness(records, duplicates)
        try:
            done = book_group(db, actor, current, group)
            db.commit()
            results.update({key: dict(targets=value) for key, value in done.items()})
        except (HTTPException, ValidationError, IntegrityError) as exc:
            db.rollback()
            message = (str(exc.detail) if isinstance(exc, HTTPException) else
                       'Bitte Buchungsgrundlage und Angaben prüfen.' if isinstance(exc, ValidationError)
                       else 'Buchungskonflikt. Bitte die Datei erneut prüfen.')
            results.update({p['source']: dict(error=message) for p, _, _ in group})
    return [results[p['source']] for p, _, _ in records]
