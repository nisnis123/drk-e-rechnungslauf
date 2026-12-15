import type { DocumentValidationReport } from './documentValidation';
import type { InboxMetadata } from '~/utils/inboxPreview';

export interface IncomingCancellationCase {
  id: string; version: number; state: string; kind: 'storno' | 'partial'; reason: string; invoice_number: string | null;
  amount: string | null; currency: string | null; budget_id: number | null;
  original_invoice_id: string | null; original_invoice_number: string | null; original_invoice_version: number | null;
  original_paid: boolean; can_confirm: boolean; can_assign: boolean; duplicate_of_id: string | null;
  metadata: InboxMetadata; validation_report: DocumentValidationReport; has_pdf: boolean; has_xml: boolean;
  created_at: string; confirmed_at: string | null; booking_date: string | null; journal_entry_id: number | null;
}

export type IncomingKind = 'invoice' | 'credit' | 'correction';
export function incomingKind(preview: { document_type?: string | null; metadata?: InboxMetadata | null } | null) {
  const data = preview?.metadata;
  const code = preview?.document_type;
  const linked = Boolean(data?.bezugsrechnung || data?.bezugsrechnungen?.length);
  const negative = Number(data?.gesamtbetrag_brutto) < 0;
  const fixed = code === '389' || code === '381' || code === '384' || negative;
  const plainPdf = !code && (!data || !Object.keys(data).length);
  const allowStandalone = !linked && !negative && (plainPdf || code === '381' || code === '389');
  const initial: IncomingKind = fixed ? (allowStandalone ? 'credit' : 'correction') : 'invoice';
  return { initial, fixed, allowStandalone, allowReference: code !== '389' };
}

export function intakeLabel(key: string, label: string | undefined, credit: boolean) {
  const labels: Record<string, string> = { invoice_number: 'Belegnummer', supplier_name: 'Aussteller', amount: 'Gutschriftsbetrag', invoice_date: 'Belegdatum' };
  return (credit && labels[key]) || label || key;
}

export function intakeDescription(supplier: string, credit: boolean) {
  if (credit) return supplier ? 'Gutschrift von ' + supplier : 'Lieferantengutschrift';
  return supplier ? 'Rechnung von ' + supplier : 'Eingangsrechnung';
}
