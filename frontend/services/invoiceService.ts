//services/invoiceService.ts
import { useNuxtApp } from '#app';
import type { ApiClient } from '~/composables/useApi';
import type { DistributionLine, BudgetApproval } from '~/utils/budgetDistribution';

export type InvoiceListView = 'all' | 'offen' | 'bezahlt' | 'archiv';
export interface InvoiceOverview {
  year: number;
  total: number;
  open_amounts: Array<{ currency: string; amount: string }>;
  actions_required: number;
  annual_income: Array<{ currency: string; amount: string }>;
  annual_expenses: Array<{ currency: string; amount: string }>;
}

export interface InvoiceUpdate {
  duplicate_decision?: import('~/utils/invoiceDuplicates').DuplicateDecision | null;
  invoice_number?: string;
  description?: string;
  amount?: number;
  due_date?: string;
  status?: string;
  notes?: string;
  budget_id?: number;
  invoice_date?: string;
  supplier_name?: string;
  customer_name?: string;
  currency?: string;
  total_net_amount?: number;
  total_tax_amount?: number;
  bic?: string;
  bank_name?: string;
  account_name?: string;
  extraction_source?: string;
  supplier_address?: string;
  supplier_zip_code?: string;
  supplier_city?: string;
  supplier_country?: string;
  supplier_email?: string;
  customer_address?: string;
  customer_zip_code?: string;
  customer_city?: string;
  customer_country?: string;
  customer_email?: string;
  vat_id?: string;
  tax_number?: string;
  service_period_start?: string;
  service_period_end?: string;
  discount_percentage?: number;
  discount_days?: number;
  payment_terms?: string;
  payment_amount?: number;
}

export interface InvoiceItem {
  invoice_version: number;
  position: number;
  description: string;
  tax_percent: number;
  tax_amount: number;
  amount: number;
  invoice_id: string;
}

export interface OutgoingPositions {
  groups: {
    title: string | null;
    subtotal: string;
    positions: {
      number: string;
      description: string;
      quantity: string;
      unit: string;
      unit_price: string;
      tax_percent: string;
      discount_kind: 'amount' | 'percent';
      discount_value: string;
      net_amount: string;
      tax_note: string | null;
    }[];
  }[];
  show_discount: boolean;
  tax_note: string | null;
}

export interface DiscountDeadline {
  percent: string;
  deadline: string;
}

export interface Invoice {
  manual_discount?: import('~/utils/manualDiscount').ReviewedTerms | null;
  discount_deadlines?: DiscountDeadline[];
  duplicate_check?: import('~/utils/invoiceDuplicates').DuplicateReport | null;
  duplicate_documents?: import('~/utils/invoiceDuplicates').DuplicateHit[];
  is_self_billed?: boolean;
  is_supplier_credit?: boolean;
  expense_reduction?: boolean;
  current_amounts?: { gross: number; outstanding: number; refundable: number } | null;
  applied_discount?: number | null;
  applied_goodwill?: number | null;
  cash_paid_amount?: number | null;
  refund_reference?: { original_id: string; original_number: string; kind: 'partial' | 'storno' } | null;
  dispatch_data?: { payment_days: number; date_mode: string; manual_date?: string | null; finalized_on?: string; deliveries?: Record<string, { method: string; at: string; note?: string }>; self_billing_delivery?: { mail_id?: string; at?: string } } | null;
  budget_distribution?: DistributionLine[] | null;
  budget_approvals?: BudgetApproval[];
  responsibility?: { view: 'direct' | 'leadership' | 'other'; unit_name: string; unit_id: number | null };
  treasury_review_required?: boolean;
  customer_address_addition?: string | null;
  supplier_address_addition?: string | null;
  introduction?: string | null;
  outgoing_positions?: OutgoingPositions | null;
  source_metadata?: import('~/utils/inboxPreview').InboxMetadata | null;
  source_corrections?: import('~/utils/incomingCorrections').SourceCorrections | null;
  payment_method?: 'transfer' | 'direct_debit';
  direct_debit_blocked_at?: string | null;
  has_file: boolean;
  has_pdf: boolean;
  has_xml: boolean;
  document_format?: string;
  validation_report?: import("../types/documentValidation").DocumentValidationReport;
  file_name?: string;
  file_media_type?: string;
  xml_name?: string;
  version: number;
  items: InvoiceItem[];
  id: string;
  invoice_number: string;
  is_outgoing: boolean;
  description: string;
  amount: number;
  iban?: string;
  created_at: string;
  updated_at: string;
  due_date?: string;
  status: string;
  is_archived: boolean;
  file_blob?: unknown;
  file_path?: string;
  notes?: string;
  creator_id: number;
  budget_id?: number;
  is_paid: boolean;
  is_overdue: boolean;
  budget_name?: string;
  org_unit_name?: string;
  invoice_date?: string;
  supplier_name?: string;
  customer_name?: string;
  currency?: string;
  total_net_amount?: number;
  total_tax_amount?: number;
  bic?: string;
  bank_name?: string;
  account_name?: string;
  extraction_source?: string;
  supplier_address?: string;
  supplier_zip_code?: string;
  supplier_city?: string;
  supplier_country?: string;
  supplier_email?: string;
  customer_address?: string;
  customer_zip_code?: string;
  customer_city?: string;
  customer_country?: string;
  customer_email?: string;
  vat_id?: string;
  tax_number?: string;
  service_period_start?: string;
  service_period_end?: string;
  discount_percentage?: number;
  discount_days?: number;
  payment_terms?: string;
  payment_amount?: number;
}

