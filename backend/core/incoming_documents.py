"""Bind financial intake to the exact original and its server-side report."""
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from pathlib import PurePath

from fastapi import HTTPException
from pydantic import ValidationError

from core.document_client import process_document
from core.invoice_discounts import resolve_manual_terms, with_discounts
from schema.e_invoice import DokumentPruefbericht, ERechnungVerarbeitungAntwort
from schema.invoice import InvoiceCreate
from core.audit import serializable
from core.payment_detection import direct_debit_hint


FIELD_MAP = {
    "rechnungsnummer": "invoice_number", "rechnungsdatum": "invoice_date",
    "faelligkeitsdatum": "due_date", "gesamtbetrag_brutto": "amount",
    "gesamtbetrag_netto": "total_net_amount", "gesamt_umsatzsteuerbetrag": "total_tax_amount",
    "zahlbetrag": "payment_amount", "waehrung": "currency", "iban": "iban", "bic": "bic",
    "bankname": "bank_name", "kontoname": "account_name", "ust_idnr": "vat_id",
    "steuernummer": "tax_number", "leistung_beginn": "service_period_start",
    "leistung_ende": "service_period_end", "zahlungsbedingung_text": "payment_terms",
    "skonto_prozent": "discount_percentage", "skonto_tage": "discount_days",
}
for german, english in [("lieferant", "supplier"), ("kunde", "customer")]:
    for left, right in [("name", "name"), ("adresse", "address"), ("plz", "zip_code"),
                        ("ort", "city"), ("land", "country"), ("email", "email")]:
        FIELD_MAP[f"{german}_{left}"] = f"{english}_{right}"

def same_source_value(key, current, source):
    if current in (None, '') and source in (None, ''):
        return True
    if current is None or source is None:
        return False
    if key in {'amount', 'payment_amount', 'total_net_amount', 'total_tax_amount', 'discount_percentage'}:
        return Decimal(str(current)) == Decimal(str(source))
    if key.endswith('_date') or key in {'service_period_start', 'service_period_end'}:
        return str(serializable(current))[:10] == str(source)[:10]
    if key == 'iban':
        return ''.join(str(current).split()).upper() == ''.join(str(source).split()).upper()
    return str(current) == str(source)


def safe_filename(value, suffix):
    name = PurePath((value or "").replace("\\", "/")).name
    name = "".join(c for c in name if ord(c) >= 32 and ord(c) != 127)[:230].strip()
    return name if name.lower().endswith(suffix) else "Rechnungsoriginal" + suffix


def suggested_fields(metadata):
    values = {target: metadata[source] for source, target in FIELD_MAP.items() if metadata.get(source) is not None}
    if metadata.get('dokumenttyp') == '389':
        # Self-billing: the buyer issues the document for our own services.
        for key in ('name', 'address', 'zip_code', 'city', 'country', 'email'):
            supplier, customer = 'supplier_' + key, 'customer_' + key
            values[supplier], values[customer] = values.get(customer), values.get(supplier)
        values.pop('tax_number', None)
        values['vat_id'] = metadata.get('kunde_ust_idnr')
    return {k: v for k, v in values.items() if v is not None}


