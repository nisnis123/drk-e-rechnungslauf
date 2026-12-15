"""Scoped supplier-storno intake, manual matching and treasury-only refund confirmation."""
from datetime import date,datetime
from typing import Annotated,Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter,Depends,File,Form,HTTPException,Query,Request,Response,UploadFile
from pydantic import BaseModel,ConfigDict,Field,StrictBool,model_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session,defer,load_only
from starlette.concurrency import run_in_threadpool

from core.invoice_ids import InvoiceId
from core.access import FINANCE_ROLES,finance_org_ids,responsible_org_ids,roles_for
from core.financial_access import locked_financial_context
from core.incoming_documents import check_incoming
from core.incoming_cancellation import register,link_inbox,apply,apply_partial,confirm,paid,require_intact,references
from core.invoice_integrity import check_revision,lock_invoice
from core.security import require_permission,valid_access_token,get_accessible_invoice
from core.uploads import read_document
from database import get_db
from models.budget import Budget
from models.incoming_cancellation import IncomingCancellation
from models.invoice import Invoice
from models.user import User
from schema.money import Money

router = APIRouter(prefix='/incoming-cancellations',tags=['Lieferantenstornos'],
    dependencies=[Depends(require_permission('invoice.read'))])


class Version(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = Field(ge=1)


class Assignment(Version):
    original_invoice_id: InvoiceId
    expected_invoice_version: int = Field(ge=1)
    confirmed_full: StrictBool
    review_reason: str = Field(min_length=10,max_length=2000)
    amount: Money | None = Field(None,gt=0)
    currency: str | None = Field(None,pattern=r'^[A-Z]{3}$')
    kind: Literal['storno', 'partial'] = 'storno'
    correction_number: str | None = Field(None, min_length=1, max_length=100)
    allocations: dict[int, Annotated[Money, Field(gt=0)]] | None = Field(None, max_length=200)


class Refund(Version):
    expected_invoice_version: int = Field(ge=1)
    confirmed: StrictBool
    received: StrictBool
    amount: Money | None = Field(None,gt=0)
    booking_date: date | None = None
    reason: str = Field(min_length=10,max_length=2000)

    @model_validator(mode='after')
    def evidence(self):
        if not self.confirmed or len(self.reason.strip()) < 10:
            raise ValueError('Bitte die Prüfung und ihren Nachweis bestätigen.')
        if self.received and (self.amount is None or self.booking_date is None):
            raise ValueError('Für eine Rückzahlung werden der vollständige Betrag und das Buchungsdatum benötigt.')
        if self.booking_date and self.booking_date > datetime.now(ZoneInfo('Europe/Berlin')).date():
            raise ValueError('Das Datum einer bestätigten Rückzahlung darf nicht in der Zukunft liegen.')
        return self


def scope(db,claims):
    query = db.query(IncomingCancellation).options(defer(IncomingCancellation.file_blob),defer(IncomingCancellation.xml_blob))
    if not roles_for(claims) & FINANCE_ROLES:
        query = query.join(Budget,Budget.id == IncomingCancellation.budget_id).filter(Budget.org_unit_id.in_(finance_org_ids(db,claims)))
    return query


def load(db,claims,id,version=None):
    query = scope(db,claims).filter(IncomingCancellation.id == id)
    if version is not None:
        query = query.populate_existing().with_for_update(of=IncomingCancellation)
    row = query.first()
    if not row:
        raise HTTPException(404,'Stornovorgang nicht gefunden.')
    if version is not None and row.version != version:
        raise HTTPException(409,'Der Stornovorgang wurde inzwischen geändert. Bitte neu laden.')
    return row


def view(db,case,claims,*,details=True):
    duplicate = db.get(IncomingCancellation,case.duplicate_of_id) if case.duplicate_of_id else None
    original_id = case.original_invoice_id or (duplicate.original_invoice_id if duplicate else None)
    original = db.query(Invoice).options(load_only(Invoice.id,Invoice.invoice_number,Invoice.version,Invoice.status)).filter_by(id=original_id).first() if original_id else None
    actor = User.get_internal_id_by_keycloak_id(db,claims['sub'])
    budget = db.get(Budget,case.budget_id) if case.budget_id else None
    can_assign = bool(roles_for(claims) & FINANCE_ROLES) or bool(budget and budget.org_unit_id in responsible_org_ids(db,actor))
    return dict(id=case.id,version=case.version,state=case.state,kind=case.kind,reason=case.reason,invoice_number=case.invoice_number,
        amount=str(case.amount) if case.amount is not None else None,currency=case.currency,budget_id=case.budget_id,
        original_invoice_id=original_id,
        original_invoice_number=original.invoice_number if original else None,original_invoice_version=original.version if original else None,
        original_paid=paid(db,original) if original else False,
        can_confirm='treasurer' in roles_for(claims) and case.state == 'refund_pending' and not case.budget_credit,
        can_assign=can_assign and case.state == 'review',duplicate_of_id=case.duplicate_of_id,
        metadata={k:v for k,v in case.document_data.items() if not k.startswith('_')} if details else {},validation_report=case.validation_report if details else None,
        has_pdf=bool(case.file_name),has_xml=bool(case.xml_name),created_at=case.created_at,
        confirmed_at=case.confirmed_at,booking_date=case.booking_date,journal_entry_id=case.journal_entry_id)


@router.get('')
def list_cases(state: Literal['review','refund_pending','all']='refund_pending',page:int=Query(1,ge=1),db:Session=Depends(get_db),claims=Depends(valid_access_token)):
    query = scope(db,claims)
    if state != 'all':
        query = query.filter(IncomingCancellation.state == state)
    total = query.count()
    return {'items':[view(db,c,claims,details=False) for c in query.options(defer(IncomingCancellation.document_data),defer(IncomingCancellation.validation_report)).order_by(
        IncomingCancellation.created_at.desc(),IncomingCancellation.id.desc()).offset((page-1)*25).limit(25)],'total':total,'page':page}


@router.get('/invoice/{invoice_id}')
def for_invoice(invoice:Invoice=Depends(get_accessible_invoice),db:Session=Depends(get_db),claims=Depends(valid_access_token)):
    return {'items':[view(db,c,claims) for c in db.query(IncomingCancellation).filter_by(original_invoice_id=invoice.id)]}


@router.get('/{id}')
def get_case(id:InvoiceId,db:Session=Depends(get_db),claims=Depends(valid_access_token)):
    return view(db,load(db,claims,id),claims)


def persist_upload(db,request,checked,budget_id):
    _,claims,actor = locked_financial_context(db,request,'invoice.write')
    global_access = bool(roles_for(claims) & FINANCE_ROLES)
    ids = finance_org_ids(db,claims)
    if budget_id:
        budget = db.get(Budget,budget_id)
        if not budget or (not global_access and budget.org_unit_id not in ids):
            raise HTTPException(403,'Kein Zugriff auf dieses Budget.')
    case = register(db,checked,budget_id=budget_id,actor=actor,allowed_org_ids=ids,global_access=global_access)
    if not case.budget_id and not global_access:
        raise HTTPException(422,'Keine eindeutige Zuordnung gefunden. Bitte ein zugängliches Budget für die manuelle Prüfung wählen.')
    case = load(db,claims,case.id)
    result = view(db,case,claims)
    db.commit()
    return result


@router.post('/upload')
async def upload(request:Request,datei:Annotated[UploadFile,File(...)],budget_id:Annotated[int | None,Form(gt=0)]=None,db:Session=Depends(get_db)):
    try:
        data = await read_document(datei,{'.pdf','.xml'})
        checked = await check_incoming(data,datei.filename or '')
        return await run_in_threadpool(persist_upload,db,request,checked,budget_id)
    finally:
        await datei.close()


def prepare_inbox(db,request,document_id,version):
    from api.inbox import document
    from core.mailbox_cases import require_resolved,message_documents,require_source_choice
    _,claims,_ = locked_financial_context(db,request,'invoice.write')
    row = document(db,claims,document_id,version)
    require_resolved(message_documents(db,row.message_id))
    require_source_choice(db,claims,row)
    if row.status not in {'new','assigned'} or row.error_code:
        raise HTTPException(409,'Dieses Dokument wurde bereits bearbeitet.')
    data,filename = row.content,row.filename
    db.rollback()
    return data,filename


def persist_inbox(db,request,document_id,version,checked):
    from api.inbox import document
    from core.mailbox_cases import require_resolved,message_documents
    from core.mailbox_actions import complete_message
    _,claims,actor = locked_financial_context(db,request,'invoice.write')
    row = document(db,claims,document_id,version)
    require_resolved(message_documents(db,row.message_id))
    if row.content != checked.original or row.status not in {'new','assigned'}:
        raise HTTPException(409,'Das Original wurde inzwischen geändert.')
    case = register(db,checked,source_document_id=row.id,budget_id=row.budget_id,actor=actor,
        allowed_org_ids=finance_org_ids(db,claims),global_access=bool(roles_for(claims) & FINANCE_ROLES))
    case = load(db,claims,case.id)
    link_inbox(db,case,row)
    result = view(db,case,claims)
    complete_message(db,row.message_id)
    db.commit()
    return result


@router.post('/inbox/{document_id}')
async def from_inbox(document_id:str,value:Version,request:Request,db:Session=Depends(get_db)):
    content,filename = await run_in_threadpool(prepare_inbox,db,request,document_id,value.version)
    from core.incoming_check_cache import read
    cached = await run_in_threadpool(read,db,document_id,content,filename)
    checked = cached or await check_incoming(content,filename)
    return await run_in_threadpool(persist_inbox,db,request,document_id,value.version,checked)


@router.get('/{id}/candidates')
def candidates(id:InvoiceId,search:str=Query('',max_length=100),db:Session=Depends(get_db),claims=Depends(valid_access_token)):
    case = load(db,claims,id)
    query = db.query(Invoice).join(Budget).filter(Invoice.is_outgoing.is_(False))
    if not roles_for(claims) & FINANCE_ROLES:
        query = query.filter(Budget.org_unit_id.in_(finance_org_ids(db,claims)))
    refs = references(case.document_data)
    if search.strip():
        term = '%' + search.strip().replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'
        query = query.filter(or_(Invoice.invoice_number.ilike(term,escape='\\'),Invoice.supplier_name.ilike(term,escape='\\')))
    elif len(refs) == 1:
        query = query.filter(Invoice.invoice_number == refs[0].get('nummer'))
    from core.budget_distribution import amounts
    from core.invoice_balance import balance
    result = []
    for invoice in query.order_by(Invoice.created_at.desc()).limit(20):
        value = balance(db, invoice)
        result.append(dict(id=invoice.id, invoice_number=invoice.invoice_number, supplier_name=invoice.supplier_name,
            amount=str(invoice.amount), currency=invoice.currency, version=invoice.version,
            outstanding=str(value.outstanding), refundable=str(value.refundable), allocations=[
                dict(id=budget_id, name=db.get(Budget, budget_id).name, amount=str(amount))
                for budget_id, amount in amounts(invoice).items()]))
    return {'items': result}


@router.post('/{id}/assign')
def assign(id:InvoiceId,value:Assignment,request:Request,db:Session=Depends(get_db)):
    from api.invoices import validate_invoice_access
    _,claims,actor = locked_financial_context(db,request,'invoice.write')
    original = validate_invoice_access(db,value.original_invoice_id,actor,bool(roles_for(claims) & FINANCE_ROLES),for_update=True)
    check_revision(original,str(value.expected_invoice_version))
    case = load(db,claims,id,value.version)
    if case.state != 'review' or not value.confirmed_full or len(value.review_reason.strip()) < 10:
        raise HTTPException(422,'Bitte den Korrekturbeleg am Original prüfen und die Prüfung bestätigen.')
    if not roles_for(claims) & FINANCE_ROLES and original.budget.org_unit_id not in responsible_org_ids(db,actor):
        raise HTTPException(403,'Die manuelle Stornozuordnung erfordert Budgetverantwortung, Sekretariat oder Kasse.')
    if (case.validation_report.get('status') != 'gueltig' or case.validation_report.get('partial_profile')) and value.currency:
        case.currency = value.currency
    if value.kind == 'partial':
        if not roles_for(claims) & FINANCE_ROLES and any(
                allocation.budget.org_unit_id not in responsible_org_ids(db,actor)
                for allocation in original.budget_allocations if allocation.budget_id in (value.allocations or {})):
            raise HTTPException(403, 'Für die Teilgutschrift ist die Budgetverantwortung der betroffenen Budgets erforderlich.')
        apply_partial(db,case,original,actor=actor,manual_amount=value.amount,correction_number=value.correction_number,
                      allocations=value.allocations,review_reason=value.review_reason.strip())
    elif not apply(db,case,original,actor=actor,manual=True,manual_amount=value.amount,review_reason=value.review_reason):
        raise HTTPException(422,case.reason)
    if case.source_document_id:
        from models.mailbox import InboxDocument
        from core.mailbox_actions import complete_message
        source = db.get(InboxDocument,case.source_document_id)
        if source:
            link_inbox(db,case,source)
            complete_message(db,source.message_id)
    result = view(db,case,claims)
    db.commit()
    return result


@router.post('/{id}/confirm-refund')
def confirm_refund(id:InvoiceId,value:Refund,request:Request,db:Session=Depends(get_db)):
    _,claims,actor = locked_financial_context(db,request,'invoice.read')
    if 'treasurer' not in roles_for(claims):
        raise HTTPException(403,'Nur Kassiere dürfen den Rückzahlungseingang bestätigen und das Budget gutschreiben.')
    selected = load(db,claims,id)
    if not selected.original_invoice_id:
        raise HTTPException(409,'Der Stornobeleg ist noch keiner Originalrechnung zugeordnet.')
    invoice = lock_invoice(db,selected.original_invoice_id)
    case = load(db,claims,id,value.version)
    check_revision(invoice,str(value.expected_invoice_version))
    confirm(db,case,invoice,actor,value)
    result = view(db,case,claims)
    db.commit()
    return result


@router.get('/{id}/document/{kind}')
def original(id:InvoiceId,kind:Literal['pdf','xml'],db:Session=Depends(get_db),claims=Depends(valid_access_token)):
    case = load(db,claims,id)
    require_intact(case)
    blob = case.file_blob if kind == 'pdf' else case.xml_blob
    if not blob:
        raise HTTPException(404,'Dieses Originalformat ist nicht vorhanden.')
    label = 'Teilgutschrift' if case.kind == 'partial' else 'Korrekturbeleg'
    return Response(blob,media_type='application/pdf' if kind == 'pdf' else 'application/xml',
        headers={'Cache-Control':'no-store','Content-Disposition':f'attachment; filename="{label}_{case.id}.{kind}"'})
