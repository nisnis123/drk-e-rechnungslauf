"""Reproducible, local-only PDF cases. No XML, dispatch or real payments."""
import asyncio
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas


def money(amount):
    return f'{amount:.2f}'.replace('.', ',') + ' EUR'


def example(number, issued, gross, rate=None, days=None, *, fixed=False, tiers=None):
    stream = BytesIO()
    pdf = Canvas(stream, pagesize=A4, invariant=True)
    pdf.setTitle('Testrechnung ' + number)
    pdf.setAuthor('Lokaler Testverein')
    ink, muted, blue = '#20334B', '#506681', '#124B97'

    def line(x, y, text, size=11, bold=False, color=ink, right=False):
        pdf.setFillColor(HexColor(color))
        pdf.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
        (pdf.drawRightString if right else pdf.drawString)(x, y, text)

    def rule(y):
        pdf.setStrokeColor(HexColor('#C9D6E4'))
        pdf.line(46, y, 549, y)

    supplier = 'DEMO Papierkontor ' + number[-2:]
    line(46, 774, supplier, 17, True, blue)
    line(549, 774, 'TESTBELEG  /  KEINE ZAHLUNG', 10, True, muted, True)
    rule(750)
    line(46, 705, 'Lokaler Testverein', 12, True)
    line(46, 687, 'Test-Bereitschaft', 11, False, muted)
    line(46, 605, 'Rechnung', 26, True)
    due = issued + timedelta(days=30)
    for y, text in [(564, 'Rechnungsnummer: ' + number), (543, 'Rechnungsdatum: ' + issued.strftime('%d.%m.%Y')),
                    (522, 'Fällig am: ' + due.strftime('%d.%m.%Y'))]:
        line(46, y, text)
    rule(491)
    line(46, 468, 'Position', 10, True, muted)
    line(549, 468, 'Summe brutto', 10, True, muted, True)
    line(46, 434, '1   Verbrauchsmaterial für die Bereitschaft')
    line(549, 434, money(gross), right=True)
    rule(408)
    line(46, 377, 'Bruttobetrag: ' + money(gross), 14, True)
    pdf.setFillColor(HexColor('#EFF5FC'))
    pdf.roundRect(46, 234, 503, 104, 8, fill=1, stroke=0)
    line(62, 311, 'Zahlungsbedingungen', 12, True, blue)
    if tiers:
        for i, tier in enumerate(tiers):
            percent = tier['percent'].replace('.', ',')
            line(62, 284 - 25*i, f"{percent} % Skonto bei Zahlung innerhalb von {tier['days']} Tagen ab Rechnungsdatum.", 11, True)
    elif rate:
        deadline = (issued + timedelta(days=days)).strftime('%d.%m.%Y')
        period = 'bis zum ' + deadline if fixed else f'innerhalb von {days} Tagen ab Rechnungsdatum'
        line(62, 284, f"{str(rate).replace('.', ',')} % Skonto bei Zahlung {period}.", 11, True)
        line(62, 259, 'Danach ist der volle Betrag bis zum ' + due.strftime('%d.%m.%Y') + ' fällig.')
    else:
        line(62, 284, 'Zahlung ohne Abzug bis zum ' + due.strftime('%d.%m.%Y') + '.', 11, True)
    rule(93)
    line(46, 68, 'Fiktive Rechnung für die lokale Testinstanz. Keine Überweisung ausführen.', 10, False, muted)
    line(549, 68, '1 / 1', 10, False, muted, True)
    pdf.save()
    return stream.getvalue()


