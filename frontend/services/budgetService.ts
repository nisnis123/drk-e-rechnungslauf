import type { BudgetMonitoring } from '~/types/budgetMonitoring';
import { useNuxtApp } from '#app';
import type { ApiClient } from '~/composables/useApi';

interface DonationSetting {
  is_donation_default?: boolean;
  expected_donation_budget_id?: number | null;
}

export interface BudgetCreate extends DonationSetting {
  name: string;
  description?: string;
  total_amount: number;
  outgoing_target?: number;
  start_date?: string;
  end_date?: string;
  org_unit_id?: number;
  notes?: string;
  color?: string;
  monitoring_enabled?: boolean;
  monitoring_reason?: string | null;
  monitoring_reference?: string | null;
  monitoring?: BudgetMonitoring;
}

export interface BudgetUpdate extends DonationSetting {
  name?: string;
  description?: string;
  total_amount?: number;
  outgoing_target?: number;
  start_date?: string;
  end_date?: string;
  notes?: string;
  color?: string;
  monitoring_enabled?: boolean;
  monitoring_reason?: string | null;
  monitoring_reference?: string | null;
  monitoring?: BudgetMonitoring;
}

export interface Budget {
  is_donation_default?: boolean;
  plan_status?: "released" | "carried" | "provisional";
  id: number;
  name: string;
  description?: string;
  total_amount: number;
  outgoing_target?: number | null;
  start_date?: string;
  end_date?: string;
  org_unit_id?: number;
  org_unit_name?: string;
  notes?: string;
  color?: string;
  monitoring_enabled?: boolean;
  monitoring_reason?: string | null;
  monitoring_reference?: string | null;
  monitoring?: BudgetMonitoring;
  remaining_amount: number;
  outgoing_amount: number;
  created_at: string;
  updated_at: string;
  usage_percentage: number | null;
  is_active: boolean;
  is_archived?: boolean;
  retention_purged_at?: string | null;
  // Für Dashboard
  used_amount?: number;
}

export type JournalBudget = Pick<Budget, 'id' | 'name' | 'monitoring'>;

export interface BudgetList {
  items: Budget[];
  total: number;
  page: number;
  pages: number;
  size: number;
}

export interface BudgetCopyRequest {
  source_year: number;
  target_year: number;
  copy_active_only?: boolean;
  copy_archived?: boolean;
}

export interface BudgetCopyResult {
  source_year: number;
  target_year: number;
  budgets_found: number;
  budgets_copied: number;
  budgets_skipped: number;
  copied_budgets: Array<{
    source_id: number;
    new_id: number;
    name: string;
    total_amount: number;
    org_unit_id: number;
    start_date: string;
    end_date: string;
  }>;
  errors: string[];
}

export const useBudgetService = () => {
  const nuxtApp = useNuxtApp();
  const api = nuxtApp.$api as ApiClient;


  const getBudgets = async (
    page: number = 1,
    page_size: number = 10,
    search?: string,
    org_unit_id?: number,
    is_active?: boolean,
    is_archived?: boolean,
    fiscal_year?: number
  ): Promise<BudgetList> => {
    const params: Record<string, unknown> = { page, page_size };

    if (fiscal_year !== undefined) params.fiscal_year = fiscal_year;
    if (search !== undefined) params.search = search;
    if (org_unit_id !== undefined) params.filter_specific_org_unit_id = org_unit_id;
    if (is_active !== undefined) params.is_active = is_active;
    if (is_archived !== undefined) params.is_archived = is_archived;

    return await api.get<BudgetList>("/api/v1/budgets/", params);
  };

  const getBudget = async (id: number): Promise<Budget> => {
    return await api.get<Budget>(`/api/v1/budgets/${id}`);
  };

  const createBudget = async (budget: BudgetCreate): Promise<Budget> => {
    return await api.post<Budget>("/api/v1/budgets/", budget);
  };

  const updateBudget = async (
    id: number,
    budget: BudgetUpdate
  ): Promise<Budget> => {
    return await api.put<Budget>(`/api/v1/budgets/${id}`, budget);
  };

  const deleteBudget = async (id: number): Promise<null> => {
    await api.delete(`/api/v1/budgets/${id}`);
    return null;
  };

  const archiveBudget = async (id: number): Promise<Budget> => {
    return await api.patch<Budget>(`/api/v1/budgets/${id}/archive`);
  };

  const reactivateBudget = async (id: number): Promise<Budget> => {
    return await api.patch<Budget>(`/api/v1/budgets/${id}/reactivate`);
  };

  const copyBudgetsToNewYear = async (copyRequest: BudgetCopyRequest): Promise<BudgetCopyResult> => {
    return await api.post<BudgetCopyResult>("/api/v1/budgets/copy-year", copyRequest);
  };

  return {
    getBudgets,
    getBudget,
    createBudget,
    updateBudget,
    deleteBudget,
    archiveBudget,
    reactivateBudget,
    copyBudgetsToNewYear,
  };
};

// Hilfsfunktionen für Rechnungen <-> Budget

/**
 * Formatiert ein Budget für die Anzeige in Dropdown-Listen
 */
export function formatBudgetOption(budget: Budget): string {
  const name = budget.name || `Budget ${budget.id}`;
  const available = budget.remaining_amount || 0;
  return `${name} (Verfügbar: ${formatCurrency(available)})`;
}

/**
 * Formatiert einen Betrag als Währung
 */
export function formatCurrency(amount: number): string {
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR'
  }).format(amount);
}
