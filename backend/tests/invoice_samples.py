"""Synthetic organizations, example.org addresses and a KoSIT dummy IBAN.

The phone number belongs to the Bundesnetzagentur's reserved Berlin range
for media productions (030 23125 000–999). Never use real contact details.
"""


def enable_test_mailbox(db):
    """Provide an active sender to tests that queue mail without a network."""
    from core.config import settings
    from models.mailbox import MailboxConfiguration
    row = db.get(MailboxConfiguration, 1)
    if row is None:
        row = MailboxConfiguration(id=1)
        db.add(row)
    row.active = dict(kind='imap_smtp', outgoing_enabled=True, incoming_enabled=False,
                      address=settings.SENDER_EMAIL, transport_key='test-smtp')


def invoice_data(**changes):
    data = dict(
        rechnungsnummer="DEMO-2026-001",
        rechnungsdatum="2026-10-20",
        faelligkeitsdatum="2026-11-03",
        waehrung="EUR",
        lieferant_name="Beispielverein e.V.",
        lieferant_adresse="Musterstraße 1",
        lieferant_plz="12345",
        lieferant_ort="Musterstadt",
        lieferant_land="DE",
        lieferant_email="rechnung@example.org",
        lieferant_kontakt_name="Rechnungsstelle",
        lieferant_telefon="+49 30 23125 000",
        steuernummer="000/000/00000",
        lieferant_id="MUSTER-SELLER",
        kunde_name="Beispielkunde GmbH",
        kunde_adresse="Beispielweg 2",
        kunde_plz="54321",
        kunde_ort="Beispielstadt",
        kunde_land="DE",
        kunde_email="kunde@example.org",
        kundennummer="04011000-12345-03",
        iban="DE79000000001234567890",
        kontoname="Beispielverein e.V.",
        leistung_beginn="2026-10-01",
        leistung_ende="2026-10-15",
        posten=[
            dict(
                positionsnummer="1",
                beschreibung="Sanitätsdienst – Beispiel",
                menge="2.5",
                einheit="HUR",
                einzelpreis_netto="40.00",
                umsatzsteuersatz="19",
                steuerkategorie="S",
            )
        ],
    )
    data.update(changes)
    return data


def sectioned_invoice_data(**changes):
    data = invoice_data(**changes)
    base = data['posten'][0]
    data['posten'] = [
        {**base, 'positionsnummer': '1', 'beschreibung': 'Miete Gruppenhaus', 'menge': '2', 'einheit': 'DAY', 'einzelpreis_netto': '300', 'abschnitt_id': 'house', 'abschnitt': 'Hausvermietung'},
        {**base, 'positionsnummer': '2', 'beschreibung': 'Endreinigung', 'menge': '1', 'einheit': 'H87', 'einzelpreis_netto': '120', 'abschnitt_id': 'house', 'abschnitt': 'Hausvermietung'},
        {**base, 'positionsnummer': '3', 'beschreibung': 'Betreuung vor Ort', 'menge': '4', 'einheit': 'HUR', 'einzelpreis_netto': '45', 'abschnitt_id': 'staff', 'abschnitt': 'Personalkosten'},
    ]
    return data


def mock_generated(doc, format_):
    """Transport fixture only; real conformance is covered by validation_tests."""
    import base64
    import hashlib
    from core.invoice_xml import cii, ubl
    from tests.test_document_processing import pdf_with_xml

    hybrid = format_ == 'zugferd'
    xml = cii(doc) if hybrid else ubl(doc)
    pdf = pdf_with_xml(xml)
    return {
        "generated": True,
        "format": format_,
        "xml_base64": base64.b64encode(xml).decode(),
        "pdf_base64": base64.b64encode(pdf).decode(),
        "xml_sha256": hashlib.sha256(xml).hexdigest(),
        "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
        "pruefbericht": {
            "status": "gueltig",
            "scope": "hybrid_pdf" if hybrid else "xml",
            "input_sha256": hashlib.sha256(pdf if hybrid else xml).hexdigest(),
            "pdfa_valid": True if hybrid else None,
            "xml_valid": True,
            "report_sha256": "a" * 64,
            "validator_manifest_sha256": "b" * 64,
        },
    }
