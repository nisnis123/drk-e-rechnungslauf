"""Versioned issuer settings; each generated invoice preserves its own snapshot."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.access import access_summary
from core.browser_sessions import get_configuration
from core.financial_access import locked_financial_context
from core.invoice_document import IssuerProfile
from core.provisioning import security_event
from core.security import valid_access_token
from database import get_db

router = APIRouter(prefix="/issuer", tags=["Rechnungssteller"])


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    profile: IssuerProfile


@router.get("")
def read(db: Session = Depends(get_db), claims: dict = Depends(valid_access_token)):
    if not {"invoice.write", "issuer.manage"} & set(
        access_summary(db, claims)["permissions"]
    ):
        raise HTTPException(403, "Keine Berechtigung für die Rechnungsstellerdaten.")
    config = get_configuration(db)
    return {"revision": config.revision, "profile": config.organization.get("issuer")}


@router.put("")
def update(
    value: ProfileUpdate,
    request: Request,
    db: Session = Depends(get_db),
    claims: dict = Depends(valid_access_token),
):
    config, claims, actor = locked_financial_context(db, request, "issuer.manage")
    if config.revision != value.revision:
        raise HTTPException(
            409, "Die Einstellungen wurden zwischenzeitlich geändert. Bitte neu laden."
        )
    before = config.organization.get("issuer")
    config.organization = {
        **config.organization,
        "issuer": value.profile.model_dump(mode="json"),
    }
    config.revision += 1
    security_event(
        db,
        "issuer.updated",
        actor_id=actor,
        details={"before": before, "after": config.organization["issuer"]},
    )
    db.commit()
    return {"revision": config.revision, "profile": config.organization["issuer"]}
