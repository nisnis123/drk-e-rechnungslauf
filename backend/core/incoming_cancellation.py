"""Match supplier reversals conservatively; release paid funds only after treasury evidence."""
import hashlib
import json
import re
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import load_only

from core.audit import record_invoice_change
from core.browser_sessions import utcnow
from core.incoming_documents import require_intact_incoming
from core.invoice_integrity import lock_invoice
from core.mailbox_cases import money, normalized
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows

CLOSED = {InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
          InvoiceStatus.OUT_PROCESS_CLOSED, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED}
PAID = {InvoiceStatus.PAID, InvoiceStatus.OUT_PROCESS_CLOSED, InvoiceStatus.OUT_PAYMENT_RECEIVED_BOOKED}


def is_correction(metadata):
    gross = money((metadata or {}).get('gesamtbetrag_brutto'))
    return (metadata or {}).get('dokumenttyp') in {'381','384'} or (gross is not None and gross < 0)


def references(metadata):
    refs = metadata.get('bezugsrechnungen') or []
    if not refs and metadata.get('bezugsrechnung'):
        refs = [{'nummer':metadata['bezugsrechnung'], 'datum':metadata.get('bezugsrechnungsdatum')}]
    return refs


def paid(db, invoice):
    return invoice.status in PAID or db.query(Workflows.invoice_id).filter(
        Workflows.invoice_id == invoice.id, Workflows.completed.is_(True), Workflows.completed_by.is_not(None),
        Workflows.step_id.in_(['PAID','MARK_AS_PAID','PROCESS_CLOSED','OUT_PAYMENT_RECEIVED_BOOKED'])).first() is not None


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def identities(metadata):
    fiscal = normalized(metadata.get('ust_idnr') or metadata.get('steuernummer')).replace(' ','')
    supplier = fiscal or '|'.join(normalized(metadata.get(k)) for k in
        ['lieferant_name','lieferant_adresse','lieferant_plz','lieferant_ort','lieferant_land'])
    number = str(metadata.get('rechnungsnummer') or '').strip()
    keys = ['rechnungsnummer','rechnungsdatum','dokumenttyp','waehrung','lieferant_name','kunde_name',
            'lieferant_adresse','lieferant_plz','lieferant_ort','lieferant_land','ust_idnr','steuernummer']
    semantic = {k:normalized(metadata.get(k)) for k in keys}
    semantic['references'] = references(metadata)
    for key in ['gesamtbetrag_brutto','gesamtbetrag_netto','gesamt_umsatzsteuerbetrag','zahlbetrag']:
        value = money(metadata.get(key))
        semantic[key] = str(value.normalize()) if value is not None else None
    return digest([supplier,number]), digest(semantic)