@dataclass
class IncomingDocument:
    original: bytes
    filename: str
    suffix: str
    xml: bytes | None
    metadata: dict
    report: dict
    kind: str | None
    pdf_hints: dict | None = None

    @property
    def structured(self):
        return self.report["status"] == "gueltig" and not self.report.get("partial_profile")

    def suggested(self):
        return suggested_fields(self.metadata)

    @property
    def plain_pdf(self):
        return self.suffix == '.pdf' and self.xml is None and not self.metadata and not self.structured

    def preview(self):
        from core.duplicate_lines import line_keys
        return {"filename": self.filename, "pruefbericht": self.report, "plain_pdf": self.plain_pdf,
                "line_keys": line_keys(self.metadata),
                "original_hashes": sorted({hashlib.sha256(blob).hexdigest() for blob in (self.original, self.xml) if blob}),
                "suggested": self.suggested() or self.pdf_hints or {}, "structured": self.structured,
                "pdf_hints": self.pdf_hints,
                "direct_debit_hint": direct_debit_hint(self.metadata),
                "document_type": self.metadata.get("dokumenttyp"),
                "metadata": with_discounts(self.metadata),
                "format": self.kind}

    def persistence(self, review_reason, record=None):
        digest = hashlib.sha256(self.original).hexdigest()
        corrections = {key: {'original': serializable(source), 'value': serializable(getattr(record, key))}
                       for key, source in self.suggested().items()
                       if record is not None and not same_source_value(key, getattr(record, key), source)}
        return {
            "file_blob": self.original if self.suffix == ".pdf" else None,
            "xml_blob": self.xml,
            "document_fields": {
                "document_format": "incoming",
                "document_data": {
                    "_kind": "incoming", "metadata": self.metadata,
                    "review_reason": review_reason,
                    "corrections": corrections,
                    "_artifacts": {
                        "pdf_sha256": digest if self.suffix == ".pdf" else None,
                        "xml_sha256": hashlib.sha256(self.xml).hexdigest() if self.xml else None,
                    },
                },
                "validation_report": self.report,
                "file_name": self.filename if self.suffix == ".pdf" else None,
                "file_media_type": "application/pdf" if self.suffix == ".pdf" else None,
                "xml_name": (self.filename if self.suffix == ".xml" else
                             PurePath(self.filename).stem + ".xml") if self.xml else None,
            },
        }

    def reviewed_submission(self, value):
        """Apply the same reviewed PDF terms on upload, edit and inbox conversion."""
        record = self.record(value.invoice, value.review_reason, supplier_credit=value.is_supplier_credit)
        files = self.persistence(value.review_reason, record)
        fields = files['document_fields']
        fields['is_supplier_credit'] = value.is_supplier_credit
        if self.plain_pdf:
            record.discount_percentage = record.discount_days = None
        if value.manual_discount is not None:
            if not self.plain_pdf or value.is_supplier_credit:
                raise HTTPException(422, 'Manuelles Skonto ist nur für PDF-Rechnungen ohne Rechnungs-XML möglich.')
            tiers = resolve_manual_terms(value.manual_discount, record)
            if len(tiers) == 1:
                record.discount_percentage = Decimal(tiers[0]['percent'])
                record.discount_days = tiers[0]['days']
            fields['document_data']['manual_discount'] = tiers[0] if len(tiers) == 1 else tiers
        return record, files

    def record(self, submitted, review_reason, *, supplier_credit=False):
        if submitted.is_outgoing:
            raise HTTPException(422, "Nur Eingangsrechnungen sind hier zulässig.")
        from core.incoming_cancellation import is_correction, references
        from core.mailbox_cases import money
        code = self.metadata.get('dokumenttyp')
        if supplier_credit:
            if references(self.metadata) or (self.metadata and code not in {'381', '389'}):
                raise HTTPException(422, 'Als eigenständige Gutschrift sind nur Belege ohne Rechnungsbezug zulässig.')
            if self.metadata and (money(self.metadata.get('gesamtbetrag_brutto')) or 0) <= 0:
                raise HTTPException(422, 'Eine eigenständige Gutschrift benötigt einen positiven Originalbetrag.')
        elif code == '389':
            raise HTTPException(422, 'Bitte diese Gutschrift als Lieferantengutschrift erfassen.')
        elif is_correction(self.metadata):
            raise HTTPException(422, "Bitte diesen Storno- oder Korrekturbeleg dem Originalvorgang zuordnen. Er darf nicht als neue Ausgabe erfasst werden.")
        if not self.structured and len((review_reason or "").strip()) < 10:
            raise HTTPException(422, "Ohne vollständige E-Rechnungsprüfung bitte die manuelle Prüfung und ihre Grundlage beschreiben.")
        values = submitted.model_dump()
        if self.structured:
            for key, source in self.suggested().items():
                # Explicit corrections (including clearing an optional field)
                # override extraction. Missing fields still inherit the source.
                if key not in submitted.model_fields_set:
                    values[key] = source
            # Preserve complete source positions as exact metadata. Do not
            # invent per-line VAT amounts from header-level tax rounding.
            values["items"] = []
        values["extraction_source"] = "incoming_validated" if self.structured else "incoming_reviewed"
        try:
            record = InvoiceCreate.model_validate(values)
            if supplier_credit:
                if not (record.supplier_name or '').strip() or record.amount <= 0 or record.payment_method != 'transfer':
                    raise HTTPException(422, 'Bitte Aussteller und positiven Gutschriftsbetrag angeben. Lastschrift ist nicht möglich.')
                if record.payment_amount is not None and record.payment_amount != record.amount:
                    raise HTTPException(422, 'Der Zahlbetrag muss dem Gutschriftsbetrag entsprechen. Teilzahlungen erfasst die Kasse beim Eingang.')
            from models.invoice import Invoice
            for column in Invoice.__table__.columns:
                length = getattr(column.type, "length", None)
                value = getattr(record, column.name, None)
                if length and isinstance(value, str) and len(value) > length:
                    from core.incoming_policy import field_error
                    from processes.fields import FIXED_FIELDS, OPTIONAL_FIELDS
                    label = {**FIXED_FIELDS, **OPTIONAL_FIELDS}.get(column.name, 'Diese Angabe')
                    field_error({column.name: f'{label} darf höchstens {length} Zeichen enthalten.'})
            return record
        except ValidationError as exc:
            from core.incoming_policy import submission_errors
            submission_errors(exc)
        except ValueError:
            raise HTTPException(422, "Die Rechnungsdaten überschreiten die unterstützten Feld- oder Betragsgrenzen.") from None