async def seed(*, staggered=False):
    from app.seed_duplicate_demo import add_message, stage_after_budget_review
    from api.e_invoices_incoming import IncomingSubmission
    from api.invoices import create_invoice_record
    from core.budget_year import period, today
    from core.config import settings
    from core.incoming_documents import check_incoming
    from database import SessionLocal
    from models.budget import Budget
    from models.organizational_unit import OrganizationalUnit
    from models.user import User

    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != 'DRK-local':
        raise RuntimeError('Nur für die lokale Testumgebung.')
    day = today()
    name = f'DEMO · Skontostufen {day.year}' if staggered else f'DEMO · PDF-Skonto {day.year}'
    tiers = [dict(percent='2.5', days=7), dict(percent='1.5', days=14)] if staggered else None
    cases = [
        ('08', 'Zwei Stufen bearbeiten', '240', None, None, 0, 'edit'),
        ('09', 'Beide Fristen offen', '100', None, None, 0, 'payment'),
        ('10', 'Erste Frist abgelaufen', '100', None, None, 8, 'payment'),
    ] if staggered else [
        ('01', 'Skonto bearbeiten', '1250', '2', 10, 0, 'edit'),
        ('02', 'Letzter Skontotag', '71.96', '2', 10, 10, 'payment'),
        ('03', 'Frist abgelaufen', '125', '2', 7, 8, 'payment'),
        ('04', 'Ohne Skonto', '119', None, None, 1, 'edit'),
        ('05', 'Skonto im Posteingang erfassen', '240', '2.5', 14, 0, 'inbox'),
    ]
    examples = []
    for key, title, amount, percent, days, age, action in cases:
        issued = day - timedelta(days=age)
        number = f'PDF-SK-{day.year}-{key}'
        fixed = key in {'02', '05'}
        pdf = example(number, issued, Decimal(amount), percent, days, fixed=fixed, tiers=tiers)
        checked = await check_incoming(pdf, number + '.pdf')
        if not checked.plain_pdf:
            raise RuntimeError('PDF ohne XML erwartet.')
        terms = None if not percent else dict(percent=percent, **(
            dict(deadline=issued + timedelta(days=days)) if fixed else dict(days=days)))
        examples.append((number, title, amount, issued, checked, tiers or terms, action))

    with SessionLocal() as db:
        org = db.query(OrganizationalUnit).filter_by(name='Test-Bereitschaft').with_for_update().one()
        if db.query(Budget.id).filter_by(name=name).first():
            print('PDF-Testfälle bereits vorhanden.')
            return
        start, end = period(day.year)
        actor = db.query(User).filter_by(username='secretary').one()
        budget = Budget(name=name, description='Lokale PDF-Testfälle', org_unit_id=org.id,
            total_amount=5000, remaining_amount=5000, outgoing_amount=0, outgoing_target=0, start_date=start, end_date=end)
        db.add(budget)
        db.flush()
        links = {}
        for number, title, amount, issued, checked, terms, action in examples:
            if action == 'inbox':
                links[number] = add_message(db, budget, number, title, checked)
                continue
            submission = IncomingSubmission(invoice=dict(invoice_number=number, supplier_name='DEMO Papierkontor ' + number[-2:],
                invoice_date=issued.isoformat(), due_date=(issued + timedelta(days=30)).isoformat(),
                amount=amount, currency='EUR', budget_id=budget.id, is_outgoing=False, description='DEMO · ' + title),
                reviewed=True, review_reason='DEMO · Beträge und Zahlungsbedingungen am PDF geprüft.', manual_discount=terms)
            record, files = checked.reviewed_submission(submission)
            invoice = create_invoice_record(db, record, actor.id, global_finance=True, **files)
            if action == 'payment':
                stage_after_budget_review(db, invoice, 'MARK_AS_PAID', comment='DEMO · Simulierte Budgetfreigabe für PDF-Skonto.')
            links[number] = invoice.id
        db.commit()
        print('Budget', budget.id, budget.remaining_amount)
        for number, key in links.items():
            print(number, key)


if __name__ == '__main__':
    from argparse import ArgumentParser
    parser = ArgumentParser()
    parser.add_argument('--tiers', action='store_true')
    asyncio.run(seed(staggered=parser.parse_args().tiers))
