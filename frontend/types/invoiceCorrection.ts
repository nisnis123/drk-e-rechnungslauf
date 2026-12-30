import type { DocumentValidationReport } from './documentValidation';
import type { OutgoingPositions } from '~/services/invoiceService';

export interface InvoiceBalance {
  original: string;
  discount?: string;
  return_fee?: string;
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
export interface RefundEdit {
  original_version: number;
  reservation: string;
  positions: CreditPosition[];
  selected: { position: string; quantity: string; unit_discount?: string | null }[];
  reason: string;
  intro: string;
  refund_iban: string | null;
  include_additional_file: boolean;
  mail: { subject: string; body: string } | null;
  balance: InvoiceBalance;
}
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
export interface WaiverDecision {
  action: 'requested' | 'partially_approved' | 'approved' | 'rejected' | 'withdrawn';
  rejection_reason?: string;
  actor_name: string;
  recorded_at: string;
}
export interface CorrectionEvent {
  id: string;
  early_bank_method?: 'direct_debit' | 'transfer' | 'other';
  kind: 'credit' | 'payment' | 'refund' | 'offset' | 'discount' | 'goodwill' | 'waiver_rejected' | 'return' | 'undo_skonto';
  return_details?: { outstanding:string; bank:boolean; fee?:string; method:string; pass_fee?:boolean; booking_id?:number; budget_id?:number };
  date: string;
  recorded_at?: string;
  actor_name?: string;
  waiver_reason?: string;
  decisions?: WaiverDecision[];
  amount: string;
  number: string | null;
}
export interface ReceiptDiscount {
  percent: string;
  deadline: string;
  deduction: string;
  amount: string;
  last_payment: string | null;
}
export interface ReceiptWaiver { limit: string; last_payment: string | null }
export interface WaiverRequest {
  decisions?: WaiverDecision[];
  state: 'pending' | 'rejected' | 'withdrawn';
  amount: string;
  limit: string;
  reason: string;
  units: string[];
  can_review: boolean;
  can_withdraw: boolean;
}
export type ReturnTask = 'clarify' | 'account' | 'fee';
export interface ReturnReview {
  tasks: ReturnTask[];
  allowed: ReturnTask[];
  pending?: boolean;
  pause_until?: string;
  day: string;
  fee?: string;
  passed?: string;
  can_replace?: boolean;
  delivery?: 'manual' | 'sent' | 'cancelled' | 'queued';
  decision?: 'remind' | 'replace' | 'stop' | 'settled';
  replacement_id?: string;
  replacement_number?: string;
}

export interface InvoiceCorrections {
  return_payments?: import('~/services/bankImport').ReturnPayment[];
  return_review?: ReturnReview | null;
  bank_review?: { debit:boolean; can_verify:boolean; independent:boolean } | null;
  remainder_action?: 'discount' | 'goodwill' | 'request_waiver' | null;
  receipt_waiver?: ReceiptWaiver | null;
  waiver_request?: WaiverRequest | null;
  balance: InvoiceBalance;
  receipt_discount?: ReceiptDiscount | null;
  can_create_credit: boolean;
  can_create_full_refund?: boolean;
  refund_edit?: RefundEdit | null;
  needs_refund_approval?: boolean;
  manual_refundable?: string;
  can_record_payment: boolean;
  positions: CreditPosition[];
  credits: IssuedCredit[];
  intro: string | null;
  timeline: CorrectionEvent[];
  budget_adjustments: { budget_id: number; reduction: string; gross: string }[];
  events: { id: string; kind: 'payment' | 'refund' | 'offset' | 'discount' | 'goodwill' | 'return' | 'undo_skonto'; amount: string; date: string; evidence: string; other_number: string | null }[];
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
