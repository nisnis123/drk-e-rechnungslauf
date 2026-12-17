import { invoiceMoney } from './invoiceDisplay.ts';

type DecimalSource = string | number | null;
export interface InboxPosition {
  positionsnummer?: string | null;
  beschreibung?: string | null;
  artikelname?: string | null;
  artikelnummer?: string | null;
  menge?: DecimalSource;
  einheit?: string | null;
  einzelpreis_netto?: DecimalSource;
  positions_gesamtpreis_netto?: DecimalSource;
  umsatzsteuersatz?: DecimalSource;
  steuerkategorie?: string | null;
  rabatt_prozent?: DecimalSource;
}
export interface DiscountTier {
  tage: number;
  prozent: string;
  basisbetrag?: string | null;
  frist?: string | null;
  abzug?: string | null;
  zahlbetrag?: string | null;
}
export interface InboxMetadata {
  lieferant_id?: string | null;
  kunde_kontakt_name?: string | null; kunde_telefon?: string | null; kunde_kontakt_email?: string | null;
  bezugsrechnung?: string; bezugsrechnungsdatum?: string; bezugsrechnungen?: { nummer: string; datum?: string }[];
  rechnungsnummer?: string; rechnungsdatum?: string; faelligkeitsdatum?: string; dokumenttyp?: string;
  lieferant_name?: string; lieferant_adresse?: string; lieferant_plz?: string; lieferant_ort?: string; lieferant_land?: string; lieferant_email?: string;
  kunde_name?: string; kunde_adresse?: string; kunde_plz?: string; kunde_ort?: string; kunde_land?: string; kunde_email?: string;
  kundennummer?: string; bestellnummer?: string; leistung_beginn?: string; leistung_ende?: string;
  betreff?: string; waehrung?: string; posten?: InboxPosition[];
  rechnungstexte?: { text: string; betreff_code?: string | null }[];
  gesamtbetrag_netto?: DecimalSource; gesamt_umsatzsteuerbetrag?: DecimalSource; gesamtbetrag_brutto?: DecimalSource; zahlbetrag?: DecimalSource;
  kontoname?: string; iban?: string; bic?: string; bankname?: string; zahlungsbedingung_text?: string;
  skonto_prozent?: DecimalSource; skonto_tage?: DecimalSource; ust_idnr?: string; steuernummer?: string;
  skontostaffeln?: DiscountTier[];
}

/** Display the source precision without deriving, rounding or inventing values. */
export function sourceNumber(value: DecimalSource | undefined): string {
  if (value == null || value === '') return 'Nicht hinterlegt';
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value));
  if (!match) return 'Nicht lesbar';
  return match[1] + match[2]!.replace(/\B(?=(\d{3})+(?!\d))/g, '.') + (match[3] ? ',' + match[3] : '');
}

export function sourceMoney(value: DecimalSource | undefined, currency?: string): string {
  return invoiceMoney(value, currency || 'Währung nicht angegeben');
}
