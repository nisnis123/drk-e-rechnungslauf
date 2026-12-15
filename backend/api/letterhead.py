"""Issuer managers edit a draft, inspect a preview, then publish atomically."""
import base64
import hashlib
from datetime import date, timedelta
from typing import Literal
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import Field, StrictBool
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from core.document_client import document_request
from core.financial_access import locked_financial_context
from core.letterhead_schema import Layout, StrictModel, default_layout, PLACEHOLDERS
from core.provisioning import security_event
from core.security import require_permission
from core.invoice_document import InvoiceDocument
from database import get_db
from models.letterhead import InvoiceLetterhead

router=APIRouter(prefix='/admin/letterhead',tags=['PDF-Briefpapier'],dependencies=[Depends(require_permission('issuer.manage'))])

class Draft(StrictModel):
    revision: int=Field(ge=1)
    name: str=Field(min_length=1,max_length=100)
    layout: Layout

class Revision(StrictModel):
    revision: int=Field(ge=1)

class Publication(Revision):
    enabled: StrictBool


def state(row):
    return {'revision':row.revision if row else 1,'name':row.name if row else 'DRK-Briefpapier',
            'layout':Layout.model_validate(row.layout).model_dump() if row else default_layout().model_dump(),
            'first_image':bool(row and row.first_image),'following_image':bool(row and row.following_image),
            'preview_revision':row.preview_revision if row else None,
            'active':row.active if row else None,'placeholders':PLACEHOLDERS}


def locked(db,request,revision):
    config,_,actor=locked_financial_context(db,request,'issuer.manage')
    row=db.query(InvoiceLetterhead).filter_by(id=1).populate_existing().with_for_update().first()
    if row is None:
        row=InvoiceLetterhead(id=1,revision=1,name='DRK-Briefpapier',layout=default_layout().model_dump())
        db.add(row)
    if row.revision!=revision: raise HTTPException(409,'Das Briefpapier wurde inzwischen geändert. Bitte neu laden.')
    return config,row,actor


def payload(row,active=False):
    if not row or active and not row.active: return None
    encode=lambda data:base64.b64encode(bytes(data)).decode() if data else None
    return {'layout':row.active['layout'] if active else row.layout,
            'first_image':encode(row.active_first_image if active else row.first_image),
            'following_image':encode(row.active_following_image if active else row.following_image)}


def active_letterhead(db):
    row=db.get(InvoiceLetterhead,1)
    if not row or not row.active: return None
    return {'payload':payload(row,True),'provenance':{key:row.active[key] for key in ('revision','name','source_hash')}}


@router.get('')
def read(db:Session=Depends(get_db)):
    return state(db.get(InvoiceLetterhead,1))


