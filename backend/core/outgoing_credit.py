"""Credit selected positions with their original tax and budget assignments."""
from collections import defaultdict
from decimal import Decimal

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import load_only

from core.audit import record_invoice_change
from core.budget_distribution import document_lines
from core.payment_discount import reduced_income_shares
from core.correspondence import formal_letter
from core.generated_invoices import require_validated_outgoing
from core.invoice_balance import PAID, ZERO, adjust_budget, balance, outgoing_credits, proportional
from core.invoice_document import InvoiceDocument, rounded
from core.outgoing_cancellation import confirmed_original, may_cancel
from models.invoice import InvoiceStatus
from models.invoice_correction import OutgoingCredit
from models.outgoing_cancellation import OutgoingCancellation


def available(db, invoice, actor, *, treasurer=False):
    eligible = treasurer if invoice.is_outgoing and invoice.status in PAID else may_cancel(db, invoice, actor)
    if not eligible or not confirmed_original(db, invoice):
        return False
    try:
        require_validated_outgoing(invoice)
        original_document(invoice)
    except ValueError:
        return False
    cancellation = db.get(OutgoingCancellation, invoice.id)
    return bool(invoice.amount and invoice.budget_id and not (cancellation and cancellation.completed_at))


def issued_rows(db, invoice):
    return outgoing_credits(db, invoice).options(load_only(OutgoingCredit.inputs, OutgoingCredit.amount)).filter(
        OutgoingCredit.state.in_(['queued', 'issued'])).all()


def original_document(invoice):
    return InvoiceDocument.model_validate({key: value for key, value in invoice.document_data.items() if not key.startswith('_')})


def credited_positions(credit):
    # Older issued credits stored one position directly in the snapshot.
    return credit.inputs['positions'] if 'positions' in credit.inputs else [credit.inputs]


def available_position(line, history):
    credited = [item for credit in history for item in credited_positions(credit) if item['position'] == line.positionsnummer]
    return (line.menge - sum((Decimal(row['quantity']) for row in credited if row['method'] == 'quantity'), ZERO),
            line.net - sum((Decimal(row['net']) for row in credited), ZERO))


def reduce_position(source, history, inputs):
    quantity_left, net_left = available_position(source, history)
    quantity = inputs.quantity
    if quantity > quantity_left:
        raise HTTPException(422, 'Die Menge überschreitet die noch verfügbare Menge der Originalposition.')
    net = rounded(inputs.unit_discount * quantity if inputs.unit_discount is not None else source.net * quantity / source.menge)
    if inputs.unit_discount is None and quantity == quantity_left:
        # A previous partial return may have rounded by one cent or included a price reduction.
        net = min(net, net_left)
    if not ZERO < net <= net_left or (inputs.unit_discount is not None and inputs.unit_discount * source.menge > source.net):
        raise HTTPException(422, 'Der Minderungsbetrag überschreitet den noch verfügbaren Nettobetrag der Position.')
    price = (net / quantity).quantize(Decimal('.000001'))
    if rounded(price * quantity) != net:
        raise HTTPException(422, 'Dieser Betrag lässt sich für die gewählte Menge nicht genau darstellen. Bitte die Menge oder den Nachlass anpassen.')
    line = source.model_copy(update=dict(menge=quantity, einzelpreis_netto=price, rabatt_betrag=ZERO, rabatt_prozent=ZERO,
                                         positions_gesamtpreis_netto=None, umsatzsteuerbetrag_position=None))
    evidence = dict(position=source.positionsnummer, quantity=str(quantity), net=str(net),
                    method='price' if inputs.unit_discount is not None else 'quantity')
    return line, evidence


def default_intro(original):
    return formal_letter(
        f'mit diesem Beleg erteilen wir Ihnen eine Teilgutschrift zu unserer Rechnung {original.rechnungsnummer}. '
        'Die Gutschrift bezieht sich auf die nachstehend aufgeführten Positionen.', sender=original.lieferant_name)


def default_credit_mail(doc):
    _, amount = doc.credit_account_result
    formatted = f'{amount:.2f}'.replace('.', ',')
    note = f'Der offene Betrag zum Belegdatum beträgt {formatted} {doc.waehrung}.'
    if doc.credit_balance < ZERO:
        refund = f'{-doc.credit_balance:.2f}'.replace('.', ',')
        note += f' Ihr verbleibendes Guthaben beträgt {refund} {doc.waehrung}.'
    return {'subject': f'Teilgutschrift zur Rechnung {doc.bezugsrechnung}'[:200], 'body': formal_letter(
        f'im Anhang übersenden wir Ihnen die Teilgutschrift {doc.rechnungsnummer} zur Rechnung {doc.bezugsrechnung}.',
        note, sender=doc.lieferant_name)}


