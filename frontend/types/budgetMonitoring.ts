export interface BudgetMonitoring {
  state: 'provisional' | 'carried' | 'green' | 'yellow' | 'orange' | 'red' | 'purple' | 'exempt' | 'unplanned' | 'archived' | 'disabled';
  label: string; locked: boolean; enabled: boolean; zero_plan: boolean;
  used_amount: string | number; percentage: string | number | null;
  limit_eur: string | number; unconverted_count: number; policy_revision: number;
}
export interface BudgetNoticeItem {
  id: number; name: string; monitoring: BudgetMonitoring;
  org_unit_name?: string; total_amount?: number | string; remaining_amount?: number | string;
  used_amount?: number | string; outgoing_target?: number | string | null;
  paid_income_total?: number | string; open_income_total?: number | string; unconverted_invoice_count?: number;
}
export interface BudgetRequirement {
  budget_id: number; budget_name: string; amount: string; monitoring: BudgetMonitoring;
  provisional?: boolean; required: boolean; can_approve: boolean; own_board: boolean;
  approved_by: number | null; approved_at: string | null; reason: string;
}
export interface BudgetDecisionEvidence {
  budget_id?: number; approved_by: number; approved_by_name: string;
  approved_at: string; reason: string;
}
export interface InvoiceBudgetControl {
  invoice_version: number; pending: boolean; ready: boolean;
  rows: BudgetRequirement[]; budgets: BudgetNoticeItem[];
  history: BudgetDecisionEvidence[]; rejection: BudgetDecisionEvidence | null;
}
export function budgetStatusPriority(view?: BudgetMonitoring) {
  return ({ red: 0, orange: 1, yellow: 2 } as Record<string, number>)[view?.state || ''] ?? 3;
}
export function budgetStatusText(view: BudgetMonitoring) {
  return ({ red: 'Budget gesperrt', orange: 'Budget überschritten', yellow: 'Budget fast erschöpft' } as Record<string, string>)[view.state] || view.label;
}
export const budgetEuro = (value: number | string) => new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(Number(value));
export function budgetMeasure(view: BudgetMonitoring) {
  return view.percentage === null ? budgetEuro(view.used_amount) : new Intl.NumberFormat('de-DE', { maximumFractionDigits: 1 }).format(Number(view.percentage)) + ' %';
}
