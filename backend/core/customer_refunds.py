"""Approve and pay customer corrections while keeping their income classification."""
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException

from core.correspondence import formal_letter
from core.invoice_balance import ZERO, balance, proportional
from models.invoice import Invoice
from models.invoice_correction import OutgoingCredit
from schema.budget_distribution import DistributionLine
from schema.invoice import InvoiceCreate


def reference(invoice):
    return (getattr(invoice, 'document_data', None) or {}).get('_customer_refund')


def is_linked_refund():
    # The document marker also survives the eventual retention of the original.
    return Invoice.document_data['_customer_refund']['credit_id'].as_string().is_not(None)


def label(kind):
    return 'Stornorechnung' if kind == 'storno' else 'Teilgutschrift'


def delivery_action(invoice, step):
    """Present delivery before the signed payment step, also for existing refunds."""
    from core.self_billing import delivery
    if not step or step.step_id != 'MARK_AS_PAID' or getattr(invoice, 'extraction_source', None) != 'customer_refund':
        return None
    info = reference(invoice)
    if info and not delivery(invoice).get('at'):
        return 'Versandbestätigung ausstehend' if delivery(invoice) else label(info['kind']) + ' versenden'
    return None


def payout_amount(current, credit):
    reduction = current.corrected if credit.kind == 'storno' else min(credit.amount, current.corrected)
    return max(ZERO, reduction - current.outstanding)


def refund_mail(kind, number, original_number, payout, *, currency, sender):
    title = label(kind)
    amount = f'{payout:.2f}'.replace('.', ',')
    return {'subject': f'{title} zur Rechnung {original_number}', 'body': formal_letter(
        f'im Anhang übersenden wir Ihnen die {title} {number} zur Rechnung {original_number}.',
        f'Wir erstatten Ihnen den Betrag von {amount} {currency or "EUR"}.', sender=sender)}


def default_refund_mail(original, credit, payout):
    return refund_mail(credit.kind, credit.invoice_number, original.invoice_number, payout,
                       currency=original.currency, sender=original.supplier_name)


def editable(refund):
    from core.self_billing import delivery
    from models.invoice import InvoiceStatus
    info = reference(refund)
    return bool(info and info['kind'] == 'partial' and not refund.is_archived and not refund.is_paid
                and refund.status not in {InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED}
                and not delivery(refund) and not refund.bank_review and refund.cash_paid_amount is None
                and not any(step.completed or step.review_evidence for step in refund.workflows)
                and not any(a.approved_by or a.lead_approved_by for a in refund.budget_allocations))


def submit(db, original, credit, document, actor, command, *, refund=None):
    from api.invoices import create_invoice_record
    from core.audit import record_invoice_change
    from models.outgoing import OutgoingNumber

    payout = payout_amount(balance(db, original), credit)
    if not payout:
        raise HTTPException(409, 'Für diesen Korrekturbetrag ergibt sich keine Auszahlung.')
    shares = proportional(payout, {int(key): Decimal(value) for key, value in credit.inputs['budget_shares'].items()})
    title = f'{label(credit.kind)} zur Rechnung {original.invoice_number}'
    # Keep the verified document and its parties intact. The accounting record pays the customer.
    record = InvoiceCreate(invoice_number=credit.invoice_number, description=title, is_outgoing=False,
        amount=payout, payment_amount=payout, iban=command.refund_iban, account_name=original.customer_name,
        budget_id=original.budget_id, currency=original.currency, notes=credit.inputs['request']['reason'],
        invoice_date=datetime.combine(document.rechnungsdatum, datetime.min.time()),
        due_date=datetime.combine(document.rechnungsdatum, datetime.min.time()),
        supplier_name=original.customer_name, supplier_address=original.customer_address,
        supplier_zip_code=original.customer_zip_code, supplier_city=original.customer_city,
        supplier_country=original.customer_country, supplier_email=original.customer_email,
        customer_name=original.supplier_name, customer_address=original.supplier_address,
        customer_zip_code=original.supplier_zip_code, customer_city=original.supplier_city,
        customer_country=original.supplier_country, customer_email=original.supplier_email,
        service_period_start=original.service_period_start, service_period_end=original.service_period_end,
        vat_id=document.kunde_ust_idnr, extraction_source='customer_refund',
        budget_distribution=[DistributionLine(position='1', description=title, amount=payout,
            shares=[{'budget_id': key, 'amount': amount} for key, amount in shares.items() if amount])]
            if shares != {original.budget_id: payout} else None)
    data = dict(credit.document_data) | {'_customer_refund': dict(original_id=original.id,
        original_number=original.invoice_number, credit_id=credit.id, kind=credit.kind,
        mail=command.mail.model_dump() if command.mail else None)}
    from core.invoice_attachments import additional_file
    include_extra = additional_file(original, command.mail.include_additional_file if command.mail else None)
    fields = dict(document_format=credit.document_format, document_data=data,
        dispatch_data={'include_additional_file': True} if include_extra else None,
        file_name=credit.file_name, file_media_type='application/pdf', xml_name=credit.xml_name,
        validation_report=credit.validation_report)
    if refund is None:
        refund = create_invoice_record(db, record, actor, True, file_blob=credit.file_blob, xml_blob=credit.xml_blob,
            document_fields=fields, treasury_creator=True)
        credit.refund_invoice_id, credit.state = refund.id, 'review'
        db.get(OutgoingNumber, credit.number_key).invoice_id = refund.id
        action = 'invoice.customer_refund_submitted'
    else:
        from core import budget_distribution as distribution
        from core.incoming_policy import validate_intake
        from models.workflows import Workflows
        from workflows.workflows import Workflow
        previous = distribution.amounts(refund)
        refund.amount = refund.payment_amount = payout
        refund.iban, refund.notes = record.iban, record.notes
        refund.file_blob, refund.xml_blob = credit.file_blob, credit.xml_blob
        for key, value in fields.items():
            setattr(refund, key, value)
        changed = distribution.replace(db, refund, record.budget_distribution, actor, True,
                                       previous=previous, unchanged_assignment=True)
        if changed:
            # Keep the bound process version, including its amount thresholds.
            db.query(Workflows).filter_by(invoice_id=refund.id).delete()
            db.flush()
            db.expire(refund, ['workflows'])
            Workflow(refund, db).init(treasury_creator=True)
        validate_intake(db, refund)
        action = 'invoice.customer_refund_revised'
        record_invoice_change(db, refund, actor, action)
    record_invoice_change(db, original, actor, action, correction={
        'id': credit.id, 'number': credit.invoice_number, 'refund_invoice_id': refund.id, 'amount': str(payout)})
    return refund


def delivered(db, refund, actor, timestamp, *, sent_mail=None):
    from core.invoice_integrity import lock_invoice
    from core.outgoing_credit import issue

    info = reference(refund)
    if not info:
        return
    original = lock_invoice(db, info['original_id'])
    credit = db.query(OutgoingCredit).filter_by(id=info['credit_id'], invoice_id=original.id,
        refund_invoice_id=refund.id).one()
    issue(db, original, credit, timestamp, actor, sent_mail=sent_mail)