@router.get('/image/{page}')
def source_image(page:Literal['first','following'],revision:int=Query(...,ge=1),db:Session=Depends(get_db)):
    row=db.get(InvoiceLetterhead,1)
    if not row or row.revision!=revision: raise HTTPException(404,'Diese Vorschau ist nicht mehr aktuell.')
    content=getattr(row,page+'_image')
    if not content: raise HTTPException(404,'Kein Hintergrund auf dieser Seite.')
    return Response(bytes(content),media_type='image/png',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


@router.put('')
def save(value:Draft,request:Request,db:Session=Depends(get_db)):
    _,row,actor=locked(db,request,value.revision)
    row.name=value.name.strip()
    if not row.name: raise HTTPException(422,'Bitte einen Namen für das Briefpapier eingeben.')
    row.layout=value.layout.model_dump()
    row.revision+=1
    row.preview_revision=None
    security_event(db,'letterhead.draft_saved',actor_id=actor,details={'revision':row.revision,'name':row.name,'layout':row.layout})
    db.commit()
    return state(row)


def check_upload(request,db,revision):
    locked(db,request,revision)
    db.rollback()


def store_upload(request,db,revision,result,digest):
    _,row,actor=locked(db,request,revision)
    try:
        pages=result['pages']
        if not isinstance(pages,list) or not 1<=len(pages)<=2: raise ValueError()
        images=[base64.b64decode(p,validate=True) for p in pages]
        if any(not p.startswith(b'\x89PNG\r\n\x1a\n') or len(p)>2*1024*1024 for p in images): raise ValueError()
    except (ValueError,KeyError,TypeError): raise HTTPException(502,'Ungültige Antwort der Briefpapier-Verarbeitung.') from None
    row.first_image=images[0]
    row.following_image=images[1] if len(images)>1 else None
    row.source_hash=digest
    row.revision+=1
    row.preview_revision=None
    security_event(db,'letterhead.source_uploaded',actor_id=actor,details={'revision':row.revision,'sha256':digest,'pages':len(images)})
    db.commit()
    return state(row)


@router.post('/source')
async def upload(request:Request,revision:int=Query(...,ge=1),file:UploadFile=File(...),db:Session=Depends(get_db)):
    await run_in_threadpool(check_upload,request,db,revision)
    try:
        data=await file.read(10*1024*1024+1)
        if not data or len(data)>10*1024*1024: raise HTTPException(413,'Bitte eine PDF-Datei bis 10 MiB auswählen.')
        if not data.startswith(b'%PDF-'): raise HTTPException(422,'Bitte eine PDF-Datei auswählen.')
        result=await document_request('/letterhead/import',timeout=35,files={'file':('letterhead.pdf',data,'application/pdf')})
    finally:
        await file.close()
    return await run_in_threadpool(store_upload,request,db,revision,result,hashlib.sha256(data).hexdigest())


@router.delete('/source')
def clear_source(request:Request,revision:int=Query(...,ge=1),db:Session=Depends(get_db)):
    _,row,actor=locked(db,request,revision)
    row.first_image=row.following_image=row.source_hash=None
    row.preview_revision=None
    row.revision+=1
    security_event(db,'letterhead.source_removed',actor_id=actor,details={'revision':row.revision})
    db.commit()
    return state(row)


def sample_document(profile):
    today=date.today()
    values=dict(lieferant_name='Musterverein e.V.',lieferant_adresse='Musterstraße 1',lieferant_plz='12345',lieferant_ort='Musterstadt',lieferant_land='DE',
                lieferant_id='MUSTER-VEREIN',lieferant_email='rechnung@example.org',lieferant_kontakt_name='Rechnungsstelle',lieferant_telefon='+49 30 23125 000',steuernummer='000/000/00000')
    if profile: values.update(profile)
    return InvoiceDocument(**values,waehrung='EUR',rechnungsnummer='VORSCHAU-2026-B1-10-0001',rechnungsdatum=today,faelligkeitsdatum=today+timedelta(days=30),
        kunde_name='Musterempfänger GmbH',kunde_adresse='Beispielweg 2',kunde_plz='54321',kunde_ort='Beispielstadt',kunde_land='DE',kunde_email='beispiel@example.org',
        betreff='MUSTERRECHNUNG – Layoutprüfung, keine Zahlungsaufforderung',zahlungsart='58' if values.get('iban') else '10',zahlungsbedingung_text='Bitte überweisen Sie den Rechnungsbetrag innerhalb von 30 Tagen.',
        posten=[dict(positionsnummer=str(i),beschreibung='Beispielleistung zur Prüfung von Tabellen und Seitenumbrüchen. Organisation und Durchführung eines Sanitätsdienstes.',menge='2',einheit='HUR',einzelpreis_netto='25',umsatzsteuersatz='0',steuerkategorie='E',steuerbefreiungsgrund='Beispiel einer steuerbefreiten Leistung') for i in range(1,17)])


def prepare_preview(request,db,revision):
    config,row,_=locked(db,request,revision)
    data={'format':'xrechnung','document':sample_document(config.organization.get('issuer')).model_dump(mode='json'),'letterhead':payload(row)}
    db.rollback()
    return data


def mark_preview(request,db,revision):
    _,row,_=locked(db,request,revision)
    row.preview_revision=revision
    db.commit()


@router.post('/preview')
async def preview(value:Revision,request:Request,db:Session=Depends(get_db)):
    data=await run_in_threadpool(prepare_preview,request,db,value.revision)
    result=await document_request('/letterhead/preview',timeout=40,json=data)
    try:
        pdf=base64.b64decode(result['pdf_base64'],validate=True)
        if not pdf.startswith(b'%PDF-') or len(pdf)>2*1024*1024: raise ValueError()
    except (ValueError,TypeError,KeyError): raise HTTPException(502,'Ungültige PDF-Vorschau.') from None
    await run_in_threadpool(mark_preview,request,db,value.revision)
    return Response(pdf,media_type='application/pdf',headers={'Cache-Control':'no-store','Content-Disposition':'inline; filename="Briefpapier-Vorschau.pdf"','X-Content-Type-Options':'nosniff'})


@router.post('/publish')
def publish(value:Publication,request:Request,db:Session=Depends(get_db)):
    config,row,actor=locked(db,request,value.revision)
    if value.enabled and row.preview_revision!=row.revision:
        raise HTTPException(409,'Bitte den aktuellen Entwurf zuerst als Musterrechnung prüfen.')
    if value.enabled:
        row.active={'revision':row.revision,'name':row.name,'layout':row.layout,'source_hash':row.source_hash}
        row.active_first_image=row.first_image
        row.active_following_image=row.following_image
    else:
        row.active=row.active_first_image=row.active_following_image=None
    row.revision+=1
    row.preview_revision=None
    # In-flight invoice saves must recheck the issuer revision after rendering.
    config.revision+=1
    security_event(db,'letterhead.published' if value.enabled else 'letterhead.disabled',actor_id=actor,details={'revision':row.revision,'active':row.active})
    db.commit()
    return state(row)