def match_problem(db, case, invoice, *, manual=False, manual_amount=None, partial=False):
    require_intact(case)
    metadata = case.document_data
    refs = references(metadata)
    structured = case.validation_report.get('status') == 'gueltig' and not case.validation_report.get('partial_profile')
    if invoice and invoice.is_supplier_credit:
        return 'Eine eigenständige Lieferantengutschrift ist keine zu korrigierende Eingangsrechnung.'
    if not invoice or invoice.is_outgoing or not invoice.budget_id:
        return 'Es fehlt eine zugeordnete Eingangsrechnung mit Budget.'
    from core.self_billing import requires_delivery
    if requires_delivery(invoice):
        return 'Eine selbst ausgestellte Gutschrift kann hier nicht mit einem Fremdbeleg korrigiert werden.'
    if invoice.budget.retention_purged_at:
        return 'Das Buchungsjournal dieses Budgets wurde nach Fristablauf gelöscht.'
    try:
        require_intact_incoming(invoice)
    except ValueError as exc:
        return str(exc)
    if not manual and not structured:
        return 'Der Stornobeleg benötigt eine manuelle Prüfung am Original.'
    if len(refs) > 1 or (len(refs) != 1 and not manual):
        return 'Eine automatische Vollstornierung benötigt genau eine Originalreferenz.'
    if refs:
        if str(refs[0].get('nummer') or '').strip() != invoice.invoice_number:
            return 'Die Originalreferenz passt nicht zur ausgewählten Rechnung.'
        if refs[0].get('datum') and invoice.invoice_date and str(refs[0]['datum'])[:10] != invoice.invoice_date.date().isoformat():
            return 'Das referenzierte Rechnungsdatum stimmt nicht mit dem Original überein.'
    currency = (case.currency if manual and not structured else metadata.get('waehrung'))
    if currency != invoice.currency:
        return 'Die Währung stimmt nicht mit der Originalrechnung überein.'
    gross = money(metadata.get('gesamtbetrag_brutto'))
    if structured:
        kind = metadata.get('dokumenttyp')
        if gross is None or not ((kind == '381' and gross > 0) or (kind in {'384','380'} and gross < 0)):
            return 'Diese Rechnungskorrektur ist kein vollständiger aufhebender Stornobeleg.'
    elif manual:
        gross = manual_amount
    if partial and (not gross or abs(gross) >= (invoice.amount or 0)):
        return 'Eine Teilgutschrift muss kleiner als der Betrag der Originalrechnung sein.'
    if not partial and (gross is None or abs(gross) != invoice.amount or not invoice.amount):
        return 'Teilstorno oder abweichender Betrag: Der Vorgang bleibt zur fachlichen Prüfung offen.'
    for source,target in [('gesamtbetrag_netto','total_net_amount'),('gesamt_umsatzsteuerbetrag','total_tax_amount')]:
        value, original = money(metadata.get(source)), getattr(invoice,target)
        if structured and value is not None and original is not None:
            if partial and abs(value) > abs(original):
                return 'Netto- oder Steuerbetrag überschreitet die Originalrechnung.'
            if not partial and abs(value) != abs(original):
                return 'Netto- oder Steuerbetrag stimmt nicht mit dem vollständigen Original überein.'
    if not structured and manual:
        return None
    source = (invoice.document_data or {}).get('metadata',{})
    same_id = False
    for field,column in [('ust_idnr','vat_id'),('steuernummer','tax_number')]:
        left,right = normalized(metadata.get(field)).replace(' ',''), normalized(getattr(invoice,column)).replace(' ','')
        if left and right and left != right:
            return 'Die Steuerkennung des Lieferanten weicht vom Original ab.'
        same_id |= bool(left and left == right)
    address = [('lieferant_adresse','supplier_address'),('lieferant_plz','supplier_zip_code'),
               ('lieferant_ort','supplier_city'),('lieferant_land','supplier_country')]
    same_address = all(normalized(metadata.get(a)) and normalized(metadata.get(a)) == normalized(getattr(invoice,b)) for a,b in address)
    if normalized(metadata.get('lieferant_name')) != normalized(invoice.supplier_name):
        return 'Der Lieferantenname stimmt nicht mit der Originalrechnung überein.'
    if not (same_id or same_address) and not manual:
        return 'Die Lieferantenidentität ist nicht eindeutig belegt. Bitte am Original prüfen.'
    for field,column in [('kunde_name','customer_name'),('kunde_plz','customer_zip_code'),('kunde_land','customer_country')]:
        left,right = normalized(metadata.get(field)), normalized(getattr(invoice,column) or source.get(field))
        if left and right and left != right:
            return 'Der Rechnungsempfänger stimmt nicht mit dem Original überein.'
    return None


def snapshot(case):
    return dict(id=case.id,state=case.state,number=case.invoice_number,amount=str(case.amount) if case.amount is not None else None,
        currency=case.currency,original_invoice_id=case.original_invoice_id,journal_entry_id=case.journal_entry_id,
        reason=case.reason,kind=case.kind,budget_credit=case.budget_credit,budget_released=case.budget_released)


def require_intact(case):
    original = case.file_blob or case.xml_blob
    artifacts = case.document_data.get('_artifacts',{})
    if (not original or hashlib.sha256(original).hexdigest() != case.fingerprint
            or case.validation_report.get('input_sha256') != case.fingerprint):
        raise HTTPException(409,'Der gespeicherte Stornobeleg stimmt nicht mit seinem Original und Prüfbericht überein.')
    for key,blob in [('pdf_sha256',case.file_blob),('xml_sha256',case.xml_blob)]:
        if (hashlib.sha256(blob).hexdigest() if blob else None) != artifacts.get(key):
            raise HTTPException(409,'Die gespeicherten Stornodateien wurden verändert.')


