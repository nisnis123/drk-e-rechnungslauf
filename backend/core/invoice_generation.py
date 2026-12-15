"""Generate and independently validate in a single isolated, bounded job."""

import base64
import hashlib
import json
from pathlib import Path

from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl, cii
from core.invoice_pdf import invoice_pdf, factur_x_pdf
from core.document_jobs import DocumentError
from core.document_validation import validate_document


def generate_document(data):
    request = json.loads(data)
    if (
        not isinstance(request, dict)
        or (set(request) - {"format", "document", "letterhead"}) or not {"format", "document"} <= set(request)
        or request["format"] not in {"xrechnung", "zugferd"}
    ):
        raise DocumentError("DOCUMENT_INVALID")
    doc = InvoiceDocument.model_validate(request["document"])
    format_ = request["format"]
    xml = ubl(doc) if format_ == "xrechnung" else cii(doc)
    xml_report = validate_document(xml)
    if xml_report["status"] != "gueltig" or xml_report.get("partial_profile"):
        return {"generated": False, "pruefbericht": xml_report}
    # Avoid stale validator output or invoice files being mistaken for the final
    # hybrid report. The per-job directory is private and all names are fixed.
    for name in ["invoice.xml", "invoice-report.xml", "validator.stdout"]:
        Path(name).unlink(missing_ok=True)
    pdf = invoice_pdf(doc, request.get("letterhead")) if format_ == "xrechnung" else factur_x_pdf(doc, xml, request.get("letterhead"))
    if len(pdf) > 2 * 1024 * 1024 or len(xml) > 512 * 1024:
        raise DocumentError("DOCUMENT_SIZE")
    report = validate_document(pdf) if format_ == "zugferd" else xml_report
    if report["status"] != "gueltig" or report.get("partial_profile"):
        return {"generated": False, "pruefbericht": report}
    return {
        "generated": True,
        "format": format_,
        "xml_base64": base64.b64encode(xml).decode(),
        "pdf_base64": base64.b64encode(pdf).decode(),
        "pruefbericht": report,
        "xml_sha256": hashlib.sha256(xml).hexdigest(),
        "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
        "totals": {
            k: format(v, ".2f")
            for k, v in {
                "net": doc.net,
                "tax": doc.tax,
                "gross": doc.gross,
                "payable": doc.payable,
            }.items()
        },
    }
