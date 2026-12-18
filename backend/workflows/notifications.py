"""Internal, escaped HTML notifications with a permission-checked deep link."""
from html import escape
from urllib.parse import quote
from fastapi import HTTPException
import re
from core.config import settings
from models.branding import BrandingConfiguration
from models.user import User
from core.org_memberships import responsible_users
from models.organizational_unit import OrganizationalUnit
from models.mailbox import InboxDocument
from workflows.mail import Mail


def invoice_path(invoice):
    page = 'RechnungsDetails' if invoice.is_outgoing else 'RechnungseingangEinzelansicht'
    return f'/rechnungen/{page}?id={invoice.id}'


def internal_mail(*, db, subject, text_body, invoice=None, budget=None, items=(), sections=(), purpose=None, kind='status', actor_id=None):
    inbox_digest = purpose == 'notification.inbox_reminder'
    path = (invoice_path(invoice) if invoice is not None else
            f'/budget/buchungen?budget={int(budget.id)}' if budget is not None else
            '/posteingang' if inbox_digest else '/startseite')
    url = settings.APP_PUBLIC_URL.rstrip('/') + path
    brand = db.get(BrandingConfiguration, 1)
    color = brand.accent_color if brand and not brand.drk_branding else '#e60005'
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color or ''):
        color = '#e60005'
    rgb = [int(color[i:i+2],16)/255 for i in (1,3,5)]
    lum = sum(w*(c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4) for w,c in zip((.2126,.7152,.0722),rgb))
    foreground = '#000000' if (lum+.05)/.05 >= 1.05/(lum+.05) else '#ffffff'
    organization = ' '.join(filter(None, (getattr(brand, f'organization_line_{n}', '') for n in (1,2,3)))) if brand and brand.show_organization_name else ''
    label = ('Rechnung öffnen' if invoice is not None else 'Budget öffnen' if budget is not None else
             'Posteingang öffnen' if inbox_digest else 'Übersicht öffnen')
    body = '<br>'.join(escape(text_body).splitlines())
    from core.bank_review import WARNING_TITLE
    for title, entries in [(None, items), *sections]:
        item_html, item_text = [], []
        for item, detail in entries:
            is_invoice = hasattr(item, 'invoice_number')
            is_inbox = isinstance(item, InboxDocument)
            item_path = (f'/posteingang?document={quote(item.id, safe="")}' if is_inbox else
                         invoice_path(item) if is_invoice else f'/budget/buchungen?budget={int(item.id)}')
            item_url = settings.APP_PUBLIC_URL.rstrip('/') + item_path
            heading = item.filename if is_inbox else item.invoice_number if is_invoice else item.name
            amount = (f'{item.amount:,.2f}'.translate(str.maketrans(',.', '.,')) + f' {item.currency}'
                      if is_invoice else '')
            context = [item.description, item.budget.name if item.budget else None] if is_invoice else []
            context = ' · '.join(dict.fromkeys(str(value) for value in context if value))
            description = '<br>'.join(escape(detail).splitlines())
            if context:
                description = f'<span style="color:#4d5a65">{escape(context)}</span><br>{description}'
            button = 'Vorgang öffnen' if is_invoice or is_inbox else 'Budget öffnen'
            cell = 'padding:12px 10px;border-bottom:1px solid #dce3e8;vertical-align:top'
            if title == WARNING_TITLE:
                cell += ';color:#a41422;background:#fff0f1;font-weight:bold'
            amount_html = f'<br><span style="white-space:nowrap">{escape(amount)}</span>' if amount else ''
            item_html.append(
                f'<tr><td style="{cell}"><strong>{escape(heading)}</strong>{amount_html}</td>'
                f'<td style="{cell}">{description}</td>'
                f'<td style="{cell};text-align:right"><a href="{escape(item_url, quote=True)}" '
                f'aria-label="{escape(button + " " + heading, quote=True)}" '
                f'style="color:#344b60;font-weight:bold;text-decoration:underline">{button}</a></td></tr>'
            )
            item_text.append('\n'.join(filter(None, (
                ' · '.join(filter(None, (str(heading), amount))), context, detail, f'{button}: {item_url}',
            ))))
        if item_html:
            if title:
                color = 'color:#a41422;' if title == WARNING_TITLE else ''
                body += f'<h2 style="{color}font-size:19px;margin:28px 0 8px">{escape(title)}</h2>'
            body += (
                '<table class="digest-table" aria-label="' + escape(title or 'Vorgänge', quote=True) +
                '" cellspacing="0" style="width:100%;border-collapse:collapse;font-size:14px">'
                '<thead><tr style="background:#f2f5f7;text-align:left">'
                '<th scope="col" style="padding:8px 10px;width:24%">Vorgang</th>'
                '<th scope="col" style="padding:8px 10px">Aufgabe oder Stand</th>'
                '<th scope="col" style="padding:8px 10px;width:16%;text-align:right">Link</th>'
                '</tr></thead><tbody>' + ''.join(item_html) + '</tbody></table>'
            )
        if item_text:
            text_body += '\n\n' + (title + '\n\n' if title else '') + '\n\n'.join(item_text)
    maximum_width = 840 if items or sections else 600
    html = f'''<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>@media(max-width:480px){{.outer{{padding:16px 8px!important}}.content{{padding:20px 12px!important}}.digest-table{{font-size:12px!important}}.digest-table th,.digest-table td{{padding:8px 5px!important}}}}</style></head>
<body style="margin:0;background:#f2f5f7;color:#202e38;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellspacing="0"><tr><td class="outer" align="center" style="padding:40px 16px">
<table role="presentation" width="100%" cellspacing="0" style="max-width:{maximum_width}px;table-layout:fixed;background:#fff;border:1px solid #dce3e8;border-radius:20px;overflow:hidden">
<tr><td height="6" bgcolor="{color}"></td></tr><tr><td class="content" style="padding:32px 36px;overflow-wrap:anywhere">
<p style="font-size:20px;font-weight:bold">Rechnungsverwaltung</p><p style="color:#4d5a65">{escape(organization)}</p>
<h1 style="font-family:Georgia,serif;font-size:28px;line-height:1.35">{escape(subject)}</h1>
<div style="font-size:15px;line-height:1.7;color:#4d5a65">{body}</div>
<table role="presentation" cellspacing="0" style="margin:28px 0 20px"><tr><td bgcolor="{color}" style="border-radius:10px"><a href="{escape(url,quote=True)}" style="display:inline-block;padding:15px 24px;color:{foreground};font-weight:bold;text-decoration:none">{label}</a></td></tr></table>
<p style="font-size:13px;line-height:1.7">Bitte melden Sie sich mit Ihrem persönlichen Konto an.</p>
<p style="font-size:12px;word-break:break-all"><a href="{escape(url,quote=True)}" style="color:#344b60">{escape(url)}</a></p>
</td></tr><tr><td class="content" style="padding:24px 36px;border-top:1px solid #dce3e8;font-size:12px;color:#4d5a65">Automatische Benachrichtigung aus der Rechnungsverwaltung.</td></tr></table></td></tr></table></body></html>'''
    # Only the dispatcher builds an actual outbox snapshot. Business callers
    # record events, so every internal recipient gets their effective interval.
    if purpose is None:
        from workflows.notification_events import NotificationMail
        # The dispatcher adds the table's link; keep it out of the event detail.
        return NotificationMail(db=db, subject=subject, detail=text_body, text_body=text_body+f'\n\n{label}:\n{url}\n',
                                html_body=html, kind=kind, actor_id=actor_id, invoice=invoice, budget=budget)
    return Mail(db=db, subject=subject, text_body=text_body+f'\n\n{label}:\n{url}\n', html_body=html, purpose=purpose)


