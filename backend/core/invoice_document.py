"""Exact, explicit source data shared by outgoing XML and PDF generation.

No organization, bank account or tax treatment is supplied implicitly. Keep this
module independent of application settings, credentials and the database.
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from operator import attrgetter
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from email_validator import EmailNotValidError, validate_email
from core.bank_validation import optional_iban

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2, allow_inf_nan=False)]
Nonnegative = Annotated[Money, Field(ge=0)]
Precise = Annotated[
    Decimal, Field(max_digits=18, decimal_places=6, allow_inf_nan=False, ge=0)
]
Quantity = Annotated[Decimal, Field(max_digits=18, decimal_places=6, allow_inf_nan=False)]
Rate = Annotated[
    Decimal, Field(max_digits=5, decimal_places=2, allow_inf_nan=False, ge=0, le=100)
]
CENT = Decimal("0.01")
ZERO = Decimal(0)
TAX_CATEGORIES = Literal["S", "Z", "E", "AE", "K", "G", "O"]


def rounded(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def decimal_text(value):
    return format(value, "f")


def tax_reason_text(category, reason):
    if not reason:
        return None
    if category == "AE":
        label = "Steuerschuldnerschaft des Leistungsempfängers"
        if reason.casefold() == "reverse charge":
            return label
        return reason if reason.startswith(label) else f"{label} ({reason})"
    if category == "O":
        if reason.casefold().startswith("nicht steuerbar"):
            return reason
        return f"Nicht steuerbar nach {reason}" if reason.startswith("§") else f"Nicht steuerbar – {reason}"
    if category == "E" and reason == "§ 19 Abs. 1 UStG":
        return f"Steuerbefreiung für Kleinunternehmer nach {reason}"
    if reason.startswith("§"):
        return f"Steuerbefreit nach {reason}"
    if reason.casefold().startswith(("steuerfrei", "steuerbefreit", "steuerbefreiung", "umsatzsteuerbefreit")):
        return reason
    return f"Steuerbefreit – {reason}"


def shared_tax_reason(lines):
    reasons = {tax_reason_text(line.steuerkategorie, line.steuerbefreiungsgrund) for line in lines}
    return reasons.pop() if len(reasons) == 1 else None


def position_groups(lines):
    """Keep document order and the distinct identities of equally named sections."""
    for _, positions in groupby(lines, key=attrgetter("abschnitt_id")):
        group = list(positions)
        yield group[0].abschnitt, group, sum((line.net for line in group), ZERO)


class DocumentModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        str_max_length=2000,
        allow_inf_nan=False,
    )

    @field_validator("*", mode="before")
    @classmethod
    def no_xml_control_characters(cls, value):
        if isinstance(value, str) and any(
            (ord(c) < 32 and c not in "\t\n\r") or ord(c) in (0xFFFE, 0xFFFF)
            for c in value
        ):
            raise ValueError("Nicht erlaubte Steuerzeichen.")
        return value


class InvoiceLine(DocumentModel):
    abschnitt_id: str | None = Field(None, min_length=1, max_length=36)
    abschnitt: str | None = Field(None, min_length=1, max_length=200)
    positionsnummer: str = Field(min_length=1, max_length=20)
    beschreibung: str = Field(min_length=1, max_length=1000)
    menge: Quantity
    einheit: str = Field(pattern=r"^[A-Z0-9]{1,3}$")
    einzelpreis_netto: Precise
    rabatt_prozent: Rate = ZERO
    rabatt_betrag: Nonnegative = ZERO
    umsatzsteuersatz: Rate
    steuerkategorie: TAX_CATEGORIES
    steuerbefreiungsgrund: str | None = Field(None, max_length=250)
    positions_gesamtpreis_netto: Money | None = None
    umsatzsteuerbetrag_position: Money | None = None

    @field_validator(
        "menge", "einzelpreis_netto", "rabatt_prozent", "rabatt_betrag",
        "umsatzsteuersatz", "positions_gesamtpreis_netto", "umsatzsteuerbetrag_position",
        mode="before",
    )
    @classmethod
    def decimal_separator(cls, value):
        # The editor accepts either decimal separator, without grouping. Keep
        # strings exact; Decimal validation still enforces precision and bounds.
        return value.replace(",", ".") if isinstance(value, str) else value

    @model_validator(mode="after")
    def consistent(self):
        if bool(self.abschnitt_id) != bool(self.abschnitt):
            raise ValueError('Ein Rechnungsabschnitt benötigt Kennung und Überschrift.')
        if not self.menge:
            raise ValueError("Die Menge darf nicht null sein.")
        if self.rabatt_betrag and self.rabatt_prozent:
            raise ValueError("Rabatt bitte entweder als Betrag oder in Prozent angeben.")
        if self.rabatt_betrag > abs(self.base):
            raise ValueError("Der Rabatt darf den Positionsbetrag nicht überschreiten.")
        if self.steuerkategorie == "S" and self.umsatzsteuersatz <= 0:
            raise ValueError("Standardsteuer benötigt einen positiven Steuersatz.")
        if self.steuerkategorie != "S" and self.umsatzsteuersatz != 0:
            raise ValueError("Diese Steuerkategorie benötigt den Steuersatz 0.")
        if (
            self.steuerkategorie in {"E", "AE", "K", "G", "O"}
            and not self.steuerbefreiungsgrund
        ):
            raise ValueError("Die gewählte Steuerkategorie benötigt eine Begründung.")
        if self.steuerkategorie in {"S", "Z"} and self.steuerbefreiungsgrund:
            raise ValueError(
                "Diese Steuerkategorie erlaubt keine Steuerbefreiungsbegründung."
            )
        if (
            self.positions_gesamtpreis_netto is not None
            and self.positions_gesamtpreis_netto != self.net
        ):
            raise ValueError(
                "Der Positionsbetrag stimmt nicht mit Menge, Preis und Rabatt überein."
            )
        # VAT is rounded per tax group, not summed from independently rounded
        # line tax amounts. A supplied line estimate must still be consistent.
        if (
            self.umsatzsteuerbetrag_position is not None
            and self.umsatzsteuerbetrag_position
            != rounded(self.net * self.umsatzsteuersatz / 100)
        ):
            raise ValueError("Der Steuerbetrag der Position stimmt nicht überein.")
        return self

    @property
    def base(self):
        return rounded(self.menge * self.einzelpreis_netto)

    @property
    def allowance(self):
        value = self.rabatt_betrag or rounded(abs(self.base) * self.rabatt_prozent / 100)
        return -value if self.menge < 0 else value

    @property
    def net(self):
        return self.base - self.allowance

    @property
    def has_discount(self):
        return bool(self.rabatt_betrag or self.rabatt_prozent)

    @property
    def display_discount(self) -> tuple[Literal["amount", "percent"], Decimal]:
        if self.rabatt_betrag:
            return "amount", self.rabatt_betrag
        return "percent", self.rabatt_prozent


class IssuerProfile(DocumentModel):
    lieferant_name: str = Field(min_length=1, max_length=200)
    lieferant_adresszusatz: str | None = Field(None, max_length=250)
    lieferant_adresse: str = Field(min_length=1, max_length=250)
    lieferant_plz: str = Field(min_length=1, max_length=20)
    lieferant_ort: str = Field(min_length=1, max_length=100)
    lieferant_land: str = Field(pattern=r"^[A-Z]{2}$")
    lieferant_email: str | None = Field(None, max_length=254)
    lieferant_kontakt_name: str | None = Field(None, max_length=100)
    lieferant_telefon: str | None = Field(None, max_length=50)
    lieferant_endpoint: str | None = Field(None, max_length=200)
    lieferant_endpoint_scheme: str | None = Field(None, max_length=10)
    lieferant_id: str | None = Field(None, max_length=100)
    ust_idnr: str | None = Field(None, max_length=50)
    steuernummer: str | None = Field(None, max_length=50)
    iban: str | None = Field(None, max_length=34)
    bic: str | None = Field(None, pattern=r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")
    kontoname: str | None = Field(None, max_length=200)
    bankname: str | None = Field(None, max_length=200)

    @field_validator("iban", mode="before")
    @classmethod
    def normalized_iban(cls, value):
        return optional_iban(value)

    @field_validator("lieferant_email", "kunde_email", check_fields=False)
    @classmethod
    def email(cls, value):
        if value is None:
            return None
        try:
            # Both Graph and SMTP use the same envelope. Domain names may use
            # IDNA; international local parts would require SMTPUTF8 support.
            return validate_email(value, check_deliverability=False, allow_smtputf8=False).ascii_email
        except EmailNotValidError:
            raise ValueError("Ungültige E-Mail-Adresse; der Teil vor @ muss ohne Umlaute sein.") from None

    @model_validator(mode="after")
    def identifiable(self):
        if not (self.lieferant_id or self.ust_idnr):
            raise ValueError(
                "Lieferantenkennung oder USt-ID zur eindeutigen Identifikation fehlt."
            )
        return self


class CreditAccount(DocumentModel):
    original: Money = Field(ge=0)
    previous_credits: Money = Field(ge=0)
    reduction: Money = Field(default=ZERO, ge=0)
    payments: Money = Field(ge=0)
    offsets: Money = Field(ge=0)
    settlements: Money = Field(ge=0)


class InvoiceDocument(IssuerProfile):
    rechnungsnummer: str = Field(min_length=1, max_length=100)
    rechnungsdatum: date
    faelligkeitsdatum: date | None = None
    dokumenttyp: Literal["380", "381", "384", "389"] = "380"
    korrekturart: Literal['teilgutschrift'] | None = None
    korrekturabrechnung: CreditAccount | None = None
    bezugsrechnung: str | None = Field(None, max_length=100)
    bezugsrechnungsdatum: date | None = None
    waehrung: str = Field(pattern=r"^[A-Z]{3}$")
    kunde_name: str = Field(min_length=1, max_length=200)
    kunde_adresszusatz: str | None = Field(None, max_length=250, description="Abteilung / Adresszusatz (BT-51)")
    kunde_adresse: str = Field(min_length=1, max_length=250)
    kunde_plz: str = Field(min_length=1, max_length=20)
    kunde_ort: str = Field(min_length=1, max_length=100)
    kunde_land: str = Field(pattern=r"^[A-Z]{2}$")
    kunde_email: str | None = Field(None, max_length=254)
    kunde_ust_idnr: str | None = Field(None, max_length=50)
    kunde_endpoint: str | None = Field(None, max_length=200)
    kunde_endpoint_scheme: str | None = Field(None, max_length=10)
    kundennummer: str | None = Field(
        None, max_length=100, description="Käuferreferenz / Leitweg-ID"
    )
    bestellnummer: str | None = Field(None, max_length=100)
    betreff: str | None = Field(None, max_length=500)
    einleitung: str | None = Field(None, max_length=5000, description="Anrede und Einleitung zur Rechnung (BT-22)")
    leistung_beginn: date | None = None
    leistung_ende: date | None = None
    lieferdatum: date | None = None
    lieferland: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    lieferadresse: str | None = Field(None, max_length=250)
    lieferplz: str | None = Field(None, max_length=20)
    lieferort: str | None = Field(None, max_length=100)
    zahlungsart: Literal["58", "30", "10"] = "58"
    zahlungsbedingung_text: str | None = Field(None, max_length=500)
    skonto_prozent: Rate = ZERO
    skonto_tage: int | None = Field(None, ge=1, le=365)
    vorausgezahlt: Money = ZERO
    rundungsbetrag: Money = Field(ZERO, ge=Decimal("-0.99"), le=Decimal("0.99"))
    gesamtbetrag_netto: Money | None = None
    gesamtbetrag_brutto: Money | None = None
    gesamt_umsatzsteuerbetrag: Money | None = None
    zahlbetrag: Money | None = None
    posten: list[InvoiceLine] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def consistent(self):
        section_ids, current = set(), None
        section_titles = {}
        for line in self.posten:
            if line.abschnitt_id != current:
                if line.abschnitt_id in section_ids:
                    raise ValueError('Die Positionen eines Abschnitts müssen aufeinander folgen.')
                if line.abschnitt_id:
                    section_ids.add(line.abschnitt_id)
                current = line.abschnitt_id
            if line.abschnitt_id:
                previous = section_titles.setdefault(line.abschnitt_id, line.abschnitt)
                if previous != line.abschnitt:
                    raise ValueError('Ein Abschnitt muss eine einheitliche Überschrift haben.')
        if self.dokumenttyp != "384" and (self.vorausgezahlt < 0 or any(p.menge < 0 for p in self.posten)):
            raise ValueError("Negative Mengen und Vorauszahlungen sind nur für Rechnungskorrekturen zulässig.")
        if len({p.positionsnummer for p in self.posten}) != len(self.posten):
            raise ValueError("Positionsnummern müssen eindeutig sein.")
        if self.faelligkeitsdatum and self.faelligkeitsdatum < self.rechnungsdatum:
            raise ValueError("Fälligkeit liegt vor dem Rechnungsdatum.")
        if bool(self.leistung_beginn) != bool(self.leistung_ende):
            raise ValueError("Leistungszeitraum benötigt Beginn und Ende.")
        if self.leistung_beginn and self.leistung_ende < self.leistung_beginn:
            raise ValueError("Leistungszeitraum ist vertauscht.")
        if any(
            [self.lieferadresse, self.lieferplz, self.lieferort, self.lieferland]
        ) and not all(
            [self.lieferadresse, self.lieferplz, self.lieferort, self.lieferland]
        ):
            raise ValueError(
                "Die Lieferanschrift benötigt Straße, Postleitzahl, Ort und Land."
            )
        if self.dokumenttyp in {"381", "384"} and not self.bezugsrechnung:
            raise ValueError(
                "Eine Gutschrift benötigt die Referenz der ursprünglichen Rechnung."
            )
        if self.dokumenttyp == '389':
            if self.bezugsrechnung or self.bezugsrechnungsdatum:
                raise ValueError('Die eigenständige Gutschrift darf keine Originalrechnung referenzieren.')
            if not (self.leistung_beginn or self.lieferdatum):
                raise ValueError('Für die Gutschrift fehlt das Leistungsdatum oder der Leistungszeitraum.')
            if self.payable <= 0 or self.gross <= 0:
                raise ValueError('Der Auszahlungsbetrag muss größer als null sein.')
        if self.korrekturart and (self.dokumenttyp != '381' or not self.bezugsrechnungsdatum or self.gross <= 0):
            raise ValueError('Eine Teilgutschrift benötigt einen positiven Betrag und Nummer und Datum der Originalrechnung.')
        if self.korrekturabrechnung and self.korrekturart != 'teilgutschrift':
            raise ValueError('Die Restbetragsberechnung gehört zu einer Teilgutschrift.')
        if self.zahlungsart in {"58", "30"} and not self.iban:
            raise ValueError("Für Überweisung ist die Kontoverbindung erforderlich.")
        if self.skonto_prozent and not self.skonto_tage:
            raise ValueError("Skonto benötigt eine Frist.")
        if self.payable > 0 and not (
            self.faelligkeitsdatum or self.zahlungsbedingung_text
        ):
            raise ValueError("Fälligkeit oder Zahlungsbedingungen fehlen.")
        if self.payable < 0 and self.dokumenttyp != "384":
            raise ValueError("Vorauszahlung ist höher als der Rechnungsbetrag.")
        if abs(self.gross) > Decimal("999999999999.99"):
            raise ValueError("Rechnungsbetrag überschreitet die zulässige Größe.")
        for field, value in [
            ("gesamtbetrag_netto", self.net),
            ("gesamtbetrag_brutto", self.gross),
            ("gesamt_umsatzsteuerbetrag", self.tax),
            ("zahlbetrag", self.payable),
        ]:
            supplied = getattr(self, field)
            if supplied is not None and supplied != value:
                raise ValueError(
                    f"{field}: Betrag stimmt nicht mit den berechneten Positionen überein."
                )
        for prefix in ["lieferant", "kunde"]:
            if bool(getattr(self, prefix + "_endpoint")) != bool(
                getattr(self, prefix + "_endpoint_scheme")
            ):
                raise ValueError("Elektronische Adresse benötigt Kennung und Schema.")
        categories = {p.steuerkategorie for p in self.posten}
        if not (self.lieferant_id or self.ust_idnr):
            raise ValueError(
                "Lieferantenkennung oder USt-ID zur eindeutigen Identifikation fehlt."
            )
        if "O" in categories and (
            len(categories) != 1 or self.ust_idnr or self.kunde_ust_idnr
        ):
            raise ValueError(
                "Nicht steuerbare Umsätze dürfen hier nicht mit anderen Steuerkategorien oder USt-IDs kombiniert werden."
            )
        if categories & {"AE", "K"} and not (self.kunde_ust_idnr and self.ust_idnr):
            raise ValueError(
                "Diese Steuerkategorie benötigt die USt-IDs beider Parteien."
            )
        if "K" in categories and not (
            self.lieferland and (self.lieferdatum or self.leistung_beginn)
        ):
            raise ValueError(
                "Innergemeinschaftliche Lieferung benötigt das tatsächliche Lieferland "
                "sowie Lieferdatum oder Leistungszeitraum."
            )
        if categories & {"S", "Z", "E", "G"} and not (
            self.ust_idnr or self.steuernummer
        ):
            raise ValueError("USt-ID oder Steuernummer des Rechnungsstellers fehlt.")
        # EN 16931 has one breakdown per VAT category and rate.
        # must never be silently merged into a different legal explanation.
        self.tax_groups
        return self

    @property
    def document_label(self):
        if self.korrekturart == 'teilgutschrift':
            return 'Teilgutschrift'
        return {'381': 'Gutschrift', '384': 'Stornorechnung',
                '389': 'Gutschrift nach § 14 UStG'}.get(self.dokumenttyp, 'Rechnung')

    @property
    def sender_party(self):
        return 'kunde' if self.dokumenttyp == '389' else 'lieferant'

    @property
    def recipient_party(self):
        return 'lieferant' if self.dokumenttyp == '389' else 'kunde'

    @property
    def invoice_note(self):
        # A single BT-22 also works for recipients outside Germany, where
        # Peppol disallows repeated document notes. Keep the subject separate
        # in our editable data and PDF, without inventing an XML extension.
        label = self.document_label if self.dokumenttyp == '389' else None
        return "\n\n".join(value for value in (label, self.betreff, self.einleitung, self.credit_account_note) if value) or None

    @property
    def credit_balance(self):
        if account := self.korrekturabrechnung:
            return account.original - account.reduction - account.previous_credits - self.gross - account.payments - account.offsets + account.settlements
        return None

    @property
    def credit_account_rows(self):
        if not (account := self.korrekturabrechnung):
            return []
        rows = [('Ursprünglicher Zahlbetrag', account.original),
                ('Skonto oder Kulanz', -account.reduction),
                ('Frühere Gutschriften', -account.previous_credits), ('Diese Teilgutschrift', -self.gross),
                ('Erfasste Zahlungen', -account.payments), ('Verrechnungen', -account.offsets),
                ('Bereits ausgeglichenes Guthaben', account.settlements)]
        if self.credit_balance < 0:
            rows.append(('Verbleibendes Guthaben', -self.credit_balance))
        return [(label, value) for label, value in rows if value or label == 'Ursprünglicher Zahlbetrag']

    @property
    def credit_account_result(self):
        residual = self.credit_balance
        if residual is None:
            return None
        return 'Noch zu zahlen', max(ZERO, residual)

    @property
    def credit_account_note(self):
        if self.credit_account_result is None:
            return None
        rows = [*self.credit_account_rows, self.credit_account_result]
        return 'Stand zum Belegdatum für die Originalrechnung ' + self.bezugsrechnung + ':\n' + '\n'.join(
            f'{label}: {value:.2f} {self.waehrung}' for label, value in rows)

    def endpoint(self, prefix):
        return (
            getattr(self, prefix + "_endpoint") or getattr(self, prefix + "_email"),
            getattr(self, prefix + "_endpoint_scheme") or "EM",
        )

    def require_xrechnung(self):
        if not self.kundennummer:
            raise ValueError("XRechnung benötigt eine Käuferreferenz / Leitweg-ID.")
        if not all(
            [self.lieferant_kontakt_name, self.lieferant_telefon, self.lieferant_email]
        ):
            party = 'Leistungserbringers' if self.dokumenttyp == '389' else 'Rechnungsstellers'
            raise ValueError(f'XRechnung benötigt Ansprechpartner, Telefon und E-Mail des {party}.')
        if not all(self.endpoint(p)[0] for p in ["lieferant", "kunde"]):
            raise ValueError(
                "XRechnung benötigt die elektronischen Adressen beider Parteien."
            )

    @property
    def tax_groups(self):
        groups = {}
        for line in self.posten:
            key = (line.steuerkategorie, line.umsatzsteuersatz)
            group = groups.setdefault(
                key,
                {
                    "category": key[0],
                    "rate": key[1],
                    "base": ZERO,
                    "reasons": {},
                },
            )
            if reason := tax_reason_text(line.steuerkategorie, line.steuerbefreiungsgrund):
                group["reasons"][reason] = group["reasons"].get(reason, ZERO) + line.net
            group["base"] += line.net
        result = []
        for group in groups.values():
            reasons = group.pop("reasons")
            reason = next(iter(reasons), None)
            if len(reasons) > 1:
                reason = "\n".join(f"{text} · {decimal_text(base)} {self.waehrung}" for text, base in reasons.items())
            result.append({**group, "reason": reason, "tax": rounded(group["base"] * group["rate"] / 100)})
        return result

    @property
    def shared_tax_reason(self):
        return shared_tax_reason(self.posten)

    @property
    def net(self):
        return sum((p.net for p in self.posten), ZERO)

    @property
    def tax(self):
        return sum((g["tax"] for g in self.tax_groups), ZERO)

    @property
    def gross(self):
        return self.net + self.tax

    @property
    def payable(self):
        return self.gross - self.vorausgezahlt + self.rundungsbetrag

    @property
    def display_terms(self):
        """Keep PDF and XML in sync, also for drafts from older editors."""
        text = self.zahlungsbedingung_text or ""
        if not self.skonto_prozent:
            return text
        # Recalculate the editor's generated line from the validated totals.
        text = re.sub(r"(?:^|\n)Mit Skonto überweisen Sie [\d.]+,\d{2} (?:€|[A-Z]{3})\.$", "", text)
        parts = [text]
        if not re.search(r"\bskonto", text, re.IGNORECASE):
            days = "1 Tag" if self.skonto_tage == 1 else f"{self.skonto_tage} Tagen"
            rate = f"{self.skonto_prozent:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            parts.append(f"Bei Zahlung innerhalb von {days} nach Rechnungsdatum können Sie {rate} % Skonto abziehen.")
        payable = self.payable
        if payable > 0 and self.dokumenttyp == "380":
            transfer = payable - rounded(payable * self.skonto_prozent / 100)
            amount = f"{transfer:,.2f}".translate(str.maketrans(".,", ",."))
            currency = "€" if self.waehrung == "EUR" else self.waehrung
            instruction = f"Mit Skonto überweisen Sie {amount} {currency}."
            if instruction not in text:
                parts.append(instruction)
        return "\n".join(filter(None, parts))

    @property
    def terms(self):
        result = self.display_terms
        if self.skonto_prozent:
            result += (
                ("\n" if result else "")
                + f"#SKONTO#TAGE={self.skonto_tage}#PROZENT={self.skonto_prozent:.2f}#\n"
            )
        return result or None


def cancellation_document(original: InvoiceDocument, number: str, issued: date):
    """Create an exact full reversal without changing the original document."""
    if original.dokumenttyp != '380':
        raise ValueError('Nur eine ursprüngliche Rechnung kann vollständig storniert werden.')
    data = original.model_dump(mode='json')
    data.update(rechnungsnummer=number, rechnungsdatum=issued.isoformat(), dokumenttyp='384',
        bezugsrechnung=original.rechnungsnummer, bezugsrechnungsdatum=original.rechnungsdatum.isoformat(),
        faelligkeitsdatum=None, skonto_prozent='0', skonto_tage=None,
        zahlungsbedingung_text='Diese Stornorechnung hebt die ursprüngliche Rechnung vollständig auf.',
        betreff=f'Stornorechnung zur Rechnung {original.rechnungsnummer}',
        einleitung=None,
        vorausgezahlt=str(-original.vorausgezahlt), rundungsbetrag=str(-original.rundungsbetrag))
    for field in ('gesamtbetrag_netto', 'gesamtbetrag_brutto', 'gesamt_umsatzsteuerbetrag', 'zahlbetrag'):
        data[field] = None
    for line, source in zip(data['posten'], original.posten):
        line.update(menge=str(-source.menge), positions_gesamtpreis_netto=None, umsatzsteuerbetrag_position=None)
    result = InvoiceDocument.model_validate(data)
    if (result.net, result.tax, result.gross, result.payable) != tuple(-v for v in
            (original.net, original.tax, original.gross, original.payable)):
        raise ValueError('Die Stornobeträge stimmen nicht vollständig mit der Originalrechnung überein.')
    return result
