import type { Budget } from '../components/budget/types';

export interface BudgetOrgNode { id: number; name: string; children: BudgetOrgNode[] }
export interface PaymentFigures {
  budget: number; remaining: number; paidIncome: number; openIncome: number;
  paidExpense: number; openExpense: number;
}
export interface BudgetDetailFigures extends PaymentFigures {
  incomeTarget: number | null;
}
export interface BudgetGroup extends BudgetDetailFigures {
  id: number; name: string; direct: boolean; count: number;
}
const moneySum = (budgets: Budget[], key: keyof Budget) =>
  budgets.reduce((sum, budget) => sum + Math.round(Number(budget[key] || 0) * 100), 0) / 100;

export function sumBudgetFigures(budgets: Budget[]): BudgetDetailFigures {
  return {
    budget: moneySum(budgets, 'total_amount'), remaining: moneySum(budgets, 'remaining_amount'),
    incomeTarget: budgets.length > 0 && budgets.every(budget => budget.outgoing_target != null) ? moneySum(budgets, 'outgoing_target') : null,
    paidIncome: moneySum(budgets, 'incoming_amount'), openIncome: moneySum(budgets, 'outstanding_income_amount'),
    paidExpense: moneySum(budgets, 'paid_expense_total'), openExpense: moneySum(budgets, 'open_expense_total'),
  };
}

export function budgetOrgOptions(tree: BudgetOrgNode[], prefix = ''): { id: number; name: string }[] {
  return [...tree].sort((a, b) => a.name.localeCompare(b.name, 'de') || a.id - b.id).flatMap(node => {
    const name = prefix ? `${prefix} / ${node.name}` : node.name;
    return [{ id: node.id, name }, ...budgetOrgOptions(node.children, name)];
  });
}

/** Every budget belongs to exactly one row: the scope itself or its first child.
 * A single visible root represents the club; a forest gets a virtual club root.
 * Input budgets and the tree are already permission-filtered by the API. */
export function groupBudgetHierarchy(budgets: Budget[], tree: BudgetOrgNode[], selectedId?: number) {
  const nodes = new Map<number, BudgetOrgNode>();
  const collect = (node: BudgetOrgNode) => { if (nodes.has(node.id)) return; nodes.set(node.id, node); node.children.forEach(collect); };
  tree.forEach(collect);
  const scope = selectedId === undefined ? (tree.length === 1 ? tree[0] : undefined) : nodes.get(selectedId);
  if (selectedId !== undefined && !scope) return { name: 'Organisationseinheit', groups: [], budgets: [] as Budget[] };
  const buckets = new Map<number, { node: BudgetOrgNode; direct: boolean; budgets: Budget[] }>();
  const owners = new Map<number, number>();
  if (scope) {
    buckets.set(scope.id, { node: scope, direct: true, budgets: [] });
    owners.set(scope.id, scope.id);
  }
  const assign = (node: BudgetOrgNode, owner: number) => {
    if (owners.has(node.id)) return;
    owners.set(node.id, owner);
    node.children.forEach(child => assign(child, owner));
  };
  for (const child of [...(scope ? scope.children : tree)].sort((a, b) => a.name.localeCompare(b.name, 'de') || a.id - b.id)) {
    buckets.set(child.id, { node: child, direct: false, budgets: [] });
    assign(child, child.id);
  }
  const scoped = budgets.filter(budget => {
    const owner = owners.get(budget.organisationseinheitId!);
    if (owner === undefined) return false;
    buckets.get(owner)!.budgets.push(budget);
    return true;
  });
  const groups: BudgetGroup[] = [...buckets.values()].filter(bucket => bucket.budgets.length).map(bucket => ({
    id: bucket.node.id, name: bucket.node.name, direct: bucket.direct, count: bucket.budgets.length,
    ...sumBudgetFigures(bucket.budgets),
  }));
  return { name: scope?.name || 'Gesamtverein', groups, budgets: scoped };
}

export function barPercent(amount: number, scale: number): number {
  return scale > 0 ? Math.min(100, Math.max(0, amount / scale * 100)) : 0;
}

/** Each overview bar uses its own plan, including open amounts as a striped
 * segment. Only an overrun moves the original plan boundary inside the bar. */
export function budgetPaymentProgress(planned: number | null, paid: number, open: number) {
  const paidCents = Math.max(0, Math.round(paid * 100));
  const openCents = Math.max(0, Math.round(open * 100));
  if (planned === null) return { paidPercent: 0, openPercent: 0, markerPercent: null };
  const planCents = Math.max(0, Math.round(planned * 100));
  const totalCents = paidCents + openCents;
  const scale = Math.max(planCents, totalCents);
  return {
    paidPercent: barPercent(paidCents, scale),
    openPercent: barPercent(openCents, scale),
    markerPercent: totalCents > planCents ? barPercent(planCents, scale) : null,
  };
}

/** Cash achievement uses its own plan, never receivables or the opposite side.
 * Beyond the plan the fill stays full, and the marker shows plan / actual.
 * Unknown plans and zero plans are distinct; neither has a defined percentage. */
export function budgetTargetProgress(planned: number | null, paid: number) {
  const actualCents = Math.max(0, Math.round(paid * 100));
  if (planned === null) return { percent: null, fillPercent: 0, markerPercent: null, excess: 0 };
  const planCents = Math.max(0, Math.round(planned * 100));
  return {
    percent: planCents > 0 ? actualCents / planCents * 100 : null,
    fillPercent: actualCents > 0 ? barPercent(actualCents, Math.max(planCents, actualCents)) : 0,
    markerPercent: planCents > 0 ? barPercent(planCents, Math.max(planCents, actualCents)) : 0,
    excess: Math.max(0, actualCents - planCents) / 100,
  };
}
export const chartMoney = (amount: number) => new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 }).format(amount);
