from fastapi import APIRouter, Depends, File, UploadFile

from core.local_ai import extract, configuration, extraction_available
from core.browser_sessions import get_configuration
from database import get_db
from sqlalchemy.orm import Session
from core.document_client import process_document
from core.security import require_permission
from core.uploads import read_document

router = APIRouter(prefix="/ocr", tags=["OCR"], dependencies=[Depends(require_permission("invoice.write"))])


@router.get("/availability")
async def availability(db: Session = Depends(get_db)):
    ai = configuration(get_configuration(db))
    db.rollback()  # Release the session's database connection before the network call.
    available = await extraction_available(ai)
    return {"available": available and configuration(get_configuration(db)) == ai}


@router.post("/")
async def process_ocr(file: UploadFile = File(...), force_ocr: bool = False, db: Session = Depends(get_db)):
    try:
        content = await read_document(file, {".pdf"})
        result = await process_document(content, suffix=".pdf", ocr=True, force_ocr=force_ocr)
        config = get_configuration(db)
        snapshot = configuration(config).revision
        ai_result = await extract(result.get("text", ""), config)
        db.rollback()
        if configuration(get_configuration(db)).revision != snapshot:
            ai_result = {"llm_status": "disabled"}
        result.update(ai_result)
        return {**result, "filename": file.filename}
    finally:
        await file.close()
