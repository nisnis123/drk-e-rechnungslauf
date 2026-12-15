"""
Konfigurationsdatei enthält alle Konfigurationsparameter (Placeholder für tatsächliche Werte aus .env datei)
"""
from typing import List
from pydantic_settings import BaseSettings
from pydantic import Field

class Settings(BaseSettings):
    """
    Konfigurationsklasse mit allen notwendigen Einstellungen für die Anwendung.
    Verwendet pydantic_settings für Typsicherheit und automatisches Laden aus Umgebungsvariablen.
    """
    # API Einstellungen
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "Rechnungsverwaltungssystem"
    APP_PUBLIC_URL: str = "http://localhost:3000"
    CONFIG_ENCRYPTION_KEY: str = ""
    SETUP_TOKEN: str = ""
    LOCAL_DEMO_MODE: bool = False
    OIDC_ALLOW_PRIVATE_KEYCLOAK: bool = False
    ENABLE_LEGACY_BEARER: bool = False
    SESSION_MAX_HOURS: int = 8
    SESSION_IDLE_MINUTES: int = 30
    
    # The connection is configured exclusively through DATABASE_URL in database.py.
    
    # Keycloak-Einstellungen für Authentifizierung
    KEYCLOAK_URL: str = "http://keycloak:8080"
    KEYCLOAK_REALM: str = "DRK-local"
    KEYCLOAK_CLIENT_ID: str = "backend"
    KEYCLOAK_PUBLIC_URL: str = "http://localhost:8080"
    KEYCLOAK_ISSUER: str = "http://localhost:8080/realms/DRK-local"
    KEYCLOAK_ADMIN_CLIENT_ID: str = "drk-user-sync"
    KEYCLOAK_CLIENT_SECRET: str = ""

    SMTP_HOST: str = "mailpit"
    SMTP_PORT: int = 1025
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SENDER_EMAIL: str = "invoices@example.org"
    SMTP_STARTTLS: bool = True
    MAIL_ENABLED: bool = False
    LOCAL_MAILPIT_DELIVERY: bool = False
    MAIL_ALLOWED_PRIVATE_HOSTS: List[str] = []
    MAX_MAIL_MESSAGE_SIZE: int = Field(default=25 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    AI_SERVICE_URL: str = "http://ai:5001"
    OCR_SERVICE_URL: str = "http://ocr:5000"
    # CORS-Einstellungen für Frontend-Verbindung (Nuxt.js)
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",  # Nuxt.js Standard-Port -> Frontend
    ]
    
    # Dateiupload-Einstellungen
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE: int = Field(default=10 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    MAX_JSON_BODY_SIZE: int = Field(default=1024 * 1024, ge=1024, le=10 * 1024 * 1024)
    REQUEST_BODY_TIMEOUT: int = Field(default=60, ge=1, le=300)
    MAX_CONCURRENT_BODY_REQUESTS: int = Field(default=16, ge=1, le=64)
    
    
    class Config:
        env_file = ".env"
        case_sensitive = True

# Instanz der Settings-Klasse erstellen, die von der gesamten Anwendung verwendet wird
settings = Settings()