async def check_incoming(data, filename):
    suffix = PurePath(filename.lower()).suffix
    if suffix not in {".pdf", ".xml"}:
        raise HTTPException(422, "Bitte das Rechnungsoriginal als PDF oder XML auswählen.")
    result = await process_document(data, suffix=suffix)
    try:
        ERechnungVerarbeitungAntwort.model_validate({**result, "original_dateiname": filename})
        metadata = result.get("metadaten") or {}
        if not metadata and suffix == ".xml":
            raise HTTPException(422, "Keine unterstützte Rechnungs-XML erkannt.")
        if result.get("pruefbericht"):
            report = DokumentPruefbericht.model_validate(result["pruefbericht"]).model_dump(mode="json")
            if report["input_sha256"] != hashlib.sha256(data).hexdigest():
                raise ValueError()
            if report["status"] == "fehler":
                raise HTTPException(503, "Die technische Dokumentprüfung ist fehlgeschlagen. Bitte erneut versuchen.")
        else:
            if metadata:
                raise ValueError()
            report = DokumentPruefbericht(
                status="nicht_unterstuetzt", input_sha256=hashlib.sha256(data).hexdigest(),
                checked_at=datetime.now(timezone.utc).isoformat(),
                issues=[{"severity": "information", "code": "PDF_WITHOUT_INVOICE_XML",
                         "message": "PDF ohne eingebettete Rechnungs-XML. Die Rechnungsangaben müssen manuell geprüft werden."}],
            ).model_dump(mode="json")
        xml = base64.b64decode(result["_xml_base64"], validate=True) if metadata else None
        if xml is not None and (
            len(xml) > 5 * 1024 * 1024 or not xml
            or hashlib.sha256(xml).hexdigest() != result.get("xml_sha256")
            or (suffix == ".xml" and xml != data)
        ):
            raise ValueError()
        embedded_report = report.get('embedded_xml_report')
        if embedded_report and (
            suffix != '.pdf' or not xml or report['scope'] != 'hybrid_pdf'
            or report['pdfa_valid'] is not False or report['status'] == 'gueltig'
            or not report['validator_manifest_sha256'] or not report['report_sha256']
            or embedded_report['scope'] != 'xml' or embedded_report.get('embedded_xml_report')
            or embedded_report['input_sha256'] != hashlib.sha256(xml).hexdigest()
            or embedded_report['validator_manifest_sha256'] != report['validator_manifest_sha256']
            or not embedded_report['report_sha256']
            or report['xml_valid'] != (embedded_report['status'] == 'gueltig' and embedded_report['xml_valid'] is True)
        ):
            raise ValueError()
        if report["status"] == "gueltig" and (
            not metadata or not xml
            or not report["report_sha256"] or not report["validator_manifest_sha256"]
            or report["scope"] != ("xml" if suffix == ".xml" else "hybrid_pdf")
            or not report["xml_valid"]
            or (suffix == ".pdf" and not report["pdfa_valid"])
        ):
            raise ValueError()
        return IncomingDocument(data, safe_filename(filename, suffix), suffix, xml, metadata, report,
                                result.get("erkannter_typ"), result.get('pdf_hints') if suffix == '.pdf' and not xml else None)
    except (ValidationError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Ungültige Antwort der Dokumentverarbeitung.") from None


def require_intact_incoming(invoice):
    from core.self_billing import requires_delivery
    if requires_delivery(invoice):
        from core.generated_invoices import require_validated_outgoing
        require_validated_outgoing(invoice)
        return
    if invoice.document_format != "incoming":
        return
    artifacts = (invoice.document_data or {}).get("_artifacts", {})
    for key, content in [("pdf_sha256", invoice.file_blob), ("xml_sha256", invoice.xml_blob)]:
        expected = artifacts.get(key)
        if (hashlib.sha256(content).hexdigest() if content else None) != expected:
            raise ValueError("Das gespeicherte Rechnungsoriginal wurde verändert. Freigabe gesperrt.")
    original = invoice.file_blob or invoice.xml_blob
    if not original or hashlib.sha256(original).hexdigest() != (invoice.validation_report or {}).get("input_sha256"):
        raise ValueError("Der Prüfbericht gehört nicht zum gespeicherten Original. Freigabe gesperrt.")
