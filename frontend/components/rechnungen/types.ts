import type { Invoice as ApiInvoice } from "../../services/invoiceService";

export interface Invoice {
  current_amounts?: ApiInvoice['current_amounts'];
  document_format?: string;
  validation_report?: import("~/types/documentValidation").DocumentValidationReport;
  version: number;
  id: string; // Made required since it should always be present from API
  invoice_number: string;
  description: string;
  amount: number;
  due_date?: string;
  invoice_date?: string;
  total_net_amount?: number;
  total_tax_amount?: number;
  payment_amount?: number;
  currency?: string;
  status: string;
  is_archived: boolean;
  is_outgoing: boolean; // Added missing field for invoice type
  created_at: string;
  updated_at: string;
  is_paid: boolean;
  is_overdue: boolean;
  iban?: string;
  file_path?: string;
  notes?: string;
  creator_id: number; // Changed from owner_id to match backend
  budget_id?: number;
  customer_name?: string;
  budget_name?: string; 
  org_unit_name?: string;
  extraction_source?: string; // Added for E-Invoice type detection
}

// Map API responses 
export function mapApiInvoiceToTableInvoice(apiInvoice: ApiInvoice): Invoice {
  return {
    ...apiInvoice,
    customer_name: apiInvoice.customer_name,
  };
}

// Invoice type display mapping
export const invoiceTypeDisplayMap: Record<string, string> = {
  incoming: "Eingangsrechnung",
  outgoing: "Ausgangsrechnung",
};

// Get invoice type as string
export function getInvoiceType(is_outgoing: boolean): string {
  return is_outgoing ? "outgoing" : "incoming";
}

// Get invoice type display name
export function getInvoiceTypeDisplay(is_outgoing: boolean): string {
  const type = getInvoiceType(is_outgoing);
  return invoiceTypeDisplayMap[type] || type;
}

// Status display mapping
export const statusDisplayMap: Record<string, string> = {
  "ASSIGNED": "Zugewiesen",
  "PAID": "Bezahlt",
  "CHECKED": "Geprüft",
  "SEND2PAY": "Zur Zahlung",
  "CONFIRMED_BY_BUDGET_OWNER": "Bestätigt (Budget)",
  "INFO_SENT_AND_READY_FOR_PAYMENT": "Zahlungsbereit",
  "CHECKED_BY_BUDGET_OWNER": "Geprüft (Budget)",
  "PENDING_GL_APPROVAL": "Wartet GL",
  "APPROVED_BY_GL_INFO_SENT": "GL Genehmigt",
  "SEND2PAY_GL_APPROVED": "GL Zahlung",
  "OUT_DRAFT_CREATED": "Entwurf erstellt",
  "OUT_AWAITING_APPROVAL": "Wartet Genehmigung",
  "OUT_APPROVED_READY_TO_SEND": "Bereit zum Senden",
  "OUT_SENT_AWAITING_PAYMENT": "Gesendet, wartet Zahlung",
  "OUT_PAYMENT_REMINDER_1_SENT": "1. Mahnung",
  "OUT_PAYMENT_REMINDER_2_SENT": "2. Mahnung",
  "OUT_COLLECTION_PROCESS_ACTIVE": "Inkasso aktiv",
  "OUT_PAYMENT_RECEIVED_BOOKED": "Bezahlt",
  "OUT_PROCESS_CLOSED": "Bezahlt",
  "pending": "Offen",
  "approved": "Genehmigt", 
  "paid": "Bezahlt",
  "bezahlt": "Bezahlt",
  "rejected": "Abgelehnt",
  "archived": "Archiviert",
  "ARCHIVED": "Archiviert",
};

// Status CSS class mapping
export function getStatusClass(status: string): string {
  switch (status) {
    case "ASSIGNED":
    case "pending":
      return "bg-yellow-100 text-yellow-800";
    case "PAID":
    case "paid":
    case "bezahlt":
    case "OUT_PAYMENT_RECEIVED_BOOKED":
    case "OUT_PROCESS_CLOSED":
    case "archived":
    case "ARCHIVED":
      return "bg-green-100 text-green-800";
    case "CHECKED":
    case "CONFIRMED_BY_BUDGET_OWNER":
    case "CHECKED_BY_BUDGET_OWNER":
    case "approved":
      return "bg-blue-100 text-blue-800";
    case "SEND2PAY":
    case "INFO_SENT_AND_READY_FOR_PAYMENT":
    case "SEND2PAY_GL_APPROVED":
    case "OUT_APPROVED_READY_TO_SEND":
    case "OUT_SENT_AWAITING_PAYMENT":
      return "bg-purple-100 text-purple-800";
    case "PENDING_GL_APPROVAL":
    case "OUT_AWAITING_APPROVAL":
      return "bg-orange-100 text-orange-800";
    case "OUT_PAYMENT_REMINDER_1_SENT":
    case "OUT_PAYMENT_REMINDER_2_SENT":
    case "OUT_COLLECTION_PROCESS_ACTIVE":
      return "bg-red-100 text-red-800";
    case "OUT_DRAFT_CREATED":
      return "bg-gray-100 text-gray-800";
    case "rejected":
      return "bg-red-100 text-red-800";
    default:
      return "bg-gray-100 text-gray-800";
  }
}

// Calculate total of open invoices
export function calculateOpenAmount(invoices: Invoice[]): number {
  return invoices
    .filter((invoice) => {
      // Handle outgoing invoices
      if (invoice.is_outgoing) {
        // For outgoing invoices, exclude final states and rejected invoices
        return !["OUT_PAYMENT_RECEIVED_BOOKED", "OUT_PROCESS_CLOSED", "rejected"].includes(invoice.status);
      } else {
        // For incoming invoices, include only open and overdue statuses, exclude archived
        // (rejected is already excluded since it's not OPEN or OVERDUE)
        return !invoice.is_archived && (invoice.status === "OPEN" || invoice.status === "OVERDUE");
      }
    })
    .reduce((sum, invoice) => sum + invoice.amount, 0);
}
