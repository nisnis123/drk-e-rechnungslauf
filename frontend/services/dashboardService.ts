import { useNuxtApp } from '#app'
import type { ApiClient } from '~/composables/useApi'
import type { Budget } from '~/components/budget/types'
import type { Budget as ApiBudget } from './budgetService'

interface DashboardBudget extends Partial<ApiBudget> {
  id: number;
  outstanding_income_amount?: number;
  outstanding_income_count?: number;
  unconverted_income_count?: number;
  paid_expense_total?: number;
  open_expense_total?: number;
  unconverted_invoice_count?: number;
}

export const transformDashboardBudgetFromBackend = (item: DashboardBudget): Budget => {
  let formattedDate = '';
  if (item.start_date) {
    // A budget's calendar year must not shift with the browser's time zone.
    const [year, month, day] = item.start_date.slice(0, 10).split('-');
    formattedDate = `${day}.${month}.${year}`;
  }
  return {
    monitoring: item.monitoring,
    id: item.id,
    budgetId: item.id.toString(),
    datum: formattedDate,
    end_date: item.end_date,
    total_amount: item.total_amount ?? 0,
    outgoing_target: item.outgoing_target ?? undefined,
    organisationseinheit: item.org_unit_name || '',
    organisationseinheitId: item.org_unit_id,
    beschreibung: item.name || '',
    betrag: (item.total_amount ?? 0).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €',
    used_amount: item.used_amount ?? 0,
    incoming_amount: item.outgoing_amount ?? 0,
    outstanding_income_amount: item.outstanding_income_amount ?? 0,
    outstanding_income_count: item.outstanding_income_count ?? 0,
    unconverted_income_count: item.unconverted_income_count ?? 0,
    paid_expense_total: item.paid_expense_total ?? 0,
    open_expense_total: item.open_expense_total ?? 0,
    unconverted_invoice_count: item.unconverted_invoice_count ?? 0,
    remaining_amount: item.remaining_amount ?? 0,
    archived: item.is_archived ?? !item.is_active,
  };
};

export interface BudgetListFilter {
  unitId?: number;
  year?: number;
}

export const useDashboardService = () => {
  const api = useNuxtApp().$api as ApiClient;
  const getDashboardBudgets = async (filter: BudgetListFilter = {}): Promise<Budget[]> => {
    const params = Object.fromEntries(Object.entries({
      filter_specific_org_unit_id: filter.unitId,
      fiscal_year: filter.year,
      include_archived: true,
    }).filter(([, value]) => value !== undefined));
    const response = await api.get<DashboardBudget[]>('/api/v1/dashboard/budgets/overview', params);
    return response.map(transformDashboardBudgetFromBackend);
  };
  return { getDashboardBudgets };
};

export default useDashboardService;
