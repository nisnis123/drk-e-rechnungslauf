import { comparableDecimal } from './decimalInput.ts';

import type { DocumentValidationReport } from '../types/documentValidation';
import type { InboxMetadata } from './inboxPreview';
import { invoiceDate, invoiceMoney, invoiceTimestamp } from './invoiceDisplay.ts';

export type DecisionKind = 'independent' | 'retry' | 'correction' | 'supplier' | 'request';
export interface DuplicateDecision { kind: DecisionKind; reason: string; fingerprint: string }
export interface Comparison {
  invoice_number?: string | null; supplier_name?: string | null; invoice_date?: string | null;
  amount?: string | null; currency?: string | null; order?: string; lines?: number;
}
export interface DuplicateHit extends Comparison {
  id: string; filename?: string; status: string; created_at: string;
  evidence: 'file' | 'supplier' | 'domain' | 'reference' | 'positions' | 'history';
  paid_amount?: string; payment_date?: string; declined_at?: string; reason?: string;
  same_domain?: boolean; same_seller?: boolean;
  line_match?: { common: number; equal: number; current: number; other: number; changed_labels?: string[] };
}
export interface DuplicateReport {
  current: Comparison; matches: DuplicateHit[]; restricted: boolean; hard: boolean; blocked: boolean;
  fingerprint: string; choices: DecisionKind[]; can_review?: boolean;
  review?: { actor: string; at: string; kind: DecisionKind; reason: string | null };
}
export interface DuplicatePreview {
  original_hashes?: string[]; line_keys?: string[]; pruefbericht?: DocumentValidationReport;
  metadata?: InboxMetadata | Record<string, unknown> | null;
}
export const decisionLabels: Record<DecisionKind, string> = {
  supplier: 'Anderer Lieferant bestätigt',
  independent: 'Eigenständige Rechnung', retry: 'Erneute Einreichung', correction: 'Korrigierte Rechnung', request: 'Klärung angefordert',
};
export const hitLabels: Record<string, string> = {
  paid: 'Bereits bezahlt', open: 'In Bearbeitung', rejected: 'Abgelehnt', ignored: 'Zurückgestellt',
  new: 'Im Posteingang', assigned: 'Im Posteingang',
};
export const evidenceLabels = {
  file: 'Identischer Dateiinhalt', supplier: 'Gleicher Lieferant und gleiche Rechnungsnummer',
  domain: 'Nummer, Betrag und Absenderdomain stimmen überein. Lieferanten prüfen',
  reference: 'Gleiche Lieferantenkennung, Bestellung und Rechnungsnummer',
  positions: 'Gleicher Lieferant, Tag und Auftrag mit ähnlichen Positionen',
  history: 'Früherer Treffer mit geänderten Daten',
};
export function duplicateInput(fields: Record<string, unknown>, preview?: DuplicatePreview | null,
  context?: { document_id?: string; invoice_id?: string }) {
  const keys = ['invoice_number', 'supplier_name', 'supplier_address', 'supplier_zip_code', 'supplier_city',
    'supplier_country', 'vat_id', 'tax_number', 'amount', 'currency', 'invoice_date'];
  const values = Object.fromEntries(keys.map(k => [k, fields[k] == null ? null : String(fields[k])]));
  return { ...values, ...context,
    hashes: preview?.original_hashes ?? [preview?.pruefbericht?.input_sha256, preview?.pruefbericht?.embedded_xml_report?.input_sha256].filter(Boolean),
    order: preview?.metadata?.bestellnummer, seller: preview?.metadata?.lieferant_id, lines: preview?.line_keys || [] };
}
export function lineComparison(match: DuplicateHit) {
  const counts = match.line_match;
  if (!counts) return 'Kein beidseitiger Positionsvergleich möglich.';
  const changed = counts.common - counts.equal;
  const unmatched = counts.current + counts.other - 2 * counts.common;
  const examples = counts.changed_labels?.length ? ' (' + counts.changed_labels.join(', ') + ')' : '';
  return [counts.equal + ' unverändert', changed ? changed + ' mit abweichenden Angaben' + examples : '',
    unmatched ? unmatched + ' ohne passende Bezeichnung' : ''].filter(Boolean).join(' · ');
}
export function duplicateBlocked(report?: DuplicateReport | null, decision?: DuplicateDecision | null) {
  return !!report?.blocked && (!decision || decision.fingerprint !== report.fingerprint ||
    !report.choices.includes(decision.kind) || decision.reason.trim().length < 10);
}

// Only suggest a dismissal when the existing invoice or earlier original is
// unambiguous. A blocked intake alone can also mean a correction is pending.
export function suggestedDuplicateReason(report: DuplicateReport | null, documents: DuplicateHit[],
  incoming: { id: string; created_at: string }): string {
  if (!report) {
    // Keep the first open copy available for processing.
    const earlier = documents.find(item => item.id !== incoming.id && item.evidence === 'file' &&
      ['new', 'assigned'].includes(item.status) && item.created_at < incoming.created_at);
    if (!earlier?.filename) return '';
    return `Dublette. Der Dateiinhalt ist identisch mit dem Anhang „${earlier.filename}“ vom ${invoiceTimestamp(earlier.created_at)} Uhr im Posteingang.`;
  }
  if (report.restricted || report.matches.length !== 1) return '';
  const [match] = report.matches;
  if (!match || !['paid', 'open'].includes(match.status)) return '';
  const current = report.current;
  const lines = match.line_match;
  const sameDetails = match.evidence === 'supplier' && current.amount && match.amount &&
    /^\d+(?:\.\d{1,2})?$/.test(comparableDecimal(current.amount)) && comparableDecimal(current.amount) === comparableDecimal(match.amount) &&
    current.currency && current.currency === match.currency && current.invoice_date && current.invoice_date === match.invoice_date &&
    (!current.order || !match.order || current.order === match.order) &&
    (!lines || (lines.equal === lines.current && lines.equal === lines.other));
  if (match.evidence !== 'file' && !sameDetails) return '';

  const number = match.invoice_number ? ' ' + match.invoice_number : '';
  const supplier = match.supplier_name ? ' von ' + match.supplier_name : '';
  const amount = match.amount && match.currency ? ' (' + invoiceMoney(match.amount, match.currency) + ')' : '';
  const evidence = match.evidence === 'file' ? 'Der Dateiinhalt ist identisch.'
    : 'Lieferant, Rechnungsnummer, Rechnungsdatum und Bruttobetrag stimmen überein.';
  const status = match.status === 'open' ? 'Die Rechnung ist bereits in Bearbeitung.'
    : match.payment_date ? `Die Rechnung wurde am ${invoiceDate(match.payment_date)} bezahlt.` : 'Die Rechnung ist bereits bezahlt.';
  const reason = `Dublette der Rechnung${number}${supplier}${amount}. ${evidence} ${status}`;
  return reason.length <= 500 ? reason : `Dublette der Rechnung${number}. ${evidence} ${status}`;
}
