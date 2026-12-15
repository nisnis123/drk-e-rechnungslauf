"""Reproducible local rule examples using actual validated XML and the signed workflow."""
import asyncio
from uuid import NAMESPACE_URL, uuid5

from api.invoices import create_invoice_record
from core.browser_sessions import get_configuration, utcnow
from core.config import settings
from core.incoming_documents import check_incoming
from core.invoice_document import InvoiceDocument
from core.invoice_xml import ubl
from core.local_ai import candidate_budgets
from core.mailbox_rules import RuleInput, rule_conflict
from core.provisioning import security_event
from database import SessionLocal
from models import registry  # noqa: F401
from models.budget import Budget
from models.invoice import Invoice
from models.mailbox import InboxRule, MailboxConfiguration
from models.user import User
from schema.invoice import InvoiceCreate
from tests.invoice_samples import invoice_data


EXAMPLES = (
    ("Test-Bereitschaft", "Mobilfunk", "DEMO-MOBIL-042", "DEMO-FUNK-026"),
    ("Test-Jugend", "Jugendfreizeit", None, "DEMO-JUGEND-026"),
    ("Test-Bereitschaft", "Fortbildung", "DEMO-KURS-301", "DEMO-KURSE-026"),
)


async def documents():
    for index, (unit, topic, order, buyer) in enumerate(EXAMPLES, 1):
        number = f"DEMO-REGEL-{index:03d}"
        sample = invoice_data(rechnungsnummer=number, kundennummer=buyer, bestellnummer=order,
                              lieferant_id=f"DEMO-L{index}", lieferant_name=f"Demo {topic} GmbH",
                              rechnungsdatum="2026-12-15", faelligkeitsdatum="2026-12-29",
                              leistung_beginn="2026-12-01", leistung_ende="2026-12-14")
        sample["posten"][0].update(menge="1", einzelpreis_netto=str(index),
                                    beschreibung=f"DEMO {topic} – keine echte Forderung")
        content = ubl(InvoiceDocument(**sample))
        checked = await check_incoming(content, number + ".xml")
        if (not checked.structured or checked.metadata.get("bestellnummer") != order or
                checked.metadata.get("kundennummer") != buyer):
            raise RuntimeError(f"Dokumentprüfung für {number} fehlgeschlagen.")
        yield unit, topic, checked


async def seed():
    if not settings.LOCAL_DEMO_MODE or settings.KEYCLOAK_REALM != "DRK-local":
        raise RuntimeError("Die Regelbeispiele sind nur in der lokalen Demo zulässig.")
    examples = [item async for item in documents()]
    with SessionLocal() as db:
        get_configuration(db, locked=True)
        if getattr(db.get(MailboxConfiguration, 1), "active", None):
            raise RuntimeError("Die Demo erfordert ein Testsystem ohne aktives Rechnungspostfach.")
        actor = db.query(User).filter_by(username="secretary", is_active=True).one()
        for unit, topic, checked in examples:
            budget = candidate_budgets(db).filter(Budget.name == f"Testbudget {unit} 2026").one()
            number = checked.metadata["rechnungsnummer"]
            invoice = db.query(Invoice).filter_by(invoice_number=number).one_or_none()
            if invoice is None:
                submitted = InvoiceCreate(invoice_number=number, is_outgoing=False, budget_id=budget.id,
                    description=f"DEMO · {topic} · Zuordnungsregel", amount=checked.suggested()["amount"],
                    notes="Nur für lokale Tests. Keine echte Forderung. Keine Zahlung ausführen.")
                record = checked.record(submitted, None)
                invoice = create_invoice_record(db, record, actor.id, True, **checked.persistence(None, record))
            elif invoice.xml_blob != checked.xml:
                raise RuntimeError(f"{number} ist bereits anderweitig vergeben.")
            print(number, invoice.id)
            if topic == "Mobilfunk":
                continue  # Available for creating a new rule straight from the workflow.
            key = str(uuid5(NAMESPACE_URL, "https://example.org/local-demo/rules/" + number))
            if db.get(InboxRule, key):
                continue  # Preserve manual edits on repeat runs.
            criteria = ({"buyer_reference": checked.metadata["kundennummer"]} if topic == "Jugendfreizeit"
                        else {"order_reference": checked.metadata["bestellnummer"],
                              "seller_id": checked.metadata["lieferant_id"]})
            value = RuleInput(budget_id=budget.id, label="Demo · " + topic,
                              active=topic == "Jugendfreizeit", **criteria)
            fields = value.conditions()
            if rule_conflict(db, value, fields) or db.query(InboxRule).count() >= 200:
                raise RuntimeError("Beispielregel kollidiert mit dem lokalen Bestand.")
            db.add(InboxRule(id=key, budget_id=budget.id, label=value.label, active=value.active,
                             version=1, created_at=utcnow(), **fields))
            security_event(db, "inbox.rule_saved", actor_type="operator", target_id=key,
                           details={"budget_id": budget.id, "active": value.active, "demo": True})
            db.flush()
        db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
