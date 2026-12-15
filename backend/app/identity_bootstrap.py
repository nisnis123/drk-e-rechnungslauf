"""Validate deployment secrets; explicitly adopt only the synthetic local realm."""
from urllib.parse import urlsplit

from core.config import settings
from core.browser_sessions import find_identity, get_configuration, new_identity
from core.oidc import ProviderInput, provider_from_input
from core.secrets import encrypt
from database import SessionLocal
from models.user import User
from models import registry  # noqa: F401 - standalone entrypoint needs all mapped relationships


def initialize():
    encrypt("startup-check")
    url = urlsplit(settings.APP_PUBLIC_URL)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ("", "/") or url.scheme not in {"http", "https"}
            or (url.scheme != "https" and not settings.LOCAL_DEMO_MODE)):
        raise RuntimeError("APP_PUBLIC_URL muss die öffentliche HTTPS-Basisadresse enthalten.")
    if settings.ENABLE_LEGACY_BEARER and not settings.LOCAL_DEMO_MODE:
        raise RuntimeError("Legacy-Bearer-Zugriff ist ausschließlich im lokalen Demo-Modus zulässig.")
    if not settings.LOCAL_DEMO_MODE:
        return
    if settings.KEYCLOAK_ISSUER != "http://localhost:8080/realms/DRK-local":
        raise RuntimeError("Die automatische Demo-Übernahme ist auf DRK-local beschränkt.")
    with SessionLocal() as db:
        config = get_configuration(db, locked=True)
        if not config.active_provider:
            config.active_provider = provider_from_input(ProviderInput(
                kind="keycloak", label="Lokales Keycloak", issuer=settings.KEYCLOAK_ISSUER,
                client_id=settings.KEYCLOAK_CLIENT_ID))
            config.revision += 1
        provider = config.active_provider
        if provider["kind"] == "keycloak" and provider["issuer"] == settings.KEYCLOAK_ISSUER:
            # This is an explicit migration of the known original local realm,
            # never an email-based or cross-tenant account match.
            for user in db.query(User).filter(User.keycloak_id.isnot(None)).all():
                if user.keycloak_id not in {
                    f"00000000-0000-4000-8000-{i:012d}" for i in range(1, 6)
                }:
                    continue
                if not find_identity(db, provider, user.keycloak_id):
                    new_identity(db, provider, user.keycloak_id, user)
        db.commit()


if __name__ == "__main__":
    initialize()