def leadership_unit(invoice):
    unit = invoice.budget.org_unit.parent if invoice.budget and invoice.budget.org_unit else None
    visited = set()
    while unit and unit.id not in visited:
        visited.add(unit.id)
        if unit.voted and not unit.is_archived:
            return unit
        unit = unit.parent
    return None


def leadership_users(db, invoice):
    from core.org_memberships import responsibility_unit
    from core.budget_distribution import distributed
    if distributed(invoice):
        result = {}
        for allocation in invoice.budget_allocations:
            unit = responsibility_unit(db, allocation.budget.org_unit, elected_only=True)
            for person in responsible_users(db, unit.id) if unit else []:
                result[person.id] = person
        return list(result.values())
    if getattr(invoice, 'treasury_review_required', False):
        from workflows.treasury_review import leadership_unit as treasury_leadership
        unit = treasury_leadership(invoice, db=db)
    else:
        own = invoice.budget.org_unit if invoice.budget else None
        unit = responsibility_unit(db, own.parent if own else None, elected_only=True)
    return responsible_users(db, unit.id) if unit else []


def notify_leadership(db, invoice, *, actor_id, approval=False):
    if invoice.top_level_approval and not invoice.treasury_review_required:
        return
    users = leadership_users(db, invoice)
    emails = [u.email for u in users if u.email]
    if not emails:
        raise HTTPException(422, 'Für die verpflichtende Leitungsinformation fehlt eine aktive übergeordnete Leitung mit E-Mail-Adresse. Bitte die Organisation ergänzen.')
    subject = ('Freigabe erforderlich: ' if approval else 'Zur Information: ') + f'Rechnung {invoice.invoice_number}'
    text = ('Bitte prüfen und genehmigen Sie die Rechnung.' if approval else
            'Die Rechnung wurde freigegeben. Keine weitere Freigabe erforderlich.')
    mail = internal_mail(db=db, subject=subject, text_body=text, invoice=invoice,
                         kind='approval' if approval else 'leadership_info', actor_id=actor_id)
    mail.add_address('to', emails)
    mail.send()