def apply(db, case, invoice, *, actor=None, manual=False, manual_amount=None, review_reason=''):
    from core.invoice_balance import balance, has_partial_credit, release_incoming_credit
    invoice = lock_invoice(db,invoice.id)
    issue = match_problem(db,case,invoice,manual=manual,manual_amount=manual_amount)
    if issue:
        case.reason = issue
        return False
    if has_partial_credit(db, invoice):
        case.reason = 'Zu dieser Rechnung wurden bereits Teilgutschriften übernommen. Bitte die Belegfolge fachlich klären.'
        return False
    previous = db.query(IncomingCancellation.id).filter(IncomingCancellation.original_invoice_id == invoice.id,
        IncomingCancellation.id != case.id).first()
    if previous:
        case.reason = 'Zu dieser Rechnung wurde bereits ein vollständiges Storno verarbeitet. Bitte die Belege fachlich klären.'
        return False
    tracked = balance(db, invoice) if invoice.cash_paid_amount is not None else None
    case.original_invoice_id,case.budget_id = invoice.id,invoice.budget_id
    case.amount,case.currency = invoice.amount,invoice.currency
    case.applied_at,case.version = utcnow(),case.version + 1
    closed = bool(invoice.is_archived or invoice.status in CLOSED or paid(db,invoice))
    if tracked and (tracked.paid or tracked.offset_in):
        from core.payment_discount import after_discount
        case.state, case.reason = 'refund_pending', 'Die Kasse muss den Ausgleich zu den bereits erfassten Zahlungen prüfen.'
        case.budget_credit = {str(key): str(value) for key, value in after_discount(db, invoice).items()}
        release_incoming_credit(db, invoice, case, tracked.outstanding, 'invoice.release')
        invoice.is_archived = True
        if not closed:
            invoice.status = InvoiceStatus.REJECTED
        closed = True
    elif closed:
        case.state = 'refund_pending'
        case.reason = 'Abgeschlossener Originalvorgang: Die Kasse muss die Rückzahlung prüfen.'
    else:
        case.state,case.reason = 'closed','Vollständiges Lieferantenstorno: Der laufende Prozess wurde beendet und die Budgetbindung freigegeben.'
        invoice.status,invoice.is_archived = InvoiceStatus.REJECTED,True
        from core.budget_distribution import release
        release(db, invoice)
    if review_reason:
        case.reason += '\nManuelle Prüfung: ' + review_reason
    position = max((s.step_position for s in invoice.workflows),default=0) + 1
    db.add(Workflows(invoice_id=invoice.id,step_id='SUPPLIER_REFUND_REQUESTED' if closed else 'SUPPLIER_CANCELLED',
        step_position=position,description='Lieferantenstorno: Rückzahlung durch Kasse prüfen' if closed else 'Durch vollständiges Lieferantenstorno beendet',
        responsible='Kassier' if closed else 'System',action='',completed=True,completed_by=actor,completed_at=utcnow()))
    record_invoice_change(db,invoice,actor,'invoice.supplier_refund_requested' if closed else 'invoice.supplier_cancelled',
        incoming_cancellation=snapshot(case))
    return True


def apply_partial(db, case, invoice, *, actor, manual_amount, correction_number, allocations, review_reason):
    from core.payment_discount import after_discount
    from core.invoice_balance import balance, incoming_cases, release_incoming_credit
    invoice = lock_invoice(db, invoice.id)
    issue = match_problem(db, case, invoice, manual=True, manual_amount=manual_amount, partial=True)
    if issue:
        raise HTTPException(422, issue)
    current = balance(db, invoice)
    if current.cancelled or invoice.status == InvoiceStatus.REJECTED:
        raise HTTPException(409, 'Die Originalrechnung wurde bereits aufgehoben oder verworfen.')
    if case.document_data.get('_manual_only') or case.duplicate_of_id:
        raise HTTPException(409, 'Zu dieser Belegnummer liegt ein weiterer Beleg vor. Bitte die Originale fachlich klären.')
    structured = case.validation_report.get('status') == 'gueltig' and not case.validation_report.get('partial_profile')
    credit = case.amount if structured else manual_amount
    number = ((case.invoice_number if structured else correction_number) or '').strip()
    if not number:
        raise HTTPException(422, 'Bitte die Belegnummer der Teilgutschrift erfassen.')
    previous_credits = incoming_cases(db, invoice).filter_by(kind='partial').all()
    if any(normalized(previous.invoice_number) == normalized(number) for previous in previous_credits):
        raise HTTPException(409, 'Diese Teilgutschriftsnummer wurde bereits mit der Originalrechnung verknüpft.')
    if credit is None or credit + current.credit > invoice.amount:
        raise HTTPException(422, 'Die Summe der Teilgutschriften überschreitet die Originalrechnung.')
    original_amounts = after_discount(db, invoice)
    shares = allocations or ({next(iter(original_amounts)): credit} if len(original_amounts) == 1 else {})
    if sum(shares.values(), Decimal(0)) != credit or set(shares) - set(original_amounts):
        raise HTTPException(422, 'Bitte den Gesamtbetrag auf die Budgets der Originalrechnung verteilen.')
    for previous in previous_credits:
        for key, value in previous.budget_credit.items():
            original_amounts[int(key)] -= Decimal(value)
    if any(value > original_amounts[key] for key, value in shares.items()):
        raise HTTPException(422, 'Ein Budgetanteil überschreitet den noch verfügbaren Betrag der Originalrechnung.')
    case.kind, case.state, case.amount, case.invoice_number = 'partial', 'applied', credit, number
    case.original_invoice_id, case.budget_id = invoice.id, invoice.budget_id
    case.applied_at, case.version = utcnow(), case.version + 1
    case.reason = 'Teilgutschrift geprüft und zugeordnet. ' + review_reason
    case.budget_credit = {str(key): str(value) for key, value in shares.items()}
    release_incoming_credit(db, invoice, case, min(credit, current.outstanding), 'invoice.supplier_credit')
    record_invoice_change(db, invoice, actor, 'invoice.supplier_credit', incoming_cancellation=snapshot(case))


