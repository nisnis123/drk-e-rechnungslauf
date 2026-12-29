import { pdfaOnly } from '../utils/eInvoiceGuidance.ts';
import type { DocumentValidationReport } from './documentValidation';
export interface InboxDocument {
  duplicate_request?: { pending: boolean; can_resolve: boolean; reason?: string; actor: string; at: string };
  duplicate_check?: import('../utils/invoiceDuplicates').DuplicateReport | null;
  duplicate_documents?: import('../utils/invoiceDuplicates').DuplicateHit[];
  comparison?: import('../utils/invoiceDuplicates').Comparison;
  rule_conflict?: boolean;
  can_reassign: boolean; read_only?: boolean; ai_assignment?: { status: string; decision?: { reason: string } }; last_assignment?: { reason: string };
  id: string; filename: string; media_type: string; status: string; error_code: string | null; budget_id: number | null;
  budget_name: string | null; invoice_id: string | null; version: number; created_at: string; buyer_reference: string | null;
  duplicate_count: number; message_id: string | null; validation_report?: DocumentValidationReport; validation_error?: string;
  related_to?: string | null; source_kind: string; original_count: number; needs_attachment_review: boolean;
  incoming_cancellation_id?: string;
}
export interface BundleOriginal {
  id: string; version: number; filename: string; media_type: string; kind: string; related_to: string | null;
  invoice_id: string | null; role: string; evidence: string[]; metadata: Record<string, unknown>; selectable?: boolean;
  validation_report?: DocumentValidationReport;
  budget_id?: number | null;
  assignment_warning?: string;
  suggested_target_id?: string;
  can_retry?: boolean;
  can_detach?: boolean;
}
export interface InboxBundle {
  document: InboxDocument; primary_id: string; can_choose: boolean; needs_review: boolean; can_resolve: boolean;
  originals: BundleOriginal[]; pending: BundleOriginal[]; targets: BundleOriginal[]; versions: Record<string, number>;
  companions: BundleOriginal[];
}
export const originalLabel = (kind: string, report?: DocumentValidationReport) => pdfaOnly(report) ? 'ZUGFeRD · PDF/A-Hinweis' : ({ zugferd: 'ZUGFeRD', xml: 'XML · E-Rechnung', pdf: 'PDF', uncertain: 'Prüfung offen' }[kind] || 'Anhang');
