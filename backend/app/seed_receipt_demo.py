"""Local-only outgoing invoices with a simulated dispatch and no mail delivery."""
import argparse
import asyncio
from datetime import timedelta
from decimal import Decimal

from api.e_invoices_outgoing import checked_document
from api.invoices import create_invoice_record
from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.budget_year import period, today
from core.config import settings
from core.generated_invoices import document_fields, invoice_record
from core.invoice_balance import for_receiving_payment
from core.outgoing import OutgoingInvoiceDocument
from core.outgoing_dispatch import delivery_evidence
from database import SessionLocal
from models import registry  # noqa: F401
from models.budget import Budget
from models.invoice import InvoiceStatus
from models.organizational_unit import OrganizationalUnit
from models.user import User
from tests.invoice_samples import invoice_data


async def seed(*, waivers=False):
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    day = today()
    topic, prefix = ('Restverzicht', 'DEMO-REST') if waivers else ('Zahlungseingang mit Skonto', 'DEMO-AR')
    name = f'DEMO · {topic} {day.year}'
    label = 'DEMO · Kein echter Versand und keine echte Forderung'
    with SessionLocal() as db:
        if db.query(Budget.id).filter_by(name=name).first():
            print('Beispiele bereits eingerichtet.', name)
            return
    cases = [('01', 'Skonto bis heute', 14), ('02', 'Kulanz nach Ablauf', 15),
             ('03', 'Teilzahlung und Restbetrag', 15), ('04', 'Kontrollfall Skonto', 14),
             ('05', 'Kontrollfall Kulanz', 15), ('06', 'Kontrollfall nach Teilzahlung', 15)]
    if waivers:
        cases = [(f'{index:02}', title, 7) for index, title in enumerate([
            'Kassengrenze · 69,00 EUR Eingang', 'Leitungsfreigabe · 68,99 EUR Eingang',
            'Rest nach Teilzahlung', 'Antrag zur Entscheidung', 'Kontrollfall Kasse',
            'Kontrollfall Freigabe', 'Kontrollfall Ablehnung'], 1)]
    examples = []
    for key, title, age in cases:
        issued = day - timedelta(days=age)
        doc = OutgoingInvoiceDocument.model_validate(invoice_data(rechnungsnummer=f'{prefix}-{day.year}-{key}',
            rechnungsdatum=issued, faelligkeitsdatum=issued + timedelta(days=30),
            leistung_beginn=issued, leistung_ende=issued, betreff='DEMO · ' + title,
            einleitung=label, **({} if waivers else dict(skonto_prozent='2', skonto_tage=14))))
        result, xml, pdf, report = await checked_document(doc, 'xrechnung')
        fields = document_fields(doc, 'xrechnung', report)
        fields['document_data']['_artifacts'] = {k:result[k] for k in ('pdf_sha256', 'xml_sha256')}
        fields['dispatch_data'] = dict(payment_days=30, date_mode='manual', manual_date=issued.isoformat(),
                                       finalized_on=issued.isoformat())
        examples.append((doc, fields, pdf, xml))
    with SessionLocal() as db:
        org = db.query(OrganizationalUnit).filter_by(name='Test-Bereitschaft').with_for_update().one()
        if db.query(Budget.id).filter_by(name=name).first():
            return
        actor = db.query(User).filter_by(username='secretary').one()
        treasury = db.query(User).filter_by(username='treasurer').one()
        start, end = period(day.year)
        budget = Budget(name=name, description=label, org_unit_id=org.id, total_amount=1000,
            remaining_amount=Decimal('1000'), outgoing_amount=0, outgoing_target=1000, start_date=start, end_date=end)
        db.add(budget)
        db.flush()
        links = {}
        for doc, fields, pdf, xml in examples:
            invoice = create_invoice_record(db, invoice_record(doc, budget.id, label), actor.id, global_finance=True,
                document_fields=fields, xml_blob=xml, file_blob=pdf)
            step = min(invoice.workflows, key=lambda s: s.step_position)
            if step.step_id != 'SENT2CUSTOMER':
                raise RuntimeError('Die Beispiele setzen den unveränderten Standardprozess voraus.')
            step.completed, step.completed_at, step.completed_by = True, utcnow(), actor.id
            invoice.status = InvoiceStatus.OUT_SENT_AWAITING_PAYMENT
            delivery_evidence(invoice, step.step_id, actor.id, 'post', note=label)
            record_invoice_change(db, invoice, actor.id, 'demo.simulated_dispatch', comment=label, workflow_step=step)
            allowed, reason = for_receiving_payment(db, invoice, treasury.id)
            if not allowed:
                raise RuntimeError(reason)
            links[invoice.invoice_number] = invoice.id
        db.commit()
        print('Budget', budget.id)
        for key, value in links.items():
            print(key, value)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--waivers', action='store_true')
    asyncio.run(seed(**vars(parser.parse_args())))
