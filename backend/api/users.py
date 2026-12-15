"""
API-Endpunkte für Benutzerverwaltung
Ermöglicht das Erstellen, Abrufen, Aktualisieren und Löschen von Benutzern
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from database import get_db

from models.user import User as UserModel
from schema.user import User, UserUpdate
from core.security import valid_access_token, has_role, require_role
from keycloak_service import get_keycloak_admin_client, get_all_keycloak_users
from keycloak import KeycloakAdmin
from core.access import access_summary
from core.browser_sessions import get_configuration
from core.provisioning import security_event

router = APIRouter(
    prefix="/users",
    tags=["users"],
    responses={404: {"description": "Not found"}},
)


@router.get("/me/access")
def get_access(token_data: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    return access_summary(db, token_data)


@router.get("/me", response_model=User)
async def get_me(token_data: dict = Depends(valid_access_token), db: Session = Depends(get_db)):
    keycloak_id = token_data["sub"]

    user = db.query(UserModel).filter_by(keycloak_id=keycloak_id).first()

    if not user:
        user = UserModel(
            keycloak_id=keycloak_id,
            username=token_data["preferred_username"],
            email=token_data.get("email"),
            first_name=token_data.get("given_name"),
            last_name=token_data.get("family_name"),
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    return user
@router.get("/admin")
async def is_admin(
    # Die Dependency prüft die Rolle. Wenn der User sie nicht hat,
    # wird automatisch ein 403 Forbidden Fehler zurückgegeben und der Code hier nie erreicht.
    is_admin: bool = Depends(has_role("admin"))
):
    """
    Ein Beispiel-Endpunkt, der nur für Benutzer mit der Rolle 'admin' zugänglich ist.
    """
    return {"is_admin": is_admin}
@router.get("/secretary")
async def is_secretary(
    # Die Dependency prüft die Rolle. Wenn der User sie nicht hat,
    # wird automatisch ein 403 Forbidden Fehler zurückgegeben und der Code hier nie erreicht.
    is_secretary: bool = Depends(has_role("secretary"))
):
    return {"is_secretary": is_secretary}

@router.get("/treasurer")
async def is_treasurer(
    # Die Dependency prüft die Rolle. Wenn der User sie nicht hat,
    # wird automatisch ein 403 Forbidden Fehler zurückgegeben und der Code hier nie erreicht.
    is_treasurer: bool = Depends(has_role("treasurer"))
):
    """
    Ein Beispiel-Endpunkt, der nur für Benutzer mit der Rolle 'treasurer' zugänglich ist.
    """
    return {"is_treasurer": is_treasurer}

@router.post("/", dependencies=[Depends(require_role("admin"))])
def create_user():
    raise HTTPException(410, "Neue Konten über Microsoft SCIM oder die Keycloak-Anmeldung bereitstellen. Bestehende Konten unter Administration → Benutzer & Rechte zuordnen.")


@router.get("/", dependencies=[Depends(require_role("admin"))], response_model=List[User])
async def get_users(
    skip: int = Query(0, ge=0, description="Anzahl der zu überspringenden Datensätze"),
    limit: int = Query(100, ge=1, le=100, description="Maximale Anzahl der zurückzugebenden Datensätze"),
    search: Optional[str] = Query(None, description="Suchbegriff für Benutzername, Vor- oder Nachname"),
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token),
):
    """List local users without modifying database state."""
    query = db.query(UserModel)
    
    if search:
        query = query.filter(
            (UserModel.username.ilike(f"%{search}%")) |
            (UserModel.first_name.ilike(f"%{search}%")) |
            (UserModel.last_name.ilike(f"%{search}%")) |
            (UserModel.email.ilike(f"%{search}%"))
        )
    
    # Wichtig: Wir holen die Daten nach dem Commit erneut ab, um die synchronisierte Liste zurückzugeben
    final_users = query.offset(skip).limit(limit).all()
    
    return final_users






@router.post("/sync", dependencies=[Depends(require_role("admin"))])
def sync_users(db: Session = Depends(get_db), client: KeycloakAdmin = Depends(get_keycloak_admin_client)):
    from core.browser_sessions import get_configuration, find_identity, new_identity, new_user
    from core.config import settings
    provider = get_configuration(db, locked=True).active_provider
    if not provider or provider["kind"] != "keycloak" or provider["issuer"] != settings.KEYCLOAK_ISSUER:
        raise HTTPException(409, "Der Anmeldedienst wurde geändert. Synchronisierung abgebrochen.")
    remote_users = get_all_keycloak_users(client)
    for remote in remote_users:
        if remote.get("serviceAccountClientId"):
            continue
        identity = find_identity(db, provider, remote["id"])
        if identity is None:
            user = new_user(db, {"username": remote.get("username"), "email": remote.get("email"),
                                 "first_name": remote.get("firstName"), "last_name": remote.get("lastName")})
            identity = new_identity(db, provider, remote["id"], user)
        identity.active = remote.get("enabled", False)
        if not identity.active:
            from models.identity import BrowserSession
            db.query(BrowserSession).filter_by(identity_id=identity.id).delete()
    # Missing users are never deleted by synchronization: invoice history must survive.
    db.commit()
    return {"message": "Benutzer synchronisiert."}


@router.get("/{user_id}", dependencies=[Depends(require_role("admin"))], response_model=User)
async def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token)
):
    """
    Gibt einen bestimmten Benutzer anhand seiner ID zurück.
    Nur für Administratoren verfügbar.
    
    Args:
        user_id: ID des Benutzers
        db: Datenbankverbindung
    
    Returns:
        Der angeforderte Benutzer
    """
    # Testbenutzer für Entwicklung verwenden und Admin-Rechte prüfen

    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benutzer nicht gefunden",
        )
    
    return user

@router.put("/{user_id}", dependencies=[Depends(require_role("admin"))], response_model=User)
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token)
):
    """
    Aktualisiert einen bestimmten Benutzer anhand seiner ID.
    Nur für Administratoren verfügbar.
    
    Args:
        user_id: ID des Benutzers
        user_data: Zu aktualisierende Benutzerdaten
        db: Datenbankverbindung
    
    Returns:
        Der aktualisierte Benutzer
    """

    
    get_configuration(db, locked=True)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benutzer nicht gefunden",
        )
    
    if user_data.is_active is False and user.keycloak_id == token_data["sub"]:
        raise HTTPException(409, "Das eigene Konto kann hier nicht gesperrt werden.")
    # Aktualisierbare Felder
    if user_data.first_name is not None:
        user.first_name = user_data.first_name
    if user_data.last_name is not None:
        user.last_name = user_data.last_name
    if user_data.email is not None:
        user.email = user_data.email
    if user_data.is_active is not None:
        user.is_active = user_data.is_active
        if not user.is_active:
            revoke_user_sessions(db, user.id)
    
    security_event(db, "user.profile_updated", actor_id=UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"]),
                   target_id=user.id, details={"fields": sorted(user_data.model_fields_set)})
    db.commit()
    db.refresh(user)
    
    return user

@router.delete("/{user_id}", dependencies=[Depends(require_role("admin"))], status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    token_data: dict = Depends(valid_access_token)
):
    """
    Löscht einen bestimmten Benutzer anhand seiner ID.
    Nur für Administratoren verfügbar.
    
    Args:
        user_id: ID des Benutzers
        db: Datenbankverbindung
    
    Returns:
        Kein Inhalt bei Erfolg
    """
    # Testbenutzer für Entwicklung verwenden und Admin-Rechte prüfen

    
    get_configuration(db, locked=True)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benutzer nicht gefunden",
        )
    
    # In einer vollständigen Implementierung würde man auch den Benutzer in Keycloak löschen
    
    if user.keycloak_id == token_data["sub"]:
        raise HTTPException(409, "Das eigene Konto kann hier nicht gesperrt werden.")
    user.is_active = False
    revoke_user_sessions(db, user.id)
    security_event(db, "user.suspended", actor_id=UserModel.get_internal_id_by_keycloak_id(db, token_data["sub"]),
                   target_id=user.id)
    db.commit()
    
    return None


def revoke_user_sessions(db, user_id):
    from models.identity import BrowserSession, UserIdentity
    identities = db.query(UserIdentity.id).filter_by(user_id=user_id)
    db.query(BrowserSession).filter(BrowserSession.identity_id.in_(identities)).delete(synchronize_session=False)
