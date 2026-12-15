import type { DocumentValidationReport } from "../types/documentValidation";
export const defaultInvoiceIntroduction = "Sehr geehrte Damen und Herren,\n\nvereinbarungsgemäß stellen wir für unsere erbrachten Leistungen Ihnen folgende Rechnung:";
export interface GeneratedDocument {
  generated: boolean;
  format: "zugferd" | "xrechnung";
  pdf_base64: string;
  xml_base64: string;
  pruefbericht: DocumentValidationReport;
  totals: { net: string; tax: string; gross: string; payable: string };
}
export interface IssuerConfiguration {
  revision: number;
  profile: Record<string, string | null> | null;
}
export interface DocumentLine {
  abschnitt_id?: string | null;
  abschnitt?: string | null;
  positionsnummer: string;
  beschreibung: string;
  menge: string;
  einheit: string;
  einzelpreis_netto: string;
  umsatzsteuersatz: string;
  steuerkategorie: string;
  rabatt_prozent: string;
  rabatt_betrag?: string;
  steuerbefreiungsgrund: string | null;
}
export const issuerFields = [
  { key: "lieferant_name", label: "Vollständiger Vereinsname", required: true },
  { key: "lieferant_adresse", label: "Straße und Hausnummer", required: true },
  { key: "lieferant_plz", label: "Postleitzahl", required: true },
  { key: "lieferant_ort", label: "Ort", required: true },
  { key: "lieferant_land", label: "Ländercode (z. B. DE)", required: true },
  {
    key: "lieferant_email",
    label: "E-Mail der Rechnungsstelle",
    type: "email",
    required: true,
  },
  {
    key: "lieferant_kontakt_name",
    label: "Ansprechpartner / Rechnungsstelle",
    required: true,
  },
  { key: "lieferant_telefon", label: "Telefon", required: true },
  { key: "lieferant_id", label: "Eindeutige Lieferantenkennung" },
  { key: "ust_idnr", label: "Umsatzsteuer-ID (falls vorhanden)" },
  { key: "steuernummer", label: "Steuernummer (falls vorhanden)" },
  { key: "iban", label: "IBAN", required: true },
  { key: "bic", label: "BIC" },
  { key: "kontoname", label: "Kontoinhaber", required: true },
  { key: "bankname", label: "Bank" },
  {
    key: "lieferant_endpoint",
    label: "Elektronische Adresse (optional statt E-Mail)",
  },
  {
    key: "lieferant_endpoint_scheme",
    label: "Adressschema (z. B. EM oder 0204)",
  },
];
export function documentError(error: unknown): string {
  const fieldLabels: Record<string, string> = { payment_days: 'Zahlungsfrist', faelligkeitsdatum: 'Fällig am', rechnungsdatum: 'Rechnungsdatum' };
  const detail = (
    error as {
      data?: {
        detail?:
          | string
          | { message?: string }
          | Array<{ loc?: string[]; msg?: string }>;
      };
    }
  )?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .slice(0, 8)
      .map((x) => {
        const label = x.loc?.filter((k) => !["body", "document", "profile", "settings", "data"].includes(k)).map(k => fieldLabels[k] || k).join(" → ");
        return `${label ? label + ': ' : ''}${x.msg?.replace("Value error, ", "")}`;
      })
      .join("\n");
  return (
    detail?.message ||
    "Die Aktion konnte nicht abgeschlossen werden. Bitte die Eingaben und Verbindung prüfen."
  );
}
export function documentBlob(base64: string, type: string): Blob {
  return new Blob([Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))], {
    type,
  });
}
export function defaultTaxReason(reason?: string | null) {
  return reason && reason !== 'Umsatzsteuerbefreite Leistung' ? reason : null;
}

export const newDocumentLine = (position: number, defaults?: TaxDefaults): DocumentLine => ({
  positionsnummer: String(position),
  beschreibung: "",
  menge: "1",
  einheit: "H87",
  einzelpreis_netto: "",
  umsatzsteuersatz: String(defaults?.tax_rate ?? '0'),
  steuerkategorie: defaults?.tax_category ?? 'E',
  rabatt_prozent: "0",
  rabatt_betrag: "0",
  steuerbefreiungsgrund: defaultTaxReason(defaults?.exemption_reason),
});
export interface OutgoingSettings { number_format: string; tax_category: string; tax_rate: string; exemption_reason: string | null; payment_days: number; payment_terms: string }
export type TaxDefaults = Pick<OutgoingSettings, 'tax_category' | 'tax_rate' | 'exemption_reason'>;
export interface TemplateData { betreff: string | null; einleitung?: string | null; waehrung: string; payment_days: number; zahlungsbedingung_text: string; posten: DocumentLine[] }
export interface InvoiceTemplate { id: number; name: string; budget_id: number | null; budget_bookable: boolean | null; revision: number; data: TemplateData; can_manage: boolean }