def auto_match(db, case, *, allowed_org_ids=None, global_access=True, actor=None):
    if case.document_data.get('_manual_only'):
        return False
    refs = references(case.document_data)
    if len(refs) != 1 or not refs[0].get('nummer'):
        case.reason = 'Der Stornobeleg enthält keine eindeutige einzelne Originalreferenz. Bitte manuell zuordnen.'
        return False
    from models.budget import Budget
    query = db.query(Invoice).join(Budget).filter(Invoice.is_outgoing.is_(False),Invoice.invoice_number == refs[0]['nummer'])
    if not global_access:
        query = query.filter(Budget.org_unit_id.in_(allowed_org_ids or []))
    originals = [i for i in query if i.invoice_number == str(refs[0]['nummer']).strip()]
    if len(originals) > 1:
        # A number alone no longer identifies a supplier's original. Preserve
        # ambiguity when several attempts by the same supplier could match.
        originals = [i for i in originals if match_problem(db, case, i) is None]
    if len(originals) != 1:
        case.reason = 'Die Originalrechnung wurde nicht eindeutig gefunden oder ist nicht zugänglich.'
        return False
    return apply(db,case,originals[0],actor=actor)


def register(db, checked, *, source_document_id=None, budget_id=None, actor=None, allowed_org_ids=None, global_access=True):
    metadata = checked.metadata
    fingerprint = hashlib.sha256(checked.original).hexdigest()
    from core.supplier_credit import check_original
    check_original(db, fingerprint, standalone=False)
    previous = db.query(IncomingCancellation).filter_by(fingerprint=fingerprint).first()
    if previous:
        if previous.state == 'review':
            auto_match(db,previous,allowed_org_ids=allowed_org_ids,global_access=global_access,actor=actor)
        return previous
    identity_key,semantic = identities(metadata)
    identified = bool(checked.structured and metadata.get('rechnungsnummer') and metadata.get('lieferant_name') and (
        metadata.get('ust_idnr') or metadata.get('steuernummer') or all(metadata.get(k) for k in
            ['lieferant_adresse','lieferant_plz','lieferant_ort','lieferant_land'])))
    known = db.query(IncomingCancellation).options(load_only(IncomingCancellation.id,IncomingCancellation.semantic_hash,
        IncomingCancellation.state,IncomingCancellation.budget_id)).filter_by(identity_key=identity_key,duplicate_of_id=None).order_by(IncomingCancellation.created_at, IncomingCancellation.id).first() if identified else None
    files = checked.persistence(None)
    gross = money(metadata.get('gesamtbetrag_brutto'))
    if gross is not None and (abs(gross) > Decimal('9999999999999999.99') or gross != gross.quantize(Decimal('.01'))):
        gross = None
    refs = references(metadata)
    ref_number = str(refs[0].get('nummer') or '') if len(refs) == 1 else ''
    currency = metadata.get('waehrung')
    currency = currency if isinstance(currency,str) and re.fullmatch(r'[A-Z]{3}',currency) else None
    case = IncomingCancellation(fingerprint=fingerprint,identity_key=identity_key,semantic_hash=semantic,
        reference_number=ref_number if 0 < len(ref_number) <= 100 else None,
        source_document_id=source_document_id,budget_id=budget_id,created_by=actor,created_at=utcnow(),version=1,
        state='review',invoice_number=str(metadata.get('rechnungsnummer') or '')[:100] or None,
        amount=abs(gross) if gross is not None else None,currency=currency,reason='',
        document_data={**metadata,'_artifacts':files['document_fields']['document_data']['_artifacts']},validation_report=checked.report,file_blob=files['file_blob'],xml_blob=files['xml_blob'],
        file_name=files['document_fields']['file_name'],xml_name=files['document_fields']['xml_name'])
    db.add(case); db.flush()
    if known:
        if known.semantic_hash == semantic:
            if known.state == 'review':
                auto_match(db,known,allowed_org_ids=allowed_org_ids,global_access=global_access,actor=actor)
            case.duplicate_of_id,case.budget_id,case.state = known.id,known.budget_id,'duplicate'
            case.reason = 'Weiteres Original desselben Stornobelegs; keine erneute Buchung.'
        else:
            case.reason = 'Dieselbe Stornonummer liegt mit abweichenden Angaben vor. Bitte fachlich klären.'
            case.document_data = {**case.document_data,'_manual_only':True}
    elif not is_correction(metadata):
        case.reason = 'Bitte den Korrekturbeleg prüfen und einer Originalrechnung zuordnen.'
    else:
        auto_match(db,case,allowed_org_ids=allowed_org_ids,global_access=global_access,actor=actor)
    return case


