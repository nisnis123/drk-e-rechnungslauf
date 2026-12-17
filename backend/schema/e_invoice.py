"""
Pydantic-Schemas für den Rechnungseingang und die Verarbeitung von E-Rechnungen.
Definiert Datenstrukturen für die API-Kommunikation bei der In-Memory-Verarbeitung von E-Rechnungs-PDFs.
"""
from datetime import date
from typing import Optional, List, Literal
from pydantic import BaseModel, ConfigDict, Field


# Basisschema für die Rechnungspositionen
class RechnungsPostenMetadaten(BaseModel):
    """Basisschema für eine einzelne Position innerhalb der extrahierten Rechnungsdaten."""
    model_config = ConfigDict(allow_inf_nan=False, str_max_length=10000)
    positionsnummer: Optional[str] = Field(None, description="Positionsnummer.")
    beschreibung: Optional[str] = Field(None, description="Beschreibung des Artikels/Dienstleistung.")
    artikelname: str | None = Field(None, description="Von der Beschreibung abweichender Artikelname (BT-153).")
    artikelnummer: str | None = Field(None, description="Artikelnummer des Verkäufers (BT-155).")
    menge: Optional[float] = Field(None, description="Menge.")
    einheit: Optional[str] = Field(None, description="Einheit der Menge.")
    einzelpreis_netto: Optional[float] = Field(None, description="Nettopreis pro Einheit.")
    rabatt_prozent: Optional[float] = Field(None, description="Rabatt in Prozent.")
    positions_gesamtpreis_netto: Optional[float] = Field(None, description="Nettogesamtpreis für Position.")
    umsatzsteuersatz: Optional[float] = Field(None, description="Umsatzsteuersatz in Prozent.")
    umsatzsteuerbetrag_position: Optional[float] = Field(None, description="Umsatzsteuerbetrag für Position.")
    steuerkategorie: Optional[str] = None

class RechnungsText(BaseModel):
    text: str = Field(max_length=10000)
    betreff_code: str | None = Field(None, max_length=10000)


class Skontostaffel(BaseModel):
    tage: int = Field(gt=0, le=9999)
    prozent: str = Field(max_length=6)
    basisbetrag: str | None = Field(None, max_length=19)
    frist: date | None = None
    abzug: str | None = Field(None, max_length=19)
    zahlbetrag: str | None = Field(None, max_length=19)


# Basisschema für die Rechnungsmetadaten
class RechnungsMetadaten(BaseModel):
    """Schema für die extrahierten Metadaten aus einer E-Rechnung."""
    model_config = ConfigDict(allow_inf_nan=False, str_max_length=10000)
    zahlungsart_codes: list[str | None] = Field(default_factory=list, max_length=1000)
    rechnungsnummer: Optional[str] = Field(None, description="Rechnungsnummer.")
    rechnungsdatum: Optional[date] = Field(None, description="Ausstellungsdatum.")
    faelligkeitsdatum: Optional[date] = Field(None, description="Fälligkeitsdatum.")
    lieferant_name: Optional[str] = Field(None, description="Name des Lieferanten.")
    kunde_name: Optional[str] = Field(None, description="Name des Kunden.")
    waehrung: Optional[str] = Field(None, description="Währungscode (z.B. EUR).")
    gesamtbetrag_netto: Optional[float] = Field(None, description="Gesamter Nettobetrag.")
    gesamtbetrag_brutto: Optional[float] = Field(None, description="Gesamter Bruttobetrag.")
    gesamt_umsatzsteuerbetrag: Optional[float] = Field(None, description="Summe Umsatzsteuer.")
    iban: Optional[str] = Field(None, description="IBAN Zahlungsempfänger.")
    bic: Optional[str] = Field(None, description="BIC Zahlungsempfänger.")
    bankname: Optional[str] = Field(None, description="Bankname Zahlungsempfänger.")
    kontoname: Optional[str] = Field(None, description="kontoname Zahlungsempfänger.")
    posten: List[RechnungsPostenMetadaten] = Field(default_factory=list, max_length=1000, description="Liste der Rechnungspositionen.")
    extraktions_quelle: Optional[str] = Field(None, description="Quelle der Daten (z.B. 'ZUGFeRD XML').")
    lieferant_adresse: Optional[str] =Field(None, description="Adresse des Lieferanten.")
    lieferant_plz: Optional[str] = Field(None, description="Postleitzahl des Lieferanten.")
    lieferant_ort: Optional[str] = Field(None, description="Ort des Lieferanten.")
    lieferant_land: Optional[str] = Field(None, description="Land des Lieferanten.")
    kunde_adresse: Optional[str] = Field(None, description="Adresse des Kunden.")
    kunde_plz: Optional[str] = Field(None, description="Postleitzahl des Kunden.")
    kunde_ort: Optional[str] = Field(None, description="Ort des Kunden.")
    kunde_land: Optional[str] = Field(None, description="Land des Kunden.")
    ust_idnr: Optional[str] = Field(None, description="USt-IdNr des Lieferanten.")
    leistung_beginn: Optional[date] = Field(None, description="Beginn des Leistungszeitraums.")
    leistung_ende: Optional[date] = Field(None, description="Ende des Leistungszeitraums.")
    skonto_prozent: Optional[float] = Field(None, description="Skontoprozentsatz.")
    skonto_tage: Optional[int] = Field(None, description="Anzahl der Tage für Skonto.")
    skontostaffeln: list[Skontostaffel] = Field(default_factory=list, max_length=400)
    zahlungsbedingung_text: Optional[str] = Field(None, description="Textuelle Beschreibung der Zahlungsbedingungen.")
    zahlbetrag: Optional[float] = Field(None, description="Zu zahlender Bruttobetrag (PayableAmount)")
    steuernummer: Optional[str] = Field(None, description="Steuernummer des Lieferanten.")
    lieferant_email: Optional[str] = Field(None, description="E-Mail des Lieferanten.")
    kunde_email: Optional[str] = Field(None, description="E-Mail des Kunden.")
    kunde_kontakt_name: str | None = None
    kunde_telefon: str | None = None
    kunde_kontakt_email: str | None = None
    betreff: Optional[str] = Field(None, description="Betreff der Rechnung.")
    rechnungstexte: list[RechnungsText] = Field(default_factory=list, max_length=100, description="Freitexte zur Rechnung (BT-22) mit optionalem Betreffcode (BT-21).")
    kundennummer: Optional[str] = Field(None, description="Käuferreferenz (BT-10).")
    bestellnummer: Optional[str] = Field(None, description="Bestellnummer (BT-13).")
    lieferant_id: Optional[str] = Field(None, description="Eindeutige Lieferanten-ID (PartyIdentification).")
    lieferant_kontakt_name: Optional[str] = Field(None, description="Name des Ansprechpartners beim Lieferanten.")
    lieferant_telefon: Optional[str] = Field(None, description="Telefonnummer des Lieferanten.")
    dokumenttyp: Optional[str] = None
    bezugsrechnung: str | None = None
    bezugsrechnungsdatum: date | None = None
    bezugsrechnungen: list[dict[str, str | None]] = Field(default_factory=list, max_length=1000)
    profil_id: Optional[str] = None
    prozess_id: Optional[str] = None
    lieferant_endpoint: Optional[str] = None
    lieferant_endpoint_scheme: Optional[str] = None
    kunde_endpoint: Optional[str] = None
    kunde_endpoint_scheme: Optional[str] = None
    