export interface InvoiceList {
  total: number;
  items: Invoice[];
  page: number;
  page_size: number;
  pages: number;
}

export const useInvoiceService = () => {
  const nuxtApp = useNuxtApp();
  const api = nuxtApp.$api as ApiClient;

  const versions = new Map<string, number>();
  const observe = (invoice: Invoice): Invoice => {
    versions.set(invoice.id, invoice.version);
    return invoice;
  };
  const revisionHeaders = (id: string): Record<string, string> => {
    const version = versions.get(id);
    if (!version) throw new Error('Bitte die Rechnung vor dem Bearbeiten neu laden.');
    return { 'If-Match': String(version) };
  };

  const getInvoices = async (
    page: number = 1,
    page_size: number = 10,
    status?: string,
    is_archived?: boolean,
    min_amount?: number,
    max_amount?: number,
    budget_id?: number,
    search?: string,
    is_outgoing?: boolean,
    org_unit_id?: number,
    from_date?: string,
    to_date?: string,
    view?: InvoiceListView,
    is_supplier_credit?: boolean
  ): Promise<InvoiceList> => {
    const params: Record<string, unknown> = { page, page_size };
    if (status !== undefined) params.status = status;
    if (is_archived !== undefined) params.is_archived = is_archived;
    if (min_amount !== undefined) params.min_amount = min_amount;
    if (max_amount !== undefined) params.max_amount = max_amount;
    if (budget_id !== undefined) params.budget_id = budget_id;
    if (search !== undefined && search.trim() !== "") params.search = search;
    if (is_outgoing !== undefined) params.is_outgoing = is_outgoing;
    if (is_supplier_credit !== undefined) params.is_supplier_credit = is_supplier_credit;
    if (org_unit_id !== undefined) params.org_unit_id = org_unit_id;
    if (from_date !== undefined) params.start_date = from_date;
    if (to_date !== undefined) params.end_date = to_date;
    if (view !== undefined) params.view = view;
    const result = await api.get<InvoiceList>("/api/v1/invoices/", params);
    result.items.forEach(observe);
    return result;
  };

  const getInvoice = async (id: string): Promise<Invoice> => {
    return observe(await api.get<Invoice>(`/api/v1/invoices/${id}`));
  };

  const updateInvoice = async (id: string, invoice: InvoiceUpdate): Promise<Invoice> => {
    return observe(await api.put<Invoice>(`/api/v1/invoices/${id}`, invoice, revisionHeaders(id)));
  };

  const getInvoiceFile = async (id: string): Promise<Blob> => {
    const response = await $fetch<ArrayBuffer>(`${api.getBaseURL()}/api/v1/invoices/${id}/file`, {
      method: "GET",
      responseType: 'arrayBuffer'
    });

    return new Blob([response], { type: 'application/pdf' });
  };

  const getInvoiceXML = async (id: string): Promise<Blob> => {
    const response = await $fetch<ArrayBuffer>(`${api.getBaseURL()}/api/v1/invoices/${id}/xml`, {
      method: "GET",
      responseType: 'arrayBuffer'
    });

    return new Blob([response], { type: 'application/xml' });
  };

  const archiveInvoice = async (id: string): Promise<Invoice> => {
    return observe(await api.patch<Invoice>(`/api/v1/invoices/${id}/archive`, undefined, revisionHeaders(id)));
  };

  return {
    getInvoices,
    getOverview: (outgoing: boolean) => api.get<InvoiceOverview>('/api/v1/invoices/overview', { is_outgoing: outgoing }),
    getInvoice,
    updateInvoice,
    getInvoiceFile,
    getInvoiceXML,
    archiveInvoice,
  };
};

export default useInvoiceService;
