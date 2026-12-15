import type { BudgetNoticeItem } from '~/types/budgetMonitoring';
export type TaskCategory = 'review' | 'approval' | 'send' | 'payment';
export interface WorkspaceInvoice {
  is_supplier_credit?: boolean;
  expense_reduction?: boolean;
  id: string; invoice_number: string; description?: string; counterparty?: string;
  amount: string; currency: string; is_outgoing: boolean; budget_id: number;
  budget_name: string; unit_id: number; unit_name: string; due_date: string | null;
  overdue: boolean; category: TaskCategory; next_action: string; action_label: string;
  info_status?: 'waiting' | 'paid'; paid_at?: string | null;
  payment_method?: 'transfer' | 'direct_debit';
  incoming_cancellation_id?: string;
}
export interface WorkspacePage<T> { items: T[]; total: number; page: number; pages: number }
export interface WorkspaceUnit {
  id: number; name: string; open: number; review: number; approval: number;
  send: number; payment: number; overdue: number;
}
export interface WorkspaceOverview {
  budget_notices?: BudgetNoticeItem[];
  direct_debit_info?: WorkspacePage<WorkspaceInvoice>;
  process_ready?: boolean; mailbox_configured?: boolean;
  tasks?: WorkspacePage<WorkspaceInvoice> & { counts: Partial<Record<TaskCategory | 'all', number>> };
  outgoing_info?: WorkspacePage<WorkspaceInvoice> & { counts: Partial<Record<'all' | 'waiting' | 'paid', number>> };
  leadership?: {
    open: number; payment: number; overdue: number; units: WorkspaceUnit[];
    selected_unit: number | null; invoices: WorkspacePage<WorkspaceInvoice>;
  };
}
export interface WorkspaceFilters {
  task_page: number;
  task_filter: TaskCategory | 'all';
  info_page: number;
  info_filter: 'all' | 'waiting' | 'paid';
  debit_page: number;
  unit_id?: number;
  unit_page: number;
}

export function workspaceFilters(query: Record<string, unknown>): WorkspaceFilters {
  const page = (value: unknown) => typeof value === 'string' && /^[1-9]\d{0,8}$/.test(value) ? Number(value) : 1;
  const task = query.task_filter;
  const unit = query.unit_id;
  const unitId = typeof unit === 'string' && /^(0|[1-9]\d{0,9})$/.test(unit) ? Number(unit) : undefined;
  return {
    task_page: page(query.task_page),
    task_filter: task === 'review' || task === 'approval' || task === 'send' || task === 'payment' ? task : 'all',
    info_page: page(query.info_page),
    info_filter: query.info_filter === 'waiting' || query.info_filter === 'paid' ? query.info_filter : 'all',
    debit_page: page(query.debit_page),
    unit_id: unitId,
    unit_page: unitId === undefined ? 1 : page(query.unit_page),
  };
}

export function workspaceQuery(filters: Partial<WorkspaceFilters>) {
  const defaults = workspaceFilters({});
  const query: Record<string, string> = {};
  for (const key of Object.keys(defaults) as (keyof WorkspaceFilters)[]) {
    const value = filters[key];
    if (value !== undefined && value !== defaults[key]) query[key] = String(value);
  }
  return query;
}

export function workspaceInvoiceLink(invoice: Pick<WorkspaceInvoice, 'id' | 'is_outgoing'>, filters: Partial<WorkspaceFilters> = {}) {
  const query = new URLSearchParams({ id: invoice.id, from: 'dashboard', ...workspaceQuery(filters) });
  return `/rechnungen/${invoice.is_outgoing ? 'RechnungsDetails' : 'RechnungseingangEinzelansicht'}?${query}`;
}

export function invoiceOverviewLink(outgoing: boolean, query: Record<string, unknown>) {
  if (query.from !== 'dashboard') return outgoing ? '/rechnungen/Rechnungsausgang' : '/rechnungen/Rechnungseingang';
  // Rebuild a known local route, never follow an arbitrary return URL.
  const filters = workspaceFilters(query);
  const search = new URLSearchParams(workspaceQuery(filters)).toString();
  return '/startseite' + (search ? '?' + search : '') + (filters.unit_id !== undefined ? '#unit-invoices' : '');
}
export function workspaceMoney(amount: string, currency: string) {
  try { return new Intl.NumberFormat('de-DE', { style: 'currency', currency }).format(Number(amount)); }
  catch { return `${amount} ${currency}`; }
}
// Payment terms are calendar dates; never shift them into the previous day
// when the viewer's time zone differs from that of the server.
export function workspaceDate(value: string | null | undefined) {
  if (!value) return 'Keine Frist';
  const day = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return day ? `${day[3]}.${day[2]}.${day[1]}` : 'Keine Frist';
}
export function workspacePaymentDate(value: string | null | undefined) {
  return value ? new Intl.DateTimeFormat('de-DE', { timeZone: 'Europe/Berlin' }).format(new Date(value)) : '–';
}
