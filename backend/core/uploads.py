"""Bounded reads and explicit document validation shared by upload endpoints."""
from pathlib import Path
from fastapi import HTTPException, UploadFile
from lxml import etree
from core.config import settings


def parse_invoice_xml(data: bytes):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True,
                             recover=False, huge_tree=False, remove_blank_text=True)
    root = etree.fromstring(data, parser=parser)
    if root.getroottree().docinfo.doctype or any(isinstance(x, etree._Entity) for x in root.iter()):
        raise ValueError('DTD und XML-Entities sind nicht erlaubt.')
    return root


async def read_document(file: UploadFile, allowed_extensions: set[str]) -> bytes:
    extension = Path(file.filename or '').suffix.lower()
    if extension not in allowed_extensions:
        raise HTTPException(400, 'Nicht unterstütztes Dateiformat.')
    data = await file.read(settings.MAX_UPLOAD_SIZE + 1)
    if len(data) > settings.MAX_UPLOAD_SIZE:
        raise HTTPException(413, 'Maximale Dateigröße überschritten.')
    if not data:
        raise HTTPException(400, 'Die Datei ist leer.')
    signatures = {'.pdf': b'%PDF-', '.png': b'\x89PNG\r\n\x1a\n',
                  '.jpg': b'\xff\xd8\xff', '.jpeg': b'\xff\xd8\xff'}
    if extension in signatures and not data.startswith(signatures[extension]):
        raise HTTPException(400, 'Dateiinhalt entspricht nicht dem angegebenen Format.')
    if extension == '.xml':
        try:
            parse_invoice_xml(data)
        except (ValueError, etree.XMLSyntaxError):
            raise HTTPException(400, 'Ungültiges oder nicht erlaubtes XML.')
    return data
