"""Local demo for statement reconciliation. No genuine dispatch or bank data."""
import argparse
import asyncio
from datetime import timedelta
from decimal import Decimal

from api.e_invoices_outgoing import checked_document
from api.invoices import create_invoice_record
from app.bank_examples import CUSTOMERS, REVIEW_CUSTOMERS
from app.seed_discount_demo import example
from app.seed_duplicate_demo import stage_after_budget_review
from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.budget_year import assign_donation_budget, bookable, period, today, year_policy
from core.config import settings
from core.generated_invoices import document_fields, invoice_record
from core.incoming_documents import check_incoming
from core.invoice_balance import for_receiving_payment
from core.outgoing import OutgoingInvoiceDocument
from core.outgoing_dispatch import delivery_evidence
from database import SessionLocal
from models import registry  # noqa: F401
from models.budget import Budget
from models.invoice import InvoiceStatus
from models.organizational_unit import OrganizationalUnit
from models.user import User
from schema.invoice import InvoiceCreate
from tests.invoice_samples import invoice_data


async def seed(*, review=False):
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    day = today()
    name = f'DEMO · Bankprüfung {day.year}' if review else f'DEMO · Bankimport {day.year}'
    label = 'DEMO · Kein echter Versand und keine echte Forderung'
    with SessionLocal() as db:
        if db.query(Budget.id).filter_by(name=name).first():
            print('Bankbeispiele bereits eingerichtet.')
            return
    issued = day - timedelta(days=min(day.day - 1, 2))
    outgoing, incoming = [], []
    for key, customer, net in REVIEW_CUSTOMERS if review else CUSTOMERS:
        values = invoice_data(rechnungsnummer=f'BI-{day.year}-{key}', rechnungsdatum=issued,
            faelligkeitsdatum=issued + timedelta(days=30), leistung_beginn=issued, leistung_ende=issued,
            kunde_name=customer, betreff='DEMO · Sanitätsdienst ' + key, einleitung=label)
        values['posten'][0].update(menge='1', einzelpreis_netto=net)
        if key in ('909', '454'):
            values.update(skonto_prozent='2', skonto_tage=14)
        doc = OutgoingInvoiceDocument.model_validate(values)
        result, xml, pdf, report = await checked_document(doc, 'xrechnung')
        fields = document_fields(doc, 'xrechnung', report)
        fields['document_data']['_artifacts'] = {k:result[k] for k in ('pdf_sha256', 'xml_sha256')}
        fields['dispatch_data'] = dict(payment_days=30, date_mode='manual', manual_date=issued.isoformat(),
                                       finalized_on=issued.isoformat())
        outgoing.append((doc, fields, pdf, xml))
    suppliers = ([('41', '140'), ('42', '170'), ('43', '115'), ('44', '125')] if review else
                 [('11', '100'), ('12', '60.47'), ('13', '80')])
    for key, net in suppliers:
        number = f'BE-{day.year}-{key}'
        incoming.append(await check_incoming(example(number, label, net, issued), number+'.xml'))
    with SessionLocal() as db:
        org = db.query(OrganizationalUnit).filter_by(name='Test-Bereitschaft').with_for_update().one()
        if db.query(Budget.id).filter_by(name=name).first():
            return
        actor = db.query(User).filter_by(username='secretary').one()
        treasury = db.query(User).filter_by(username='treasurer').one()
        start, end = period(day.year)
        def new_budget(title):
            b = Budget(name=title, description=label, org_unit_id=org.id, total_amount=3000,
                remaining_amount=Decimal('3000'), outgoing_amount=0, outgoing_target=3000, start_date=start, end_date=end)
            db.add(b)
            db.flush()
            return b
        budget = new_budget(name)
        title = f'DEMO · Spenden {day.year}'
        donations = db.query(Budget).filter_by(name=title).first() or new_budget(title)
        for doc, fields, pdf, xml in outgoing:
            invoice = create_invoice_record(db, invoice_record(doc, budget.id, label), actor.id, global_finance=True,
                document_fields=fields, xml_blob=xml, file_blob=pdf)
            step = min(invoice.workflows, key=lambda s: s.step_position)
            if step.step_id != 'SENT2CUSTOMER':
                raise RuntimeError('Die Beispiele setzen den Standardprozess voraus.')
            step.completed, step.completed_at, step.completed_by = True, utcnow(), actor.id
            invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
            delivery_evidence(invoice, step.step_id, actor.id, 'post', note=label)
            record_invoice_change(db, invoice, actor.id, 'demo.simulated_dispatch', comment=label, workflow_step=step)
            allowed, reason = for_receiving_payment(db, invoice, treasury.id)
            if not allowed:
                raise RuntimeError(reason)
        for i, doc in enumerate(incoming):
            record = doc.record(InvoiceCreate.model_validate(dict(**doc.suggested(), budget_id=budget.id,
                description=label, is_outgoing=False, notes=label)), None)
            invoice = create_invoice_record(db, record, actor.id, global_finance=True, **doc.persistence(None, record))
            if i < 2:
                stage_after_budget_review(db, invoice, 'MARK_AS_PAID', comment=label)
        print('Bankimport', budget.id, 'Spenden', donations.id, 'Datum', day)
        db.commit()


def seed_donation_default():
    """Only opt in on local demo data. Never overwrite an existing choice."""
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    with SessionLocal() as db:
        rules = year_policy(db, lock=True)
        if rules.donation_budget_id:
            print('Vorhandenes Spendenbudget unverändert.')
            return
        budget = db.query(Budget).filter_by(name=f'DEMO · Spenden {today().year}',
            description='DEMO · Kein echter Versand und keine echte Forderung').one()
        if not bookable(budget):
            raise RuntimeError('Das Spendenbudget der Demo ist nicht aktiv.')
        assign_donation_budget(db, rules, budget.id, None)
        db.commit()
        print('Standardbudget der Demo für Spenden', budget.id)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--review', action='store_true', help='Zusätzliche Beispiele für Skonto und Nachprüfung')
    parser.add_argument('--donations', action='store_true', help='Vorhandenes Demo-Spendenbudget als Standard verwenden')
    args = parser.parse_args()
    if args.donations:
        seed_donation_default()
    else:
        asyncio.run(seed(review=args.review))
