"""Operator-only recovery after loss of the configured identity provider."""
import argparse

from core.browser_sessions import get_configuration
from core.config import settings
from core.provisioning import security_event
from database import SessionLocal
from models.identity import BrowserSession, LoginAttempt
from models import registry  # noqa: F401


def main():
    parser = argparse.ArgumentParser(description=(
        "Anmeldung zurücksetzen; alle App-Sitzungen enden. Benutzer, Identitäten und Rechnungen bleiben erhalten."))
    parser.add_argument("--confirm-url", required=True, help="Exakte APP_PUBLIC_URL der betroffenen Installation")
    parser.add_argument("--reset-login", action="store_true", required=True)
    args = parser.parse_args()
    if args.confirm_url != settings.APP_PUBLIC_URL:
        raise SystemExit("Installationsadresse stimmt nicht überein.")
    if settings.LOCAL_DEMO_MODE:
        raise SystemExit("Für Demo-Installationen wird der lokale Anbieter automatisch übernommen.")
    if len(settings.SETUP_TOKEN) < 32:
        raise SystemExit("Zuerst einen neuen zufälligen SETUP_TOKEN mit mindestens 32 Zeichen konfigurieren.")
    with SessionLocal() as db:
        config = get_configuration(db, locked=True)
        security_event(db, "identity.provider_reset", actor_type="operator",
                       provider_key=config.active_provider["key"] if config.active_provider else None)
        config.active_provider = None
        config.candidate_provider = None
        config.revision += 1
        db.query(BrowserSession).delete()
        db.query(LoginAttempt).delete()
        db.commit()
    print("Anmeldung zurückgesetzt. Ersteinrichtung mit dem neuen Einrichtungsschlüssel öffnen.")


if __name__ == "__main__":
    main()
