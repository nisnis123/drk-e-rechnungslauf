"""Populate only the local DRK demo with synthetic invoices for cash discounts."""
import asyncio
from datetime import timedelta
from decimal import Decimal

from lxml import etree

from app.seed_duplicate_demo import add_message, stage_after_budget_review, LABEL
from api.invoices import create_invoice_record
from core.budget_year import period, today
from core.config import settings
from core.incoming_documents import check_incoming
from core.invoice_document import InvoiceDocument
from core.invoice_xml import NS, cii, node, ubl, xml_bytes
from database import SessionLocal
from models.budget import Budget
from models.organizational_unit import OrganizationalUnit
from models.user import User
from schema.invoice import InvoiceCreate
from tests.invoice_samples import invoice_data


CASES = [
    ('SKONTO-01', 'Mit Skonto', '60.47', 1),
    ('SKONTO-02', 'Vollständig bezahlt', '100', 1),
    ('SKONTO-03', 'Frist abgelaufen', '80', 17),
    ('SKONTO-04', 'Zwei Fristen und Teilbasis', '120', 9),
    ('SKONTO-05', 'Beleg im Posteingang', '60.47', 1),
    ('SKONTO-06', 'Kontrollfall mit Skonto', '60.47', 1),
    ('SKONTO-07', 'Kontrollfall ohne Skonto', '90', 1),
]


def example(number, title, price, issued):
    item = dict(positionsnummer='1', beschreibung='Testmaterial · ' + title, menge='1', einheit='C62',
                einzelpreis_netto=price, umsatzsteuersatz='19', steuerkategorie='S')
    data = invoice_data(rechnungsnummer=number, lieferant_name='DEMO Musterhandel ' + number,
        lieferant_id='DEMO-' + number, betreff=LABEL, bestellnummer='BEST-' + number,
        rechnungsdatum=issued, faelligkeitsdatum=issued + timedelta(days=30),
        leistung_beginn=issued, leistung_ende=issued, posten=[item], skonto_prozent='2', skonto_tage=14)
    doc = InvoiceDocument.model_validate(data)
    if number == 'SKONTO-04':
        return ubl(doc).replace(b'#SKONTO#TAGE=14#PROZENT=2.00#',
            b'#SKONTO#TAGE=7#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#BASISBETRAG=50.00#')
    if number in {'SKONTO-02', 'SKONTO-07'}:
        return ubl(doc)
    root = etree.fromstring(cii(doc, xrechnung=True))
    product = root.find('.//ram:SpecifiedTradeProduct', NS)
    name = product.find('ram:Name', NS)
    node(product, 'ram:Description', name.text)
    name.text = 'ART-' + number
    product.insert(0, node(product, 'ram:SellerAssignedID', name.text))
    terms = root.find('.//ram:SpecifiedTradePaymentTerms/ram:Description', NS)
    terms.text = f'#SKONTO#TAGE=14#PROZENT=2.00#BASISBETRAG={doc.gross:.2f}#\n'
    return xml_bytes(root)


async def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    day = today()
    name = f'DEMO · Skonto {day.year}'
    with SessionLocal() as db:
        if db.query(Budget.id).filter_by(name=name).first():
            print('Skontobeispiele sind bereits eingerichtet.')
            return
    examples = []
    for number, title, price, age in CASES:
        doc = await check_incoming(example(number, title, price, day - timedelta(days=age)), number+'.xml')
        if not doc.structured or not doc.metadata.get('skontostaffeln'):
            raise RuntimeError(f'{number} nicht vollständig erkannt. {doc.report.get("issues", [])[:2]}')
        examples.append((number, title, doc))
    with SessionLocal() as db:
        org = db.query(OrganizationalUnit).filter_by(name='Test-Bereitschaft').with_for_update().one()
        if db.query(Budget.id).filter_by(name=name).first():
            return
        actor = db.query(User).filter_by(username='secretary').one()
        start, end = period(day.year)
        budget = Budget(name=name, description=LABEL, org_unit_id=org.id, total_amount=1000,
            remaining_amount=Decimal('1000'), outgoing_amount=0, outgoing_target=0, start_date=start, end_date=end)
        db.add(budget)
        db.flush()
        links = {}
        for number, title, doc in examples:
            if number == 'SKONTO-05':
                links[number] = add_message(db, budget, number, 'Skonto · ' + title, doc)
                continue
            record = doc.record(InvoiceCreate.model_validate(dict(**doc.suggested(), budget_id=budget.id,
                description='DEMO · ' + title, is_outgoing=False, notes=LABEL)), None)
            invoice = create_invoice_record(db, record, actor.id, global_finance=True, **doc.persistence(None, record))
            stage_after_budget_review(db, invoice, 'MARK_AS_PAID', comment='DEMO · Simulierte Budgetfreigabe für den Skontotest.')
            links[number] = invoice.id
        db.commit()
        print('Budget', budget.id, budget.remaining_amount)
        for key, value in links.items():
            print(key, value)


if __name__ == '__main__':
    asyncio.run(seed())