def link_inbox(db, case, row):
    from core.mailbox_cases import members,message_documents
    primary = db.get(IncomingCancellation,case.duplicate_of_id) if case.duplicate_of_id else case
    for item in members(message_documents(db,row.message_id),row):
        item.extracted = {**(item.extracted or {}),'incoming_cancellation_id':case.id}
        if primary.original_invoice_id:
            item.invoice_id,item.budget_id,item.status = primary.original_invoice_id,primary.budget_id,'converted'
        item.version,item.modified_at = item.version + 1,utcnow()


def import_cancellations(db, rows):
    from core.incoming_check_cache import unpack
    from core.mailbox_cases import unresolved
    from core.mailbox_actions import complete_message
    # Ambiguous mail bundles must be classified before any financial change.
    if unresolved(rows):
        return
    for row in rows:
        if row.related_to or row.status not in {'new','assigned'} or row.error_code:
            continue
        metadata = (row.extracted or {}).get('metadata') or {}
        if not is_correction(metadata):
            continue
        if metadata.get('dokumenttyp') == '381' and not references(metadata) and (money(metadata.get('gesamtbetrag_brutto')) or 0) > 0:
            # Leave unreferenced credits in intake for explicit classification.
            continue
        checked = unpack(row.check_cache,row.content,row.filename)
        if checked is None:
            continue
        case = register(db,checked,source_document_id=row.id,budget_id=row.budget_id)
        link_inbox(db,case,row)
    if rows:
        complete_message(db,rows[0].message_id)


def reconcile_original(db, invoice):
    from core.self_billing import requires_delivery
    if invoice.is_outgoing or requires_delivery(invoice):
        return
    for case in db.query(IncomingCancellation).filter_by(state='review',original_invoice_id=None,duplicate_of_id=None,reference_number=invoice.invoice_number):
        refs = references(case.document_data)
        if not case.document_data.get('_manual_only') and len(refs) == 1 and refs[0].get('nummer') == invoice.invoice_number and auto_match(db,case):
            if case.source_document_id:
                from models.mailbox import InboxDocument
                row = db.get(InboxDocument,case.source_document_id)
                if row:
                    link_inbox(db,case,row)
                    from core.mailbox_actions import complete_message
                    complete_message(db,row.message_id)


