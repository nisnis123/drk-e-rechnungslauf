import type { Budget } from '../components/budget/types';
import { budgetStatusPriority } from '../types/budgetMonitoring.ts';

export type BudgetSortKey = 'status' | 'unit' | 'description' | 'planned' | 'used' | 'remaining' | 'incomeTarget' | 'income';
export type SortDirection = 'asc' | 'desc';
const collator = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });
export function expensePlan(row: Budget): number {
  return Number(row.total_amount ?? String(row.betrag || '0').replace(/\./g, '').replace(',', '.').replace(/[^\d.-]/g, ''));
}
export function remainingBudget(row: Budget): number {
  return Number(row.remaining_amount ?? expensePlan(row) - Number(row.used_amount || 0));
}
function value(row: Budget, key: BudgetSortKey): string | number | null {
  switch (key) {
    case 'status': return budgetStatusPriority(row.monitoring);
    case 'unit': return row.organisationseinheit;
    case 'description': return row.beschreibung;
    case 'planned': return expensePlan(row);
    case 'used': return Number(row.used_amount || 0);
    case 'remaining': return remainingBudget(row);
    case 'incomeTarget': return row.outgoing_target == null ? null : Number(row.outgoing_target);
    case 'income': return Number(row.incoming_amount || 0);
  }
}
export function sortBudgetRows(rows: Budget[], key: BudgetSortKey = 'status', direction: SortDirection = 'asc'): Budget[] {
  return [...rows].sort((a, b) => {
    const left = value(a, key), right = value(b, key);
    const compared = left === null ? (right === null ? 0 : 1) : right === null ? -1 :
      typeof left === 'string' && typeof right === 'string' ? collator.compare(left, right) : Number(left) - Number(right);
    return (direction === 'asc' ? compared : -compared) ||
      collator.compare(a.organisationseinheit, b.organisationseinheit) ||
      collator.compare(a.beschreibung, b.beschreibung) || a.id - b.id;
  });
}
export function incomeAchievement(paid: number, target: number | null | undefined): 'none' | 'progress' | 'met' {
  if (target == null || target <= 0) return 'none';
  const cents = Math.round(paid * 100), planned = Math.round(target * 100);
  return cents >= planned ? 'met' : cents * 100 >= planned * 80 ? 'progress' : 'none';
}
