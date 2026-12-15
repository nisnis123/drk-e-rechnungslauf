"""Parse structured non-delivery reports inside the isolated MIME worker."""
from email import policy
from email.parser import BytesHeaderParser
import re
from uuid import UUID


def explanation(status, diagnostic):
    text = diagnostic.casefold()
    if status == '5.2.2' or any(s in text for s in ('quota exceeded', 'quotaexceeded', 'mailbox full', 'over quota')):
        return 'Das Postfach ist voll. Bitte später erneut versuchen oder eine andere Adresse erfragen.'
    if status == '5.1.1' or any(s in text for s in ('user unknown', 'unknown recipient', 'no such user')):
        return 'Das Postfach wurde nicht gefunden. Bitte die E-Mail-Adresse prüfen.'
    if 'unrouteable address' in text or 'unroutable address' in text or status in {'5.1.2', '5.4.4'}:
        return 'Die Adresse ist nicht erreichbar. Bitte die Schreibweise und den Teil nach dem @ prüfen.'
    if 'recipient address rejected' in text or status == '5.4.1':
        return 'Der empfangende Mailserver hat die Adresse abgelehnt. Bitte die Adresse und die Empfangsberechtigung prüfen.'
    if status in {'5.2.3', '5.3.4'} or 'message too large' in text:
        return 'Die Nachricht ist zu groß für das Zielpostfach. Bitte einen anderen Versandweg wählen.'
    if status.startswith('5.7.'):
        return 'Der empfangende Mailserver hat die Nachricht aus Sicherheitsgründen abgewiesen. Bitte beim Empfänger nachfragen.'
    if status.startswith('5.4.'):
        return 'Der empfangende Mailserver war nicht erreichbar. Bitte später erneut versuchen.'
    return 'Die E-Mail konnte nicht zugestellt werden. Bitte die Adresse prüfen oder beim Empfänger nachfragen.'


def single(message, name):
    values = message.get_all(name, [])
    return str(values[0]).strip() if len(values) == 1 else ''


def delivery_report(message):
    """None for ordinary mail, {} for reports with no unambiguous permanent failure."""
    from core.mailbox_mime import address

    if message.get_content_type() != 'multipart/report' or message.get_param('report-type', '').lower() != 'delivery-status':
        return None
    parts = list(message.iter_parts())
    reports = [p for p in parts if p.get_content_type() == 'message/delivery-status']
    originals = [p for p in parts if p.get_content_type() in ('message/rfc822', 'text/rfc822-headers')]
    if len(reports) != 1 or len(originals) > 1 or not reports[0].is_multipart():
        return {}
    blocks = [b for b in reports[0].get_payload() if b.keys()]
    if len(blocks) != 2 or not single(blocks[0], 'Reporting-MTA'):
        return {}
    failure = blocks[1]
    status = single(failure, 'Status')
    if single(failure, 'Action').lower() != 'failed' or not re.fullmatch(r'5\.\d{1,3}\.\d{1,3}', status):
        return {}
    kind, _, recipient = single(failure, 'Final-Recipient').partition(';')
    recipient = address(recipient.strip())
    if kind.strip().lower() != 'rfc822' or not recipient:
        return {}
    # Header-only reports can still give us our exact SMTP Message-ID. Without
    # a returned original, require the exact token plus both envelope endpoints.
    sender = address(single(message, 'To'))
    if not sender:
        return {}
    if not originals:
        original_id = single(message, 'In-Reply-To')
        marker = ''
    else:
        original = returned_headers(originals[0])
        if (not original or sender != address(single(original, 'From'))
                or recipient != address(single(original, 'To'))):
            return {}
        original_id = single(original, 'Message-ID')
        if 'In-Reply-To' in message and (not original_id or single(message, 'In-Reply-To') != original_id):
            return {}
        marker = single(original, 'X-DRK-Outbox-ID')
        if 'X-DRK-Outbox-ID' in original and not marker:
            return {}
    # References can contain several unrelated attempts (especially Outlook
    # forwards). Never use the thread, subject, document hashes or invoice number.
    match = re.fullmatch(r'<drk\.([a-f0-9-]{36})@([^<>\s]+)>', original_id)
    if match:
        if (marker and marker != match[1]) or match[2].casefold() != sender.split('@')[-1].casefold():
            return {}
        marker = match[1]
    try:
        key = UUID(marker)
    except ValueError:
        return {}
    if key.version != 4 or str(key) != marker:
        return {}
    return {'outbox_id': marker, 'sender': sender, 'recipient': recipient,
            'status': status, 'reason': explanation(status, single(failure, 'Diagnostic-Code'))}


def returned_headers(part):
    if part.get_content_type() == 'text/rfc822-headers':
        data = part.get_payload(decode=True)
        if not data or len(data) > 65536:
            return None
        return BytesHeaderParser(policy=policy.default).parsebytes(data)
    if part.is_multipart() and len(part.get_payload()) == 1:
        return part.get_payload(0)
    return None
