from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2AuthorizationCodeBearer
import jwt
from jwt import PyJWKClient
from typing import Annotated, List

from sqlalchemy.orm import Session

from core.invoice_ids import InvoiceId
from core.config import settings
from database import get_db
from models.user import User as UserModel
from models.invoice import Invoice as InvoiceModel
from models.budget import Budget as BudgetModel
from core.access import access_summary, finance_org_ids, readable_org_ids, roles_for, FINANCE_ROLES


oauth2_scheme = OAuth2AuthorizationCodeBearer(
    authorizationUrl=f"{settings.KEYCLOAK_PUBLIC_URL}/realms/{settings.KEYCLOAK_REALM}/protocol/openid-connect/auth",
    tokenUrl=f"{settings.KEYCLOAK_PUBLIC_URL}/realms/{settings.KEYCLOAK_REALM}/protocol/openid-connect/token",
    auto_error=False,
)
jwks_client = PyJWKClient(
    f"{settings.KEYCLOAK_URL.rstrip('/')}/realms/{settings.KEYCLOAK_REALM}/protocol/openid-connect/certs",
    cache_keys=True, timeout=5,
)


def valid_access_token(access_token: str = Depends(oauth2_scheme), db: Session = Depends(get_db),
                       request: Request = None) -> dict:
    from core.browser_sessions import cookie_name, get_configuration, session_claims
    if request is not None and request.cookies.get(cookie_name()):
        return session_claims(request, db)
    # Password-grant regression tooling is deliberately confined to the demo.
    # Production API authentication uses the same revocable session as the UI.
    if not access_token or not settings.ENABLE_LEGACY_BEARER or not settings.LOCAL_DEMO_MODE:
        raise HTTPException(401, "Bitte anmelden.")
    if request is not None:
        provider = get_configuration(db).active_provider
        if not provider or provider["kind"] != "keycloak" or provider["issuer"] != settings.KEYCLOAK_ISSUER:
            raise HTTPException(401, "Diese Anmeldung ist nicht aktiviert.")
    try:
        signing_key = jwks_client.get_signing_key_from_jwt(access_token)
        data = jwt.decode(access_token, signing_key.key, algorithms=["RS256"],
                          audience=settings.KEYCLOAK_CLIENT_ID, issuer=settings.KEYCLOAK_ISSUER,
                          options={"require": ["exp", "iat", "iss", "sub", "aud"]})
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Authentifizierungsdienst nicht erreichbar.")
    except (jwt.InvalidTokenError, jwt.PyJWKClientError):
        raise HTTPException(401, "Ungültiges oder abgelaufenes Zugriffstoken.",
                            headers={"WWW-Authenticate": "Bearer"})
    user = db.query(UserModel).filter_by(keycloak_id=data["sub"]).first()
    if user is not None and not user.is_active:
        raise HTTPException(403, "Benutzerkonto deaktiviert.")
    return data


def require_role(*roles: str):
    def check(token_data: dict = Depends(valid_access_token)):
        assigned = roles_for(token_data)
        if not set(roles).intersection(assigned):
            raise HTTPException(403, "Keine Berechtigung für diese Aktion.")
        return token_data
    return check


def require_permission(permission: str):
    def check(token_data: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
        if permission not in access_summary(db, token_data)["permissions"]:
            raise HTTPException(403, "Keine Berechtigung für diese Funktion.")
        return token_data
    return check


def has_global_finance_access(token_data: dict = Depends(valid_access_token)) -> bool:
    return bool(roles_for(token_data) & FINANCE_ROLES)


def get_readable_org_ids(token_data: dict = Depends(valid_access_token),
                         db: Session = Depends(get_db)) -> List[int]:
    return readable_org_ids(db, token_data)


def has_role(required_role: str):
    """Use the shared application-role vocabulary for dependency checks."""
    def check(token_data: dict = Depends(valid_access_token)) -> bool:
        return required_role in roles_for(token_data)
    return check


def get_current_user_accessible_org_ids(
    token_data: Annotated[dict, Depends(valid_access_token)],
    db: Session = Depends(get_db)
) -> List[int]:
    """
    FastAPI Dependency, die eine Liste der IDs aller Organisationseinheiten zurückgibt,
    auf die der aktuelle Benutzer Zugriff hat (direkt und hierarchisch).
    """
    return finance_org_ids(db, token_data)


def get_accessible_invoice(
    request: Request,
    invoice_id: InvoiceId, # This will typically come from a Path parameter
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    token_data: dict = Depends(valid_access_token),
) -> InvoiceModel:
    return _resolve_invoice(request, invoice_id, db, accessible_org_ids, token_data, review_command=False)


def get_reviewable_invoice(
    request: Request,
    invoice_id: InvoiceId,
    db: Session = Depends(get_db),
    accessible_org_ids: List[int] = Depends(get_current_user_accessible_org_ids),
    token_data: dict = Depends(valid_access_token),
) -> InvoiceModel:
    """Only approve, decline and ask/reply may use the temporary assignment for writes."""
    return _resolve_invoice(request, invoice_id, db, accessible_org_ids, token_data, review_command=True)


def _resolve_invoice(request, invoice_id, db, accessible_org_ids, token_data, *, review_command):
    """
    Dependency to check if an invoice is accessible to the current user.
    An invoice is accessible if it's linked to a budget whose organizational unit
    is within the user's accessible OU hierarchy.
    Raises HTTPException 404 if invoice or its budget is not found,
    or 403 if access is not permitted.
    """
    from core.invoice_integrity import lock_invoice
    if request.method not in {'GET', 'HEAD'}:
        from core.financial_access import locked_financial_context
        _, fresh, _ = locked_financial_context(db, request, 'invoice.read')
        fresh = dict(fresh)
        token_data.clear()
        token_data.update(fresh)
        accessible_org_ids = finance_org_ids(db, token_data)
    invoice = (lock_invoice(db, invoice_id) if request.method not in {"GET", "HEAD"} else
               db.query(InvoiceModel).filter(InvoiceModel.id == invoice_id).first())
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    if not invoice.budget_id:
        if request.method in {"GET", "HEAD"} and roles_for(token_data) & FINANCE_ROLES:
            return invoice
        raise HTTPException(409, "Bitte die Rechnung zuerst einem Budget zuordnen.")

    budget = db.query(BudgetModel).filter(BudgetModel.id == invoice.budget_id).first()
    if not budget:
        # This case implies data integrity issue if invoice.budget_id exists but budget doesn't
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Budget with ID {invoice.budget_id} associated with the invoice not found."
        )

    from core.budget_distribution import amounts
    permitted = db.query(BudgetModel.id).filter(BudgetModel.id.in_(amounts(invoice)), BudgetModel.org_unit_id.in_(accessible_org_ids)).first()
    if not permitted and (request.method in {'GET', 'HEAD'} or review_command):
        from processes.units import review_access
        if review_access(db, invoice, UserModel.get_internal_id_by_keycloak_id(db, token_data['sub'])):
            invoice.temporary_review_access = True
            return invoice
    if not permitted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access to this invoice is denied based on organizational unit hierarchy of the associated budget."
        )
    
    return invoice