def confirm(db, case, invoice, actor, command):
    from models.audit import BudgetEntry
    from models.budget import Budget
    if case.state != 'refund_pending' or case.journal_entry_id or case.confirmed_at:
        raise HTTPException(409,'Dieser Rückzahlungsvorgang ist bereits abgeschlossen oder noch nicht zugeordnet.')
    if case.budget_credit:
        raise HTTPException(409, 'Bitte den tatsächlichen Ausgleich in Korrekturen und Rückzahlungen erfassen.')
    require_intact(case)
    budget = db.query(Budget).filter_by(id=case.budget_id).populate_existing().with_for_update().one()
    from core.budget_distribution import amounts
    from api.invoices import lock_budgets
    totals = amounts(invoice)
    budgets = {b.id: b for b in lock_budgets(db, *totals)}
    if any(b.retention_purged_at for b in budgets.values()):
        raise HTTPException(409, 'Eines der Budgetjournale wurde nach Fristablauf gelöscht.')
    if budget.retention_purged_at:
        raise HTTPException(409,'Das Budgetjournal wurde nach Fristablauf gelöscht.')
    if command.received:
        if not paid(db,invoice):
            raise HTTPException(409,'Für das Original ist keine Zahlung dokumentiert. Bitte den Zahlungsnachweis zuerst fachlich klären.')
        if command.amount != case.amount:
            raise HTTPException(422,'Bitte den vollständigen Rückzahlungsbetrag bestätigen. Teilrückzahlungen schließen den Vorgang nicht ab.')
        if invoice.invoice_date and command.booking_date < invoice.invoice_date.date():
            raise HTTPException(422,'Das Rückzahlungsdatum liegt vor dem Datum der Originalrechnung.')
        for budget_id, amount in totals.items():
            budgets[budget_id].remaining_amount += amount
            entry = BudgetEntry(budget_id=budget_id,invoice_id=invoice.id,incoming_delta=-amount,outgoing_delta=0,
                reason='invoice.refund_received')
            db.add(entry); db.flush()
        case.journal_entry_id,case.booking_date,case.state = entry.id,command.booking_date,'refunded'
    else:
        if paid(db,invoice):
            raise HTTPException(422,'Eine bezahlte Originalrechnung benötigt die Bestätigung der vollständigen Rückzahlung.')
        from sqlalchemy import func
        for budget_id, amount in totals.items():
            binding = db.query(func.coalesce(func.sum(BudgetEntry.incoming_delta),0)).filter_by(invoice_id=invoice.id,budget_id=budget_id).scalar()
            if binding not in {Decimal(0),amount}:
                raise HTTPException(409,'Die bestehende Budgetbindung muss vor dem Abschluss fachlich geklärt werden.')
            if binding:
                budgets[budget_id].remaining_amount += binding
                entry = BudgetEntry(budget_id=budget_id,invoice_id=invoice.id,incoming_delta=-binding,outgoing_delta=0,reason='invoice.release')
                db.add(entry); db.flush()
                case.journal_entry_id = entry.id
        case.state = 'no_refund'
    case.reason,case.confirmed_by,case.confirmed_at = command.reason,actor,utcnow()
    case.version += 1
    db.add(Workflows(invoice_id=invoice.id,step_id='SUPPLIER_REFUND_RECEIVED' if command.received else 'SUPPLIER_NO_REFUND',
        step_position=max((s.step_position for s in invoice.workflows),default=0)+1,
        description='Rückzahlung bestätigt und Budget gutgeschrieben' if command.received else 'Kasse: keine Rückzahlung erforderlich',
        responsible='Kassier',action='',completed=True,completed_by=actor,completed_at=utcnow()))
    record_invoice_change(db,invoice,actor,'invoice.refund_received' if command.received else 'invoice.refund_not_required',
        incoming_cancellation=snapshot(case))


def queue_notifications(db, people):
    from core.org_memberships import responsible_users
    from workflows.notifications import internal_mail
    for case in db.query(IncomingCancellation).filter(IncomingCancellation.original_invoice_id.is_not(None),
            IncomingCancellation.notified_version < IncomingCancellation.version):
        invoice = db.get(Invoice,case.original_invoice_id)
        from core.org_memberships import effective_responsible_users
        owner_ids = {u.id for u in effective_responsible_users(db, invoice.budget.org_unit)} | {invoice.creator_id}
        emails = {p.email for p in people if p.can_read(invoice) and ('treasurer' in p.roles or p.user_id in owner_ids)}
        if not emails:
            continue
        detail = f'Stornobeleg {case.invoice_number or case.id} zu Rechnung {invoice.invoice_number}.\n{case.reason}'
        if case.state == 'refund_pending':
            detail += f'\nRückzahlung von {case.amount:.2f} {case.currency} offen. Zuständig: Kasse.'
        mail = internal_mail(db=db,subject='Lieferantenstorno / Rückzahlung',text_body=detail,invoice=invoice,
            kind='incoming_cancellation')
        mail.add_address('to',list(emails)); mail.send()
        case.notified_version = case.version
