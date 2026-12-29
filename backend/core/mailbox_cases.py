"""Conservative, message-local invoice identity and preserved original bundles."""
from decimal import Decimal, InvalidOperation
import re

from fastapi import HTTPException
from sqlalchemy.orm import defer

from core.browser_sessions import utcnow
from models.mailbox import InboxDocument, InboxMessage

OPEN = {'new', 'assigned'}
PDFA_DEFECTS = {'PDF_A_NONCOMPLIANT', 'PDF_A_FONT_NOT_EMBEDDED', 'PDF_A_LINK_FLAGS_MISSING'}


def only_errors(report, codes):
    errors = [issue for issue in report.get('issues', []) if issue.get('severity') not in {'information', 'warning'}]
    return bool(not report.get('issues_truncated') and errors
                and all(i.get('severity') == 'error' and i.get('code') in codes for i in errors))


def pdfa_only(row):
    data = row.extracted or {}
    report = data.get('validation_report') or {}
    return bool(row.media_type == 'application/pdf' and not row.error_code and not data.get('validation_error')
                and data.get('metadata') and report.get('input_sha256') == row.sha256
                and report.get('scope') == 'hybrid_pdf' and report.get('status') == 'ungueltig'
                and report.get('xml_valid') is True and report.get('pdfa_valid') is False
                and report.get('partial_profile') is False and only_errors(report, PDFA_DEFECTS))


def normalized(value):
    return ' '.join(str(value or '').split()).casefold()


