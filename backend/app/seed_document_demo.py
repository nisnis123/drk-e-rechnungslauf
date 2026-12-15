"""Explicit local-demo issuer only. Never apply examples to a production setup."""

from core.config import settings
from core.browser_sessions import get_configuration
from core.invoice_document import IssuerProfile
from core.provisioning import security_event
from core.mailbox_state import transport
from core.outgoing import OutgoingSettings, settings_for
from models.letterhead import InvoiceLetterhead
from database import SessionLocal
from models import registry  # noqa: F401
from tests.invoice_samples import invoice_data


def demo_issuer():
    sample = invoice_data()
    return IssuerProfile.model_validate(
        {key: sample[key] for key in IssuerProfile.model_fields if key in sample}
    ).model_dump(mode="json")


def check_smoke_environment():
    """Reject custom data before any smoke test creates or saves a document."""
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != "DRK-local":
        raise RuntimeError("Die Belegtests sind nur in der lokalen Demo erlaubt.")
    with SessionLocal() as db:
        if settings.SMTP_HOST != "mailpit" or not settings.MAIL_ENABLED or transport(db) is not None:
            raise RuntimeError("Die Belegtests benötigen Mailpit und ein inaktives Rechnungspostfach.")
        config = get_configuration(db)
        if config.organization.get("issuer") != demo_issuer():
            raise RuntimeError("Die Belegtests erfordern den unveränderten Beispielverein aus app.seed_document_demo.")
        letterhead = db.get(InvoiceLetterhead, 1)
        if letterhead and letterhead.active:
            raise RuntimeError("Die Belegtests dürfen keinen individuellen Briefkopf übernehmen.")
        if settings_for(config) != OutgoingSettings():
            raise RuntimeError("Die Belegtests erfordern die Standardeinstellungen für Ausgangsrechnungen.")


def run():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != "DRK-local":
        raise RuntimeError("Nur in der lokalen Demo erlaubt.")
    with SessionLocal() as db:
        config = get_configuration(db, locked=True)
        if config.organization.get("issuer"):
            print("Vorhandene Rechnungsstellerdaten unverändert.")
            return
        config.organization = {**config.organization, "issuer": demo_issuer()}
        config.revision += 1
        security_event(
            db,
            "issuer.demo_initialized",
            actor_type="operator",
            details={"synthetic": True},
        )
        db.commit()
        print(
            "Synthetischer Beispielverein eingerichtet; keine echten Kontodaten, Rechnungen oder Buchungen angelegt."
        )


if __name__ == "__main__":
    run()
