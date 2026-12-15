"""Map one canonical outgoing document to financial records and immutable files."""

from datetime import datetime, time
import hashlib

from fastapi import HTTPException
from pydantic import ValidationError
from core.invoice_document import InvoiceLine, IssuerProfile, position_groups, rounded, shared_tax_reason, tax_reason_text
from email_validator import EmailNotValidError, validate_email
from schema.invoice import InvoiceCreate, OutgoingPosition, OutgoingPositionGroup, OutgoingPositions


def invoice_record(doc, budget_id, notes=None):
    def dt(value):
        return datetime.combine(value, time()) if value else None

    data = dict(
        invoice_number=doc.rechnungsnummer,
        is_outgoing=True,
        description=doc.betreff or "Ausgangsrechnung",
        amount=doc.gross,
        budget_id=budget_id,
        notes=notes,
        invoice_date=dt(doc.rechnungsdatum),
        due_date=dt(doc.faelligkeitsdatum),
        currency=doc.waehrung,
        total_net_amount=doc.net,
        total_tax_amount=doc.tax,
        iban=doc.iban,
        bic=doc.bic,
        bank_name=doc.bankname,
        account_name=doc.kontoname,
        vat_id=doc.ust_idnr,
        tax_number=doc.steuernummer,
        service_period_start=dt(doc.leistung_beginn),
        service_period_end=dt(doc.leistung_ende),
        discount_percentage=doc.skonto_prozent,
        discount_days=doc.skonto_tage,
        payment_terms=doc.terms,
        payment_amount=doc.payable,
        extraction_source="generated",
        items=[
            dict(
                position=i,
                description=p.beschreibung,
                amount=p.net,
                tax_percent=p.umsatzsteuersatz,
                tax_amount=rounded(p.net * p.umsatzsteuersatz / 100),
            )
            for i, p in enumerate(doc.posten, 1)
        ],
    )
    for prefix, target in [("lieferant", "supplier"), ("kunde", "customer")]:
        for german, english in [
            ("name", "name"),
            ("adresse", "address"),
            ("plz", "zip_code"),
            ("ort", "city"),
            ("land", "country"),
            ("email", "email"),
        ]:
            data[target + "_" + english] = getattr(doc, prefix + "_" + german)
    return InvoiceCreate(**data)


def outgoing_position_view(document_data):
    source = document_data.get("posten") if isinstance(document_data, dict) else None
    if not isinstance(source, list) or not source:
        return None
    try:
        lines = [InvoiceLine.model_validate(line) for line in source]
    except ValidationError:
        # Older records can still be opened with their stored accounting positions.
        return None

    tax_note = shared_tax_reason(lines)
    groups = []
    for title, group, subtotal in position_groups(lines):
        positions = []
        for line in group:
            discount_kind, discount_value = line.display_discount
            positions.append(OutgoingPosition(
                number=line.positionsnummer, description=line.beschreibung,
                quantity=line.menge, unit=line.einheit, unit_price=line.einzelpreis_netto,
                tax_percent=line.umsatzsteuersatz, discount_kind=discount_kind,
                discount_value=discount_value, net_amount=line.net,
                tax_note=None if tax_note else tax_reason_text(line.steuerkategorie, line.steuerbefreiungsgrund),
            ))
        groups.append(OutgoingPositionGroup(title=title, positions=positions, subtotal=subtotal))
    return OutgoingPositions(groups=groups, show_discount=any(line.has_discount for line in lines), tax_note=tax_note)


def document_fields(doc, format_, report):
    return {
        "document_data": doc.model_dump(mode="json"),
        "document_format": format_,
        "validation_report": report.model_dump(mode="json"),
        "file_name": "Rechnung_" + safe_number(doc.rechnungsnummer) + ".pdf",
        "file_media_type": "application/pdf",
        "xml_name": ("XRechnung_" if format_ == "xrechnung" else "Factur-X_")
        + safe_number(doc.rechnungsnummer)
        + ".xml",
    }


def safe_number(value):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in value)[:100]


def check_issuer(config, document, revision):
    if config.revision != revision:
        raise HTTPException(
            409,
            "Die Vereinskonfiguration wurde geändert. Bitte neu laden und die Rechnung erneut prüfen.",
        )
    profile = config.organization.get("issuer")
    if not profile:
        raise HTTPException(
            409,
            "Bitte zuerst unter Rechnungssteller die Vereins- und Kontodaten einrichten.",
        )
    expected = IssuerProfile.model_validate(profile).model_dump(mode="json")
    actual = document.model_dump(mode="json")
    if any(actual[key] != value for key, value in expected.items() if key != "lieferant_id"):
        raise HTTPException(
            409,
            "Die Rechnungsstellerdaten stimmen nicht mit der aktuellen Vereinskonfiguration überein.",
        )


def require_validated_outgoing(invoice, *, email=False):
    """Must run inside the locked workflow transaction before any mail is queued."""
    report = invoice.validation_report or {}
    if (
        not invoice.document_data
        or invoice.document_format not in {"xrechnung", "zugferd"}
        or report.get("status") != "gueltig"
        or report.get("partial_profile")
        or not invoice.file_blob
        or not invoice.xml_blob
    ):
        if invoice.is_self_billed:
            raise ValueError("Für die Gutschrift fehlen die erfolgreich geprüften Belegdateien.")
        raise ValueError(
            "Die Ausgangsrechnung muss vor der Freigabe mit dem Rechnungsgenerator erstellt und erfolgreich geprüft werden."
        )
    if email:
        if not (invoice.customer_email or '').strip():
            raise ValueError("Keine E-Mail-Adresse für den Empfänger hinterlegt. Ohne Adresse kann die Rechnung nicht per E-Mail versendet werden.")
        try:
            validate_email(invoice.customer_email, check_deliverability=False, allow_smtputf8=False)
        except EmailNotValidError:
            raise ValueError("Die hinterlegte E-Mail-Adresse des Empfängers ist ungültig.") from None
    content = (
        invoice.file_blob if invoice.document_format == "zugferd" else invoice.xml_blob
    )
    if hashlib.sha256(content).hexdigest() != report.get("input_sha256"):
        raise ValueError(
            "Das gespeicherte Dokument stimmt nicht mit dem Prüfbericht überein."
        )
    # Verify both files, including the unvalidated visual companion of XRechnung.
    for key, blob in [
        ("pdf_sha256", invoice.file_blob),
        ("xml_sha256", invoice.xml_blob),
    ]:
        if hashlib.sha256(blob).hexdigest() != invoice.document_data.get(
            "_artifacts", {}
        ).get(key):
            raise ValueError("Die gespeicherten Rechnungsdateien wurden geändert.")
