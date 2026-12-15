import os
from typing import List
from keycloak import KeycloakAdmin
from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session
from database import get_db
from core.browser_sessions import get_configuration
from core.config import settings

KEYCLOAK_SERVER_URL = os.getenv("KEYCLOAK_URL")
KEYCLOAK_REALM_NAME = os.getenv("KEYCLOAK_REALM")
KEYCLOAK_CLIENT_ID = os.getenv("KEYCLOAK_ADMIN_CLIENT_ID", "drk-user-sync")
KEYCLOAK_CLIENT_SECRET = os.getenv("KEYCLOAK_CLIENT_SECRET")

def get_keycloak_admin_client(db: Session = Depends(get_db)) -> KeycloakAdmin:
    """
    Stellt eine Verbindung zur Keycloak Admin API her und gibt den Client zurück.
    Liest die Konfiguration aus den Umgebungsvariablen.
    """
    provider = get_configuration(db).active_provider
    if not provider or provider["kind"] != "keycloak" or provider["issuer"] != settings.KEYCLOAK_ISSUER:
        raise HTTPException(409, "Der konfigurierte Keycloak-Synchronisationsdienst ist nicht aktiv.")
    if not all([KEYCLOAK_SERVER_URL, KEYCLOAK_REALM_NAME, KEYCLOAK_CLIENT_ID, KEYCLOAK_CLIENT_SECRET]):
        raise HTTPException(409, "Kein administrativer Keycloak-Synchronisationsdienst eingerichtet.")
    try:
        keycloak_admin = KeycloakAdmin(
            server_url=KEYCLOAK_SERVER_URL,
            client_id=KEYCLOAK_CLIENT_ID,
            realm_name=KEYCLOAK_REALM_NAME,
            user_realm_name=KEYCLOAK_REALM_NAME,
            client_secret_key=KEYCLOAK_CLIENT_SECRET,
            verify=True,
            timeout=5
        )
        return keycloak_admin
    except Exception:
        # Im Fehlerfall eine klare HTTPException werfen
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verbindung zum Keycloak-Admin-Service fehlgeschlagen."
        ) from None

def get_all_keycloak_users(admin_client: KeycloakAdmin) -> List[dict]:
    """
    Ruft alle Benutzer aus dem Keycloak-Realm ab.
    """
    try:
        return admin_client.get_users({})
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Benutzer konnten nicht von Keycloak abgerufen werden."

        ) from None