def build_credit(db, invoice, number, issued, inputs):
    from api.invoices import lock_budgets
    original = original_document(invoice)
    history = issued_rows(db, invoice)
    selections = {item.position: item for item in inputs.selections()}
    sources = [line for line in original.posten if line.positionsnummer in selections and line.net > 0]
    if len(sources) != len(selections):
        raise HTTPException(422, 'Bitte gutschreibbare Positionen der Originalrechnung wählen.')
    items = [reduce_position(source, history, selections[source.positionsnummer]) for source in sources]
    current = balance(db, invoice)
    data = original.model_dump(mode='json')
    data.update(rechnungsnummer=number, rechnungsdatum=issued, dokumenttyp='381', korrekturart='teilgutschrift',
                bezugsrechnung=original.rechnungsnummer, bezugsrechnungsdatum=original.rechnungsdatum,
                faelligkeitsdatum=None, skonto_prozent='0', skonto_tage=None, vorausgezahlt='0', rundungsbetrag='0',
                betreff=None, einleitung=inputs.intro or default_intro(original),
                korrekturabrechnung=dict(original=current.original, previous_credits=current.credit, reduction=current.reduction,
                                         payments=current.paid, offsets=current.offset_in, settlements=current.settled),
                zahlungsbedingung_text='Dieser Beleg mindert die Originalrechnung. Ein etwaiges Guthaben wird separat ausgeglichen.')
    for key in ('gesamtbetrag_netto', 'gesamtbetrag_brutto', 'gesamt_umsatzsteuerbetrag', 'zahlbetrag'):
        data[key] = None
    data['posten'] = [line for line, _ in items]
    try:
        document = InvoiceDocument.model_validate(data)
    except ValidationError as exc:
        message = exc.errors(include_input=False, include_context=False)[0]['msg']
        raise HTTPException(422, message.removeprefix('Value error, ')) from None
    credit_total = sum((row.amount for row in history), ZERO)
    if document.gross >= original.gross or credit_total + document.gross > original.gross:
        raise HTTPException(422, 'Der Betrag überschreitet den verfügbaren Rechnungsbetrag. Für eine vollständige Aufhebung die Stornorechnung verwenden.')
    allocations = reduced_income_shares(invoice, current.reduction)
    for row in history:
        for key, value in row.inputs['budget_shares'].items():
            allocations[int(key)] -= Decimal(value)
    distribute = {item['position']: item['shares'] for item in invoice.budget_distribution or []}
    previous = [item for credit in history for item in credited_positions(credit)]
    gross = document_lines(document)
    combined = defaultdict(Decimal)
    for line, evidence in items:
        remaining = {share['budget_id']: Decimal(str(share['amount'])) for share in distribute.get(line.positionsnummer, [])}
        if remaining:
            for old in previous:
                if old['position'] == line.positionsnummer:
                    for key, value in old['budget_shares'].items():
                        remaining[int(key)] -= Decimal(value)
        else:
            remaining = {invoice.budget_id: allocations.get(invoice.budget_id, ZERO)}
        available = {key: max(ZERO, min(value, allocations.get(key, ZERO))) for key, value in remaining.items()}
        amount = gross[line.positionsnummer]['amount']
        shares = proportional(amount, available)
        if sum(shares.values(), ZERO) != amount:
            raise HTTPException(422, 'Der Minderungsbetrag überschreitet die noch verfügbaren Anteile in der ursprünglichen Budgetverteilung.')
        for key, value in shares.items():
            allocations[key] -= value
            combined[key] += value
        evidence['budget_shares'] = {str(key): str(value) for key, value in shares.items() if value}
    combined = {key: value for key, value in combined.items() if value}
    budgets = lock_budgets(db, *combined)
    if len(budgets) != len(combined) or any(row.retention_purged_at for row in budgets):
        raise HTTPException(409, 'Das Budgetjournal für diese Teilgutschrift ist nicht mehr verfügbar.')
    return document, dict(positions=[evidence for _, evidence in items],
                          budget_shares={str(key): str(value) for key, value in combined.items()})


def issue(db, invoice, credit, issued_at, actor, *, sent_mail=None):
    from api.invoices import lock_budgets
    if credit.state == 'issued':
        return
    credit.state, credit.issued_at = 'issued', issued_at
    shares = credit.inputs['budget_shares']
    lock_budgets(db, *(int(key) for key in shares))
    for key, value in sorted(shares.items(), key=lambda pair: int(pair[0])):
        adjust_budget(db, invoice, int(key), Decimal(value), 'invoice.customer_credit')
    value = balance(db, invoice)
    if not invoice.is_archived and not value.outstanding:
        invoice.cash_paid_amount = value.paid
        invoice.status, invoice.is_archived = InvoiceStatus.OUT_PROCESS_CLOSED, True
    record_invoice_change(db, invoice, actor, 'invoice.customer_credit', sent_mail=sent_mail, correction={
        'id': credit.id, 'number': credit.invoice_number, 'original_invoice_number': invoice.invoice_number,
        'amount': str(credit.amount), 'artifacts': credit.document_data.get('_artifacts')})


def confirmed_correction_delivery(db, invoice, mail):
    if mail.purpose == 'CREDIT':
        credit = db.query(OutgoingCredit).filter_by(mail_id=mail.id, state='queued').first()
        if credit:
            issue(db, invoice, credit, mail.sent_at, credit.created_by, sent_mail=mail)
    elif mail.purpose == 'CANCELLATION':
        storno = db.get(OutgoingCancellation, invoice.id)
        if storno and storno.mail_id == mail.id and not storno.delivered_at:
            storno.delivered_at = mail.sent_at
            record_invoice_change(db, invoice, None, 'invoice.storno_delivered', sent_mail=mail, cancellation={
                'invoice_number': storno.invoice_number, 'original_invoice_number': invoice.invoice_number})
