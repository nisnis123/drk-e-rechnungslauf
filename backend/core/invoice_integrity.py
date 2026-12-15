"""Invoice mutations share one transaction and one locked parent record."""
import re
from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.invoice_ids import InvoiceId
from models.invoice import Invoice, InvoiceStatus
from models.workflows import Workflows


def lock_invoice(db: Session, invoice_id: InvoiceId) -> Invoice:
    # populate_existing is essential if an authorization dependency loaded the
    # invoice before this locking read (especially with MySQL REPEATABLE READ).
    invoice = (db.query(Invoice).filter_by(id=invoice_id)
               .populate_existing().with_for_update().first())
    if invoice is None:
        raise HTTPException(404, "Rechnung nicht gefunden.")
    return invoice


def require_editable(db: Session, invoice: Invoice, *, generated=False) -> None:
    from core.self_billing import requires_delivery
    if requires_delivery(invoice):
        raise HTTPException(409, "Die bei der Einreichung geprüfte Gutschrift bleibt als Beleg erhalten.")
    from core.invoice_balance import has_partial_credit
    started = db.query(Workflows).filter_by(
        invoice_id=invoice.id, completed=True
    ).first()
    if (started or invoice.cash_paid_amount is not None or has_partial_credit(db, invoice)
            or any(a.approved_by is not None for a in invoice.budget_allocations) or invoice.is_archived
            or invoice.status in {InvoiceStatus.PAID, InvoiceStatus.REJECTED,
                                  InvoiceStatus.ARCHIVED}):
        raise HTTPException(
            409,
            "Die Freigabe wurde bereits begonnen oder der Beleg abgeschlossen. "
            "Rechnungsdaten, Positionen und Belege können nicht mehr geändert werden. "
            "Eine Korrektur benötigt einen neuen Beleg.",
        )
    if invoice.document_data and not generated:
        if invoice.document_format == "incoming":
            raise HTTPException(409, "Dieser Eingangsbeleg wird über die gemeinsame Original- und Datenprüfung bearbeitet.")
        raise HTTPException(409, "Diese E-Rechnung muss zusammen mit ihren Dokumenten über „Rechnung überarbeiten“ geändert und erneut geprüft werden.")


def require_open(invoice: Invoice) -> None:
    if invoice.is_archived or invoice.status in {
        InvoiceStatus.PAID, InvoiceStatus.REJECTED, InvoiceStatus.ARCHIVED,
        InvoiceStatus.OUT_PROCESS_CLOSED,
    }:
        raise HTTPException(409, "Rechnung ist bereits abgeschlossen.")


def check_revision(invoice: Invoice, value: str | None) -> None:
    if value is None:
        raise HTTPException(428, "Die geladene Belegversion muss mit If-Match angegeben werden.")
    match = re.fullmatch(r'(?:"([1-9][0-9]*)"|([1-9][0-9]*))', value)
    if match is None or int(match[1] or match[2]) != invoice.version:
        raise HTTPException(409, "Die Rechnung wurde inzwischen geändert. Bitte neu laden und Änderungen prüfen.")
