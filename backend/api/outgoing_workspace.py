"""Organization defaults, authorized templates and recipient autocomplete."""
from datetime import date
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from typing import Literal
from pydantic import Field, StrictBool
from sqlalchemy import or_
from sqlalchemy.orm import Session
from database import get_db
from core import budget_year
from core.budget_search import search_budgets
from core.access import access_summary, roles_for, FINANCE_ROLES, responsible_org_ids
from core.browser_sessions import get_configuration
from core.financial_access import locked_financial_context
from core.invoice_document import DocumentModel
from core.invoice_units import UNIT_CATALOG_PATH
from core.outgoing import (OutgoingSettingsInput, TemplateData, settings_for, visible_budgets,
                           may_manage_template, reserve_number, RecipientData, recipient_fingerprint)
from core.provisioning import security_event
from core.security import valid_access_token
from core.tax_reasons import CatalogRevision, CatalogUpdate, tax_reasons_for
from models.budget import Budget
from models.user import User
from models.outgoing import InvoiceTemplate, Recipient, OutgoingNumber
from api.invoices import can_access_budget

router = APIRouter(prefix="/outgoing", tags=["Ausgangsrechnungen Arbeitsplatz"], dependencies=[Depends(valid_access_token)])


@router.get("/units", response_class=FileResponse)
def unit_catalog():
    return FileResponse(UNIT_CATALOG_PATH, media_type="application/json", headers={"Cache-Control": "private, max-age=300"})


def read_access(db, claims):
    if not {"invoice.write", "issuer.manage"} & set(access_summary(db, claims)["permissions"]):
        raise HTTPException(403, "Keine Berechtigung für Ausgangsrechnungen.")


class SettingsUpdate(DocumentModel):
    revision: int = Field(ge=1)
    settings: OutgoingSettingsInput