class ValidierungsHinweis(BaseModel):
    severity: Literal["error", "warning", "information", "fatal", "exception"]
    code: str = Field(max_length=100)
    message: str = Field(max_length=1000)
    location: Optional[str] = Field(None, max_length=1000)


class DokumentPruefbericht(BaseModel):
    status: Literal["gueltig", "ungueltig", "nicht_unterstuetzt", "fehler"]
    engine: Optional[str] = None
    engine_version: Optional[str] = None
    rules_version: Optional[str] = None
    input_sha256: Optional[str] = Field(None, pattern=r"^[a-f0-9]{64}$")
    report_sha256: Optional[str] = Field(None, pattern=r"^[a-f0-9]{64}$")
    validator_manifest_sha256: Optional[str] = Field(None, pattern=r"^[a-f0-9]{64}$")
    checked_at: Optional[str] = None
    scope: Optional[Literal["xml", "hybrid_pdf"]] = None
    profile: Optional[str] = None
    partial_profile: bool = False
    scenario: Optional[str] = None
    xml_valid: Optional[bool] = None
    pdfa_valid: Optional[bool] = None
    pdfa_flavour: Optional[str] = None
    issues: List[ValidierungsHinweis] = Field(default_factory=list, max_length=100)
    issue_count: Optional[int] = None
    issues_truncated: bool = False
    embedded_xml_report: Optional['DokumentPruefbericht'] = None


# Antwortschema für den einzelnen Endpunkt
class ERechnungVerarbeitungAntwort(BaseModel):
    """
    Antwortschema für die Verarbeitung einer hochgeladenen Rechnungsdatei.
    Enthält den Status der Verarbeitung und optional die extrahierten Metadaten.
    """
    original_dateiname: str = Field(..., description="Originalname der hochgeladenen Datei.")
    verarbeitungs_status: str = Field(..., description="Status der E-Rechnungsverarbeitung (z.B. 'erfolgreich_extrahiert', 'keine_e_rechnung_erkannt').")
    nachricht: str = Field(..., description="Eine beschreibende Nachricht zum Ergebnis der Verarbeitung.")
    metadaten: Optional[RechnungsMetadaten] = Field(None, description="Die extrahierten Rechnungsmetadaten, falls erfolgreich.")
    erkannter_typ: Optional[str] = Field(None, description="Typ der erkannten E-Rechnung (z.B. ZUGFeRD oder XRechnung), falls zutreffend.")
    validierungs_status: Literal["nicht_geprueft", "gueltig", "ungueltig"] = "nicht_geprueft"
    xml_sha256: Optional[str] = None
    pruefbericht: Optional[DokumentPruefbericht] = None
