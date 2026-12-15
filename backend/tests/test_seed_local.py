"""Exercise the documented first and repeated imports on a disposable database."""
import unittest
from decimal import Decimal
from unittest.mock import patch

from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import seed_document_demo, seed_local
from core.config import settings
from database import Base
from models import registry  # noqa: F401
from models.budget import Budget
from models.identity import AppConfiguration
from models.invoice import Invoice
from models.letterhead import InvoiceLetterhead
from models.organizational_unit import OrganizationalUnit
from models.user import User
from process_fixture import install
from tests.invoice_samples import invoice_data


class LocalDemoTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine, autoflush=False)
        self.enterContext(patch.object(settings, "LOCAL_DEMO_MODE", True))
        self.enterContext(patch.object(settings, "KEYCLOAK_REALM", "DRK-local"))
        self.enterContext(patch.object(settings, "CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode()))
        self.sessions = sessions
        self.enterContext(patch.object(seed_local, "SessionLocal", sessions))
        self.enterContext(patch.object(seed_document_demo, "SessionLocal", sessions))
        self.enterContext(patch.object(settings, "MAIL_ENABLED", True))
        self.enterContext(patch.object(settings, "SMTP_HOST", "mailpit"))
        self.enterContext(patch("app.identity_bootstrap.initialize"))

    def test_seed_before_and_after_activation_books_each_amount_once(self):
        seed_local.seed()
        with self.sessions() as db:
            self.assertEqual(db.query(Invoice).count(), 0)
            self.assertEqual(db.query(Budget).count(), 2)
            root = db.query(OrganizationalUnit).filter_by(name="Lokaler Testverein").one()
            self.assertTrue(root.voted)
            install(db, db.query(User).filter_by(username="admin").one().id, policy=3)
            db.commit()

        for _ in range(2):
            seed_local.seed()
            with self.sessions() as db:
                self.assertEqual(db.query(Invoice).count(), 3)
                for unit, remaining, outgoing in [
                    ("Test-Bereitschaft", "9881.00", "238.00"),
                    ("Test-Jugend", "9940.50", "0.00"),
                ]:
                    budget = db.query(Budget).filter_by(name=f"Testbudget {unit} 2026").one()
                    self.assertEqual(budget.remaining_amount, Decimal(remaining))
                    self.assertEqual(budget.outgoing_amount, Decimal(outgoing))

    def test_smoke_checks_reject_custom_document_data_and_keep_existing_profile(self):
        with self.sessions() as db:
            db.add(AppConfiguration(id=1))
            db.commit()
        seed_document_demo.run()
        seed_document_demo.check_smoke_environment()
        with self.sessions() as db:
            config = seed_document_demo.get_configuration(db)
            custom = dict(config.organization["issuer"], lieferant_email="custom@example.org")
            config.organization = {**config.organization, "issuer": custom}
            db.commit()
        seed_document_demo.run()
        with self.assertRaisesRegex(RuntimeError, "Beispielverein"):
            seed_document_demo.check_smoke_environment()
        with self.sessions() as db:
            config = seed_document_demo.get_configuration(db)
            self.assertEqual(config.organization["issuer"], custom)
            config.organization = {**config.organization, "issuer": seed_document_demo.demo_issuer()}
            db.add(InvoiceLetterhead(id=1, layout={}, active={"revision": 1}))
            db.commit()
        with self.assertRaisesRegex(RuntimeError, "Briefkopf"):
            seed_document_demo.check_smoke_environment()

    def test_sample_contacts_and_payment_data_are_synthetic(self):
        data = invoice_data()
        self.assertEqual(data["lieferant_kontakt_name"], "Rechnungsstelle")
        self.assertEqual(data["lieferant_telefon"], "+49 30 23125 000")
        self.assertEqual(data["steuernummer"], "000/000/00000")
        self.assertEqual(data["iban"], "DE79000000001234567890")
        for field in ("lieferant_email", "kunde_email"):
            self.assertTrue(data[field].endswith("@example.org"))
