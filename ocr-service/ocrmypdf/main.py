"""Private, network-isolated document service. Backend enforces user access."""
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from typing import Literal
from pydantic import BaseModel
from core.invoice_document import InvoiceDocument
from core.letterhead_schema import LetterheadPayload

from core.document_jobs import DocumentError, MAX_INPUT, run_job
from core.request_limits import RequestLimits
from ocrmypdf.llm import analyze

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(RequestLimits, upload_paths=r"^/(?:ocr/?|extract|letterhead/import)$", json_limit=9*1024*1024,
                   upload_limit=MAX_INPUT + 1024 * 1024, concurrency=1, timeout=20)
ERRORS = {
    "DOCUMENT_TIMEOUT": (504, "Zeitlimit bei der Dokumentverarbeitung überschritten."),
    "DOCUMENT_SIZE": (413, "Die Datei ist leer oder zu groß (maximal 10 MiB)."),
    "DOCUMENT_PAGES": (422, "Es werden höchstens 50 PDF-Seiten pro Dokument unterstützt."),
    "DOCUMENT_DIMENSIONS": (422, "Die PDF-Seitengröße überschreitet das zulässige Format."),
    "DOCUMENT_TEXT_LIMIT": (422, "Der extrahierte Text überschreitet die zulässige Größe."),
    "DOCUMENT_ENCRYPTED": (422, "Passwortgeschützte PDF-Dateien werden nicht unterstützt."),
    "DOCUMENT_ATTACHMENTS": (422, "Die PDF-Datei enthält zu viele Anhänge."),
    "DOCUMENT_AMBIGUOUS_XML": (422, "Die PDF-Datei enthält mehrere unterschiedliche Rechnungs-XML-Dateien. Bitte einzeln prüfen."),
    "DOCUMENT_XML_LIMIT": (422, "Die Rechnungs-XML überschreitet die zulässige Größe oder Komplexität."),
    "DOCUMENT_RESOURCE_LIMIT": (422, "Das Dokument überschreitet die Verarbeitungsgrenzen."),
    "DOCUMENT_INVALID": (400, "Das Dokument ist beschädigt oder enthält nicht erlaubte Inhalte."),
    "DOCUMENT_FONT_UNSUPPORTED": (422, "Einige Zeichen können mit der verfügbaren Rechnungsschrift nicht dargestellt werden."),
}


def process(file, mode):
    try:
        data = file.file.read(MAX_INPUT + 1)
        result = run_job(data, mode=mode, timeout=120 if "ocr" in mode else 25)
        if mode in {"pdf", "xml"} and result.get("metadaten") is not None:
            report = run_job(data, mode="validate", timeout=75)
            result["pruefbericht"] = report
            status = report.get("status")
            result["validierungs_status"] = status if status in {"gueltig", "ungueltig"} else "nicht_geprueft"
            result["nachricht"] = {
                "gueltig": "Rechnungsdaten ausgelesen; die unterstützten Konformitätsprüfungen sind erfolgreich.",
                "ungueltig": "Rechnungsdaten ausgelesen; die Konformitätsprüfung meldet Fehler.",
            }.get(status, "Rechnungsdaten ausgelesen; die Konformitätsprüfung ist nicht abgeschlossen.")
        return result
    except DocumentError as exc:
        status, message = ERRORS.get(exc.code, (422, "Das Dokument konnte nicht verarbeitet werden."))
        raise HTTPException(status, {"code": exc.code, "message": message}) from None
    finally:
        file.file.close()


@app.post("/extract")
def extract(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".pdf", ".xml"}:
        raise HTTPException(400, "Nur PDF und XML werden unterstützt.")
    return process(file, suffix[1:])


class GenerationRequest(BaseModel):
    format: Literal["xrechnung", "zugferd"]
    document: InvoiceDocument
    letterhead: LetterheadPayload | None = None


@app.post("/generate")
def generate(request: GenerationRequest):
    try:
        return run_job(request.model_dump_json().encode(), mode="generate", timeout=120)
    except DocumentError as exc:
        status, message = ERRORS.get(exc.code, (422, "Die Rechnung konnte nicht erzeugt werden."))
        raise HTTPException(status, {"code": exc.code, "message": message}) from None


@app.post("/ocr/")
def ocr_invoice(file: UploadFile = File(...), force_ocr: bool = False):
    if Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(400, "Nur PDF wird unterstützt.")
    result = process(file, "force_ocr" if force_ocr else "ocr")
    result.update(analyze(result["text"]) if result["text"] else {"llm_status": "skipped_no_text"})
    return result


@app.get("/")
def health():
    return {"status": "ok", "ocr_service_status": "online"}


@app.post('/letterhead/import')
def letterhead_import(file: UploadFile = File(...)):
    return process(file, 'letterhead_import')

@app.post('/letterhead/preview')
def letterhead_preview(request: GenerationRequest):
    try:
        return run_job(request.model_dump_json().encode(), mode='letterhead_preview', timeout=30)
    except DocumentError as exc:
        status, message = ERRORS.get(exc.code, (422, 'Die Briefpapier-Vorschau konnte nicht erzeugt werden.'))
        raise HTTPException(status, {'code':exc.code, 'message':message}) from None
