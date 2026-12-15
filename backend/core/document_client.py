"""Bounded private-service calls; never parse PDF streams in the API process."""
import asyncio
import json

import httpx
from fastapi import HTTPException

from core.config import settings

MESSAGES = {
    "LETTERHEAD_PAGES": "Briefpapier muss eine oder zwei Seiten enthalten (erste Seite und Folgeseite).",
    "LETTERHEAD_FORMAT": "Bitte A4-Seiten im Hochformat ohne Drehung oder Beschnitt hochladen.",
    "LETTERHEAD_OVERFLOW": "Ein Platzhalterfeld ist zu klein für seinen Inhalt. Bitte vergrößern oder die Schrift verkleinern.",
    "DOCUMENT_TIMEOUT": "Zeitlimit bei der Dokumentverarbeitung überschritten.",
    "DOCUMENT_SIZE": "Die Datei ist leer oder zu groß (maximal 10 MiB).",
    "DOCUMENT_PAGES": "Es werden höchstens 50 PDF-Seiten pro Dokument unterstützt.",
    "DOCUMENT_DIMENSIONS": "Die PDF-Seitengröße überschreitet das zulässige Format.",
    "DOCUMENT_TEXT_LIMIT": "Der extrahierte Text überschreitet die zulässige Größe.",
    "DOCUMENT_ENCRYPTED": "Passwortgeschützte PDF-Dateien werden nicht unterstützt.",
    "DOCUMENT_ATTACHMENTS": "Die PDF-Datei enthält zu viele Anhänge.",
    "DOCUMENT_AMBIGUOUS_XML": "Die PDF-Datei enthält mehrere unterschiedliche Rechnungs-XML-Dateien. Bitte einzeln prüfen.",
    "DOCUMENT_XML_LIMIT": "Die Rechnungs-XML überschreitet die zulässige Größe oder Komplexität.",
    "DOCUMENT_RESOURCE_LIMIT": "Das Dokument überschreitet die Verarbeitungsgrenzen.",
    "DOCUMENT_INVALID": "Das Dokument ist beschädigt oder enthält nicht erlaubte Inhalte.",
    "DOCUMENT_FONT_UNSUPPORTED": "Einige Zeichen können mit der verfügbaren Rechnungsschrift nicht dargestellt werden.",
    "DOCUMENT_PROCESSING_FAILED": "Das Dokument konnte nicht verarbeitet werden.",
}


async def process_document(data, *, suffix, ocr=False, force_ocr=False):
    timeout = 190 if ocr else 110
    path = "/ocr/" if ocr else "/extract"
    return await document_request(path, timeout=timeout,
        params={"force_ocr": str(force_ocr).lower()} if ocr else {},
        files={"file": ("invoice" + suffix, data,
                        "application/pdf" if suffix == ".pdf" else "application/xml")})


async def generate_invoice_document(document, format_, letterhead=None):
    return await document_request("/generate", timeout=135,
                                  json={"format": format_, "document": document.model_dump(mode="json"), "letterhead": letterhead})


async def document_request(path, *, timeout, service_url=None, **payload):
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=3), trust_env=False,
                                         follow_redirects=False) as client:
                async with client.stream("POST", (service_url or settings.OCR_SERVICE_URL).rstrip("/") + path,
                                         headers={"Accept-Encoding": "identity"}, **payload) as response:
                    body = bytearray()
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise HTTPException(502, "Ungültige Antwort der Dokumentverarbeitung.")
                    async for chunk in response.aiter_raw():
                        body.extend(chunk)
                        if len(body) > 9 * 1024 * 1024:
                            raise HTTPException(502, "Die Antwort der Dokumentverarbeitung ist zu groß.")
                    if response.status_code == 503:
                        raise HTTPException(503, "Die Dokumentverarbeitung ist ausgelastet. Bitte erneut versuchen.",
                                            headers={"Retry-After": "2"})
                    parsed = json.loads(body)
                    if not isinstance(parsed, dict):
                        raise ValueError()
                    if response.status_code in {400, 413, 422, 504}:
                        detail = parsed.get("detail")
                        code = detail.get("code") if isinstance(detail, dict) else None
                        raise HTTPException(response.status_code, MESSAGES.get(code, "Das Dokument konnte nicht verarbeitet werden."))
                    response.raise_for_status()
                    return parsed
    except (httpx.TimeoutException, TimeoutError):
        raise HTTPException(504, "Zeitlimit bei der Dokumentverarbeitung überschritten.") from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Dokumentverarbeitung derzeit nicht verfügbar.") from None
