export interface BudgetJournalItem {
  id: number | string;
  is_supplier_credit?: boolean;
  source: 'manual' | 'invoice' | 'refund';
  invoice_id?: string;
  kind: 'expense' | 'income';
  amount: number;
  income_reduction?: number | null;
  income_refunded?: number | null;
  income_received?: number | null;
  income_outstanding?: number | null;
  currency: string;
  booking_date: string | null;
  created_at: string;
  description: string;
  counterparty: string;
  reference: string;
  actor_name: string;
  payment_state: 'paid' | 'open' | 'draft' | 'rejected' | 'unknown' | 'reversal';
  payment_method: string | null;
  invoice_status: string | null;
  is_archived: boolean;
  due_date: string | null;
  authorization_reference: string;
  reversal_of_id: number | null;
  reversed_by_id: number | null;
  reversal_reason: string | null;
}

export interface BudgetJournal {
  items: BudgetJournalItem[];
  total: number;
  page: number;
  page_size: number;
  can_book: boolean;
  is_archived: boolean;
  paid_expense_total: number;
  paid_income_total: number;
  open_expense_total: number;
  open_income_total: number;
  unconverted_invoice_count: number;
}

export function journalInvoiceLink(entry: BudgetJournalItem): string | null {
  if (entry.source === 'refund') return `/rechnungen/RechnungseingangEinzelansicht?id=${entry.invoice_id}`;
  if (entry.source !== 'invoice') return null;
  return `/rechnungen/${entry.kind === 'income' && !entry.is_supplier_credit ? 'RechnungsDetails' : 'RechnungseingangEinzelansicht'}?id=${entry.id}`;
}

export function journalStatus(entry: BudgetJournalItem): string {
  if (entry.reversed_by_id) return 'Storniert';
  return {
    paid: 'Bezahlt', open: 'Offen', draft: 'In Vorbereitung', rejected: 'Abgelehnt',
    unknown: 'Zahlungsstatus unbekannt', reversal: 'Gegenbuchung',
  }[entry.payment_state];
}

export function canReverseJournalEntry(entry: BudgetJournalItem): boolean {
  return entry.source === 'manual' && !entry.reversal_of_id && !entry.reversed_by_id;
}
