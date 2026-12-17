import type { DocumentValidationReport } from './documentValidation';
import type { OutgoingPositions } from '~/services/invoiceService';

export interface InvoiceBalance {
  original: string;
  discount?: string;
  goodwill?: string;
  credit: string;
  corrected: string;
  paid: string;
  outstanding: string;
  refundable: string;
  offset_in: string;
  settled: string;
  cancelled: boolean;
  correction_pending: boolean;
  tracked: boolean;
}

export interface CreditPosition { position: string; description: string; quantity: string; net: string; unit_net: string; tax: string; tax_category: string; unit: string }
export interface IssuedCredit {
  id: string;
  number: string;
  amount: string;
  state: 'draft' | 'queued' | 'review' | 'issued';
  kind?: 'partial' | 'storno';
  refund_invoice_id?: string | null;
  refund_status?: string | null;
  file_name: string;
  xml_name: string;
  issued_at?: string | null;
  positions?: OutgoingPositions | null;
  net?: string;
  tax?: string;
}
export interface CreditDraft extends IssuedCredit {
  attachment_options: import('~/utils/invoiceDispatch').AttachmentOptions;
  recipient: string | null;
  email_available: boolean;
  format: 'zugferd' | 'xrechnung';
  validation_report: DocumentValidationReport;
  expected_invoice_version: number;
  residual: string;
  approval_amount?: string | null;
  mail: { subject: string; body: string };
}
export interface CorrectionEvent {
  id: string;
  kind: 'credit' | 'payment' | 'refund' | 'offset';
  date: string;
  recorded_at?: string;
  amount: string;
  number: string | null;
}
export interface InvoiceCorrections {
  balance: InvoiceBalance;
  can_create_credit: boolean;
  can_create_full_refund?: boolean;
  needs_refund_approval?: boolean;
  manual_refundable?: string;
  can_record_payment: boolean;
  positions: CreditPosition[];
  credits: IssuedCredit[];
  intro: string | null;
  timeline: CorrectionEvent[];
  budget_adjustments: { budget_id: number; reduction: string; gross: string }[];
  events: { id: string; kind: 'payment' | 'refund' | 'offset' | 'discount' | 'goodwill'; amount: string; date: string; evidence: string; other_number: string | null }[];
}
export interface SettlementItem {
  id: string;
  version: number;
  number: string;
  party: string;
  is_outgoing: boolean;
  currency: string | null;
  balance: InvoiceBalance;
}