@router.get("/settings")
def read_settings(for_editor: bool = False, db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    read_access(db, claims)
    config = get_configuration(db)
    settings = settings_for(config, for_editor=for_editor)
    return {"revision": config.revision, "settings": settings}


@router.put("/settings")
def update_settings(value: SettingsUpdate, request: Request, db: Session = Depends(get_db)):
    config, _, actor = locked_financial_context(db, request, "issuer.manage")
    if config.revision != value.revision:
        raise HTTPException(409, "Einstellungen wurden zwischenzeitlich geändert. Bitte neu laden.")
    before = settings_for(config).model_dump(mode="json")
    config.organization = {**config.organization, "outgoing": value.settings.model_dump(mode="json")}
    config.revision += 1
    security_event(db, "outgoing.settings_updated", actor_id=actor,
                   details={"before": before, "after": config.organization["outgoing"]})
    db.commit()
    return {"revision": config.revision, "settings": value.settings}


@router.get("/tax-reasons")
def read_tax_reasons(include_disabled: bool = False, db: Session = Depends(get_db),
                     claims=Depends(valid_access_token)):
    permissions = set(access_summary(db, claims)["permissions"])
    allowed = {"issuer.manage"} if include_disabled else {"issuer.manage", "invoice.write", "templates.manage"}
    if not permissions & allowed:
        raise HTTPException(403, "Keine Berechtigung für diese Funktion.")
    config = get_configuration(db)
    return {"revision": config.revision, "items": [entry for entry in tax_reasons_for(config)
                                                  if include_disabled or entry.enabled]}


def save_tax_reasons(db, request, revision, items):
    config, _, actor = locked_financial_context(db, request, "issuer.manage")
    if config.revision != revision:
        raise HTTPException(409, "Der Katalog oder andere Rechnungsvorgaben wurden geändert. Bitte neu laden.")
    before = [entry.model_dump(mode="json") for entry in tax_reasons_for(config)]
    organization = dict(config.organization)
    if items is None:
        organization.pop("tax_reasons", None)
    else:
        organization["tax_reasons"] = [entry.model_dump(mode="json") for entry in items]
    config.organization = organization
    config.revision += 1
    after = [entry.model_dump(mode="json") for entry in tax_reasons_for(config)]
    security_event(db, "outgoing.tax_reasons_reset" if items is None else "outgoing.tax_reasons_updated",
                   actor_id=actor, details={"before": before, "after": after})
    db.commit()
    return {"revision": config.revision, "items": after}


@router.put("/tax-reasons")
def update_tax_reasons(value: CatalogUpdate, request: Request, db: Session = Depends(get_db)):
    return save_tax_reasons(db, request, value.revision, value.items)


@router.post("/tax-reasons/reset")
def reset_tax_reasons(value: CatalogRevision, request: Request, db: Session = Depends(get_db)):
    return save_tax_reasons(db, request, value.revision, None)


class NumberRequest(DocumentModel):
    budget_id: int = Field(gt=0)
    invoice_date: date
    key: UUID


@router.post("/number")
def number(value: NumberRequest, request: Request, db: Session = Depends(get_db)):
    config, claims, actor = locked_financial_context(db, request, "invoice.write")
    if not can_access_budget(db, value.budget_id, actor, bool(roles_for(claims) & FINANCE_ROLES)):
        raise HTTPException(403, "Kein Zugriff auf dieses Budget.")
    budget = db.get(Budget, value.budget_id)
    if not budget or budget.is_archived:
        raise HTTPException(409, "Das gewählte Budget ist nicht verfügbar.")
    budget_year.require_available(budget)
    item = reserve_number(db, config, actor, value.budget_id, value.invoice_date, str(value.key))
    db.commit()
    return {"number": item.number}


@router.get("/numbers")
def numbers(request: Request, before: str | None = Query(None, max_length=36), db: Session = Depends(get_db)):
    locked_financial_context(db, request, "issuer.manage")
    query = db.query(OutgoingNumber)
    # Most recent allocations, including abandoned previews; no PII/documents.
    if before:
        previous = db.get(OutgoingNumber, before)
        if not previous:
            raise HTTPException(404, "Reservierung nicht gefunden.")
        query = query.filter(OutgoingNumber.created_at < previous.created_at)
    items = query.order_by(OutgoingNumber.created_at.desc()).limit(50).all()
    return {"items": [{"key": i.key, "number": i.number, "budget_id": i.budget_id,
        "created_at": i.created_at, "invoice_id": i.invoice_id} for i in items]}


def contact_budgets(db, claims):
    # Admins explicitly manage the address book, without gaining invoice access.
    return db.query(Budget.id) if "admin" in roles_for(claims) else visible_budgets(db, claims)


def contact_read_access(db, claims):
    if not {"invoice.write", "contacts.manage"} & set(access_summary(db, claims)["permissions"]):
        raise HTTPException(403, "Keine Berechtigung für das Adressbuch.")


@router.get("/recipients")
def recipients(search: str = Query("", max_length=100), offset: int = Query(0, ge=0, le=100000),
               db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    contact_read_access(db, claims)
    pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    items = db.query(Recipient).filter(Recipient.budget_id.in_(contact_budgets(db, claims)),
        Recipient.name.ilike(pattern, escape="\\"))
    page = items.order_by(Recipient.name, Recipient.id).offset(offset).limit(26).all()
    return {"items": [recipient_result(item) for item in page[:25]], "has_more": len(page) > 25}


def recipient_result(item):
    data = dict(item.data)
    preference = data.pop("_delivery", None)
    return {"id": item.id, "name": item.name, "data": data, "delivery_preference": preference,
            "revision": item.revision, "budget_id": item.budget_id,
            "subtitle": " · ".join(filter(None, [item.data.get('kunde_adresszusatz'),
                f"{item.data.get('kunde_plz', '')} {item.data.get('kunde_ort', '')}", item.data.get('kunde_email')]))}


@router.get("/recipients/{recipient_id}")
def recipient(recipient_id: int, db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    contact_read_access(db, claims)
    item = db.query(Recipient).filter(Recipient.id == recipient_id, Recipient.budget_id.in_(contact_budgets(db, claims))).first()
    if not item:
        raise HTTPException(404, "Adressbucheintrag nicht gefunden.")
    return recipient_result(item)


class DeliveryPreference(DocumentModel):
    format: Literal["zugferd", "xrechnung"] | None = None
    include_additional_file: StrictBool = False


class RecipientUpdate(DocumentModel):
    delivery_preference: DeliveryPreference | None = None
    budget_id: int = Field(gt=0)
    revision: int | None = Field(None, ge=1)
    data: RecipientData


def save_contact(value, request, db, recipient_id=None):
    _, claims, actor = locked_financial_context(db, request, "contacts.manage")
    item = db.query(Recipient).filter(Recipient.id == recipient_id,
        Recipient.budget_id.in_(contact_budgets(db, claims))).with_for_update().first() if recipient_id else None
    if recipient_id and not item:
        raise HTTPException(404, "Adressbucheintrag nicht gefunden.")
    budget = db.query(Budget).filter(Budget.id == value.budget_id,
        Budget.id.in_(contact_budgets(db, claims)), Budget.is_archived.is_(False)).with_for_update().first()
    if not budget:
        raise HTTPException(403, "Kein Zugriff auf dieses aktive Budget.")
    if item and value.budget_id != item.budget_id:
        raise HTTPException(422, "Der Zugriffsbereich eines bestehenden Eintrags kann nicht geändert werden.")
    if not item:
        budget_year.require_available(budget)
    if item and value.revision != item.revision:
        raise HTTPException(409, "Der Eintrag wurde zwischenzeitlich geändert. Bitte neu laden.")
    data = value.data.model_dump(mode="json")
    digest = recipient_fingerprint(data)
    duplicate = db.query(Recipient).filter_by(budget_id=value.budget_id, fingerprint=digest).first()
    if duplicate and (not item or duplicate.id != item.id):
        raise HTTPException(409, "Dieser Empfänger ist mit denselben Angaben bereits im Adressbuch vorhanden.")
    if not item:
        item = Recipient(budget_id=value.budget_id, revision=0)
        db.add(item)
    # Store options separately from the contact fields and their duplicate key.
    # Older clients omit the property. Only explicit null clears the setting.
    if value.delivery_preference:
        data["_delivery"] = value.delivery_preference.model_dump(mode="json")
    elif "delivery_preference" not in value.model_fields_set and (item.data or {}).get("_delivery"):
        data["_delivery"] = item.data["_delivery"]
    item.name, item.data, item.fingerprint = value.data.kunde_name, data, digest
    item.revision += 1
    db.flush()
    security_event(db, "outgoing.recipient_saved", actor_id=actor,
        details={"id": item.id, "budget_id": item.budget_id, "revision": item.revision})
    db.commit()
    return recipient_result(item)


@router.post("/recipients", status_code=201)
def create_recipient(value: RecipientUpdate, request: Request, db: Session = Depends(get_db)):
    return save_contact(value, request, db)


@router.put("/recipients/{recipient_id}")
def update_recipient(recipient_id: int, value: RecipientUpdate, request: Request, db: Session = Depends(get_db)):
    return save_contact(value, request, db, recipient_id)


@router.delete("/recipients/{recipient_id}", status_code=204)
def delete_recipient(recipient_id: int, request: Request, revision: int = Query(..., ge=1),
                     db: Session = Depends(get_db)):
    _, claims, actor = locked_financial_context(db, request, "contacts.manage")
    item = db.query(Recipient).filter(Recipient.id == recipient_id,
        Recipient.budget_id.in_(contact_budgets(db, claims))).with_for_update().first()
    if not item:
        raise HTTPException(404, "Adressbucheintrag nicht gefunden.")
    budget = db.get(Budget, item.budget_id)
    if not budget or budget.is_archived:
        raise HTTPException(403, "Kein Zugriff auf dieses aktive Budget.")
    if item.revision != revision:
        raise HTTPException(409, "Der Eintrag wurde zwischenzeitlich geändert. Bitte neu laden.")
    security_event(db, "outgoing.recipient_deleted", actor_id=actor,
        details={"id": item.id, "budget_id": item.budget_id, "revision": item.revision})
    db.delete(item)
    db.commit()


@router.get("/recipient-budgets")
def recipient_budgets(search: str = Query("", max_length=100), db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    if "contacts.manage" not in access_summary(db, claims)["permissions"]:
        raise HTTPException(403, "Keine Berechtigung zur Adressbuchverwaltung.")
    query = db.query(Budget).filter(Budget.id.in_(contact_budgets(db, claims)), budget_year.available())
    query = search_budgets(query, search, organization=False)
    return {"items": [{"id": b.id, "name": f"{b.name} · B{b.id}"} for b in query.order_by(Budget.name, Budget.id).limit(25)]}


class TemplateUpdate(DocumentModel):
    name: str = Field(min_length=1, max_length=100)
    budget_id: int | None = Field(None, gt=0)
    data: TemplateData
    revision: int | None = Field(None, ge=1)


def manageable_budgets(db, claims):
    read_access(db, claims)
    query = db.query(Budget).filter(budget_year.available())
    if not roles_for(claims) & {"admin", "treasurer"}:
        actor = User.get_internal_id_by_keycloak_id(db, claims["sub"])
        query = query.filter(Budget.org_unit_id.in_(responsible_org_ids(db, actor)))
    return query


@router.get("/template-budgets")
def template_budgets(search: str = Query("", max_length=100), db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    query = search_budgets(manageable_budgets(db, claims), search, organization=False)
    return {"items": [{"id": b.id, "name": f"{b.name} · B{b.id}"} for b in query.order_by(Budget.name, Budget.id).limit(25)]}


@router.get("/template-budgets/{budget_id}")
def template_budget(budget_id: int, db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    budget = manageable_budgets(db, claims).filter(Budget.id == budget_id).first()
    if not budget:
        raise HTTPException(404, "Budget nicht verfügbar.")
    return {"id": budget.id, "name": f"{budget.name} · B{budget.id}"}


def template_result(db, item, claims, actor, *, bookable=None):
    if not item.budget_id:
        bookable = None
    elif bookable is None:
        bookable = budget_year.bookable(db.get(Budget, item.budget_id))
    subtitle = f"Budget B{item.budget_id}" if item.budget_id else "Vereinsweite Vorlage"
    if item.budget_id and not bookable:
        subtitle += " · Nicht mehr buchbar"
    return {"id": item.id, "name": item.name, "budget_id": item.budget_id,
            "revision": item.revision, "data": item.data,
            "subtitle": subtitle, "budget_bookable": bookable,
            "can_manage": may_manage_template(db, claims, actor, item.budget_id)}


@router.get("/templates")
def templates(search: str = Query("", max_length=100), budget_id: int | None = Query(None, gt=0),
              db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    read_access(db, claims)
    actor = User.get_internal_id_by_keycloak_id(db, claims["sub"])
    query = db.query(InvoiceTemplate)
    if not roles_for(claims) & {"admin", "treasurer"}:
        query = query.filter(or_(InvoiceTemplate.budget_id.is_(None), InvoiceTemplate.budget_id.in_(visible_budgets(db, claims))))
    if budget_id:
        query = query.filter(or_(InvoiceTemplate.budget_id.is_(None), InvoiceTemplate.budget_id == budget_id))
    query = query.filter(InvoiceTemplate.name.ilike("%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", escape="\\"))
    # Keep historical templates readable, but don't suggest their budget for new invoices.
    active = db.query(Budget.id).filter(budget_year.available())
    items = query.add_columns(InvoiceTemplate.budget_id.in_(active)).order_by(
        InvoiceTemplate.name, InvoiceTemplate.id).limit(100).all()
    return {"items": [template_result(db, item, claims, actor, bookable=bookable) for item, bookable in items]}


@router.get("/templates/{template_id}")
def template(template_id: int, db: Session = Depends(get_db), claims=Depends(valid_access_token)):
    read_access(db, claims)
    query = db.query(InvoiceTemplate).filter(InvoiceTemplate.id == template_id)
    if not roles_for(claims) & {"admin", "treasurer"}:
        query = query.filter(or_(InvoiceTemplate.budget_id.is_(None), InvoiceTemplate.budget_id.in_(visible_budgets(db, claims))))
    item = query.first()
    if not item:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    actor = User.get_internal_id_by_keycloak_id(db, claims["sub"])
    return template_result(db, item, claims, actor)


def template_context(request, db):
    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:] if authorization.lower().startswith("bearer ") else None
    claims = valid_access_token(access_token=bearer, db=db, request=request)
    permission = "issuer.manage" if "issuer.manage" in access_summary(db, claims)["permissions"] else "invoice.write"
    return locked_financial_context(db, request, permission)


def save_template(value, request, db, template_id=None):
    # Admins may manage templates without access to invoice/customer data.
    _, claims, actor = template_context(request, db)
    item = db.get(InvoiceTemplate, template_id) if template_id else None
    if template_id and not item:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    for budget_id in {value.budget_id, item.budget_id if item else value.budget_id}:
        if not may_manage_template(db, claims, actor, budget_id):
            raise HTTPException(403, "Vorlagen dürfen nur für verantwortete Budgets bearbeitet werden. Vereinsweite Vorlagen benötigen Admin oder Kasse.")
        if budget_id and (not db.get(Budget, budget_id) or db.get(Budget, budget_id).is_archived):
            raise HTTPException(409, "Das Budget ist nicht verfügbar.")
    if value.budget_id and (not item or item.budget_id != value.budget_id):
        budget_year.require_available(db.get(Budget, value.budget_id, with_for_update=True, populate_existing=True))
    if item and value.revision != item.revision:
        raise HTTPException(409, "Vorlage wurde zwischenzeitlich geändert. Bitte neu laden.")
    if item is None:
        item = InvoiceTemplate(revision=0)
        db.add(item)
    before = {"name": item.name, "budget_id": item.budget_id, "data": item.data}
    item.name, item.budget_id, item.data, item.editor_id = value.name, value.budget_id, value.data.model_dump(mode="json"), actor
    item.revision += 1
    db.flush()
    security_event(db, "outgoing.template_saved", actor_id=actor, details={"id": item.id, "before": before, "after": item.data})
    db.commit()
    return template_result(db, item, claims, actor)


@router.post("/templates", status_code=201)
def create_template(value: TemplateUpdate, request: Request, db: Session = Depends(get_db)):
    return save_template(value, request, db)


@router.put("/templates/{template_id}")
def update_template(template_id: int, value: TemplateUpdate, request: Request, db: Session = Depends(get_db)):
    return save_template(value, request, db, template_id)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: int, revision: int, request: Request, db: Session = Depends(get_db)):
    _, claims, actor = template_context(request, db)
    item = db.get(InvoiceTemplate, template_id)
    if not item:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    if not may_manage_template(db, claims, actor, item.budget_id):
        raise HTTPException(403, "Keine Berechtigung für diese Vorlage.")
    if revision != item.revision:
        raise HTTPException(409, "Vorlage wurde zwischenzeitlich geändert. Bitte neu laden.")
    security_event(db, "outgoing.template_deleted", actor_id=actor, details={"id": item.id, "name": item.name, "data": item.data})
    db.delete(item)
    db.commit()
