"""Explicit local-demo issuer only. Never apply examples to a production setup."""

from core.config import settings
from core.browser_sessions import get_configuration
from core.invoice_document import IssuerProfile
from core.provisioning import security_event
from database import SessionLocal
from models import registry  # noqa: F401
from tests.invoice_samples import invoice_data


def run():
    if not settings.LOCAL_DEMO_MODE:
        raise RuntimeError("Nur in der lokalen Demo erlaubt.")
    with SessionLocal() as db:
        config = get_configuration(db, locked=True)
        if config.organization.get("issuer"):
            print("Vorhandene Rechnungsstellerdaten unverändert.")
            return
        sample = invoice_data()
        profile = IssuerProfile(
            **{key: sample[key] for key in IssuerProfile.model_fields if key in sample}
        )
        config.organization = {
            **config.organization,
            "issuer": profile.model_dump(mode="json"),
        }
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
