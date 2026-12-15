"""Editable plain-text delivery proposal; address and documents remain server-owned."""
from core.correspondence import formal_letter


def default_content(invoice, step_id, *, amounts=None):
    number = invoice.invoice_number
    sender = invoice.supplier_name
    if step_id == 'SENT2CUSTOMER':
        deadline = (f'bis zum {invoice.due_date:%d.%m.%Y}' if invoice.due_date
                    else 'innerhalb der vereinbarten Zahlungsfrist')
        return {'subject': f'Ihre Rechnung {number}', 'body': formal_letter(
            f'im Anhang übersenden wir Ihnen die Rechnung {number}.',
            f'Bitte überweisen Sie den Rechnungsbetrag {deadline} unter Angabe der Rechnungsnummer.',
            sender=sender)}

    prefix = 'Zahlungserinnerung' if step_id == 'REMINDER_1_SENT' else 'Zweite Zahlungserinnerung'
    due = f' (fällig am {invoice.due_date:%d.%m.%Y})' if invoice.due_date else ''
    reference = f'für die Rechnung {number}{due}'
    opening = f'{reference} haben wir bisher keinen Zahlungseingang festgestellt.'
    if amounts and amounts.tracked:
        currency = invoice.currency or 'EUR'
        open_amount = f'{amounts.outstanding:.2f}'.replace('.', ',') + ' ' + currency
        opening = f'{reference} sind noch {open_amount} offen.'
        if amounts.paid:
            paid_amount = f'{amounts.paid:.2f}'.replace('.', ',') + ' ' + currency
            opening += (f' Wir haben bereits Zahlungen in Höhe von insgesamt {paid_amount} erhalten '
                        'und bei der Ermittlung des offenen Betrags berücksichtigt.')
    documents = 'Die Rechnung und die zugehörigen Teilgutschriften' if amounts and amounts.credit else 'Die Rechnung'
    return {'subject': f'{prefix}: Rechnung {number}', 'body': formal_letter(
        opening,
        'Wir bitten Sie, den offenen Betrag unter Angabe der Rechnungsnummer zu überweisen. '
        'Sollten Sie den offenen Betrag inzwischen überwiesen haben, betrachten Sie diese Nachricht bitte als gegenstandslos.',
        f'{documents} finden Sie im Anhang.', sender=sender)}