def money(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def structured(row):
    report = (row.extracted or {}).get('validation_report') or {}
    return bool(not row.error_code and not (row.extracted or {}).get('validation_error')
                and report.get('status') == 'gueltig' and not report.get('partial_profile')
                and report.get('input_sha256') == row.sha256
                and (row.extracted or {}).get('metadata'))


def kind(row):
    if structured(row):
        return 'zugferd' if row.media_type == 'application/pdf' else 'xml'
    if (row.extracted or {}).get('metadata') or (row.extracted or {}).get('validation_error'):
        return 'uncertain'
    return 'pdf' if row.media_type == 'application/pdf' else 'other'


def match(left, right):
    """No filenames, sender guesses, OCR or float rounding establish identity."""
    if left.error_code or right.error_code:
        return None
    if left.sha256 == right.sha256:
        return ['Identischer Dateiinhalt (SHA-256)']
    if not structured(left) or not structured(right):
        return None
    if (left.extracted.get('cii_digest') and right.extracted.get('cii_digest')
            and left.extracted['cii_digest'] != right.extracted['cii_digest']):
        return None
    return matching_metadata(left, right)


def matching_metadata(left, right):
    a, b = (left.extracted or {})['metadata'], (right.extracted or {})['metadata']
    from core.duplicate_lines import line_keys
    if line_keys(a) != line_keys(b):
        return None  # Divergent line items need explicit review even at equal totals.
    required = {'rechnungsnummer': 'Rechnungsnummer', 'rechnungsdatum': 'Rechnungsdatum',
                'waehrung': 'Währung', 'lieferant_name': 'Lieferant', 'kunde_name': 'Empfänger'}
    for key in required:
        # Preserve punctuation and case of invoice identifiers; normalize only whitespace.
        av, bv = str(a.get(key) or '').strip(), str(b.get(key) or '').strip()
        if not av or not bv or (av != bv if key == 'rechnungsnummer' else normalized(av) != normalized(bv)):
            return None
    if money(a.get('gesamtbetrag_brutto')) is None or money(a.get('gesamtbetrag_brutto')) != money(b.get('gesamtbetrag_brutto')):
        return None
    # A name alone is not a sufficiently strong supplier identifier.
    identity = [key for key in ('ust_idnr', 'steuernummer')
                if normalized(a.get(key)) and normalized(a.get(key)) == normalized(b.get(key))]
    address_keys = ('lieferant_adresse', 'lieferant_plz', 'lieferant_ort', 'lieferant_land')
    if not identity and not all(normalized(a.get(k)) and normalized(a.get(k)) == normalized(b.get(k)) for k in address_keys):
        return None
    # Contradictory payment/recipient/reference data never disappear in a bundle.
    for key in ('kundennummer', 'bestellnummer', 'lieferant_id'):
        if a.get(key) and b.get(key) and a[key] != b[key]:
            return None
    for key in ('iban', 'ust_idnr', 'steuernummer', 'dokumenttyp', 'faelligkeitsdatum',
                'bezugsrechnungen',
                'kunde_adresse', 'kunde_plz', 'kunde_ort', 'kunde_land', *address_keys):
        av, bv = normalized(a.get(key)), normalized(b.get(key))
        if key == 'iban':
            av, bv = re.sub(r'\s', '', av), re.sub(r'\s', '', bv)
        if av and bv and av != bv:
            return None
    for key in ('zahlbetrag', 'gesamtbetrag_netto', 'gesamt_umsatzsteuerbetrag'):
        if a.get(key) is not None and b.get(key) is not None and money(a[key]) != money(b[key]):
            return None
    return [*required.values(), 'Bruttobetrag', 'Lieferantenkennung' if identity else 'Lieferantenanschrift']


def message_documents(db, message_id, *, locked=False):
    if locked:
        db.query(InboxMessage).filter_by(id=message_id).populate_existing().with_for_update().one()
    query = db.query(InboxDocument).filter_by(message_id=message_id).order_by(InboxDocument.id)
    if locked:
        query = query.populate_existing().with_for_update()
    return query.options(defer(InboxDocument.content)).all()


def root_id(row):
    return row.related_to or row.id


def members(rows, row):
    return [item for item in rows if root_id(item) == root_id(row)]


def same_xml_copy(pdf, xml, digests=None):
    """A narrow exception for preserving a copy, never for authorizing intake."""
    data, other = pdf.extracted or {}, xml.extracted or {}
    report = other.get('validation_report') or {}
    pdf_digest = digests.get(pdf.id) if digests is not None else data.get('cii_digest')
    xml_digest = digests.get(xml.id) if digests is not None else other.get('cii_digest')
    if (pdf.message_id != xml.message_id or pdf.media_type != 'application/pdf' or xml.media_type != 'application/xml'
            or not pdf_digest or pdf_digest != xml_digest
            or not (structured(pdf) or pdfa_only(pdf)) or xml.error_code or other.get('validation_error')
            or not other.get('metadata') or report.get('scope') != 'xml' or report.get('input_sha256') != xml.sha256
            or report.get('partial_profile') is not False or report.get('issues_truncated')
            or data['metadata'].get('dokumenttyp') != '380' or other['metadata'].get('dokumenttyp') != '380'):
        return False
    if not structured(xml) and not (
            report.get('status') == 'ungueltig' and report.get('engine') == 'KoSIT'
            and report.get('xml_valid') is False and not other['metadata'].get('kundennummer')
            and only_errors(report, {'BR-DE-15'})):
        return False
    return bool(matching_metadata(pdf, xml))


def attach_xml_copies(rows, *, historical_digests=None):
    """Pair only unambiguous roots, preserving all revisions, files and reports."""
    roots = [r for r in rows if not r.related_to and not r.error_code]
    linked = []
    for xml in roots:
        if (xml.related_to or xml.media_type != 'application/xml' or xml.invoice_id
                or not (xml.status in OPEN or (historical_digests is not None and xml.status == 'ignored'))):
            continue
        candidates = [p for p in roots if same_xml_copy(p, xml, historical_digests)]
        if len(candidates) != 1:
            continue
        pdf = candidates[0]
        existing = bool(pdf.invoice_id)
        if existing:
            if historical_digests is None or pdf.status != 'converted':
                continue
        elif pdf.status not in OPEN or xml.status not in OPEN:
            continue
        copies = members(rows, xml)
        group = members(rows, pdf) + copies
        if any(r.sha256 != xml.sha256 or r.invoice_id or r.status != xml.status
               or r.media_type != xml.media_type for r in copies):
            continue
        if any(r.error_code or any((r.extracted or {}).get(key) for key in
               ('rule_conflict', 'duplicate_request', 'incoming_cancellation_id')) for r in group):
            continue
        if len({r.budget_id for r in group if r.budget_id}) > 1:
            continue
        if xml.status in OPEN and any((r.extracted or {}).get('attachment_decision') for r in copies):
            continue
        budget = next((r.budget_id for r in group if r.budget_id), None)
        if existing and budget != pdf.budget_id:
            continue
        proof = historical_digests[xml.id] if historical_digests is not None else xml.extracted['cii_digest']
        if not existing:
            pdf.extracted = {**pdf.extracted, 'cii_digest': proof}
        for item in copies:
            item.related_to = pdf.id
            item.extracted = {**item.extracted, 'cii_digest': proof, 'case_role': 'supporting', 'xml_copy': True,
                              'case_evidence': ['Automatisch zugeordnet · Rechnungsdaten stimmen mit der eingebetteten XML überein']}
            linked.append((pdf, item, item.status))
            if existing:
                item.invoice_id = pdf.invoice_id
        for item in (copies if existing else group):
            item.budget_id = budget
            item.status = 'converted' if existing else ('assigned' if budget else 'new')
            item.version = (item.version or 1) + 1
            item.modified_at = utcnow()
    return linked


def auto_group(rows):
    """Called while importing or explicitly preparing an existing message for review."""
    roots = sorted([r for r in rows if not r.related_to and r.status in OPEN and not r.error_code],
                   key=lambda r: (kind(r) != 'zugferd', kind(r) != 'xml', r.id))
    for index, primary in enumerate(roots):
        if primary.related_to:
            continue
        for other in roots[index + 1:]:
            if other.related_to:
                continue
            group = members(rows, primary) + members(rows, other)
            if any((r.extracted or {}).get('rule_conflict') for r in group) and any(r.budget_id for r in group):
                continue
            if len({r.budget_id for r in group if r.budget_id}) > 1:
                continue
            if not all(match(a, b) for a in members(rows, primary) for b in members(rows, other)):
                continue
            budget = next((r.budget_id for r in group if r.budget_id), None)
            for item in group:
                if item.id != primary.id:
                    item.related_to = primary.id
                    item.extracted = {**(item.extracted or {}), 'case_evidence': match(primary, item), 'case_role': 'alternative'}
                item.budget_id = budget
                if any((r.extracted or {}).get('rule_conflict') for r in group):
                    item.extracted = {**(item.extracted or {}), 'rule_conflict': True}
                item.status = 'assigned' if budget else 'new'
                item.version = (item.version or 1) + 1
                item.modified_at = utcnow()
    return attach_xml_copies(rows)


def unresolved(rows):
    eligible = [r for r in rows if not r.error_code and r.media_type in {'application/pdf', 'application/xml'}]
    if len(eligible) < 2:
        return []
    paired = {r.related_to for r in eligible if (r.extracted or {}).get('xml_copy')}
    return [r for r in eligible if r.status in OPEN and not r.related_to and not structured(r)
            and not (r.id in paired and pdfa_only(r))
            and not (r.extracted or {}).get('attachment_decision')]


def require_resolved(rows):
    if unresolved(rows):
        raise HTTPException(409, 'Das Sekretariat muss zuerst klären, welche weiteren Anhänge zum selben oder zu einem eigenen Vorgang gehören.')


def require_bundle_open(rows, row):
    group = members(rows, row)
    # Also protect older, not-yet-grouped messages against a second conversion.
    if any(r.invoice_id and (r in group or match(row, r)) for r in rows):
        raise HTTPException(409, 'Dieser Vorgang wurde bereits als Rechnung erfasst. Bitte die bestehende Rechnung öffnen.')
    if any(r.status not in OPEN or r.error_code for r in group):
        raise HTTPException(409, 'Der Vorgang wurde inzwischen bearbeitet. Bitte neu laden.')
    return group


def can_choose_source(db, token, budget_id):
    from core.access import roles_for, responsible_org_ids
    from models.budget import Budget
    from models.user import User
    if 'secretary' in roles_for(token):
        return True
    budget = db.get(Budget, budget_id) if budget_id else None
    user_id = User.get_internal_id_by_keycloak_id(db, token['sub'])
    return bool(budget and budget.org_unit_id in responsible_org_ids(db, user_id))


def require_source_choice(db, token, row):
    if (row.extracted or {}).get('case_role') == 'supporting':
        raise HTTPException(409, 'Dieser Anhang ist eine Beilage. Bitte das Rechnungsoriginal des Vorgangs wählen.')
    if row.related_to and not can_choose_source(db, token, row.budget_id):
        raise HTTPException(403, 'Die Rechnungsquelle wählen das Sekretariat oder die zuständigen Budgetverantwortlichen.')
