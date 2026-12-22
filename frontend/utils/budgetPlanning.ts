export type Unit = { id: number; name: string; depth: number };
export type PlanRow = {
  id: number | null;
  previous_budget_id: number | null;
  name: string;
  org_unit_id: number;
  total_amount: string | number;
  outgoing_target: string | number | null;
  plan_status?: 'released' | 'carried' | 'provisional';
  action: 'keep' | 'archive' | 'delete';
  can_delete?: boolean;
};
export type Previous = PlanRow & {
  id: number;
  paid_expense_total: string;
  paid_income_total: string;
  is_archived: boolean;
  already_transferred?: boolean;
};
export type Limits = {
  enabled: boolean; yellow: number; orange: number; red: number;
  yellow_enabled: boolean; orange_enabled: boolean; red_enabled: boolean;
};
export type Plan = {
  year: number; current_year: number; actor_id: number; revision: number; fingerprint: string;
  units: Unit[]; monitoring: Limits; rows: PlanRow[]; previous: Previous[];
  draft: { rows: PlanRow[]; base: PlanRow[]; fingerprint: string } | null;
};
export type EditRow = Omit<PlanRow,'total_amount'|'outgoing_target'> & {
  total_amount: string; outgoing_target: string; key: string;
};
export type LocalPlan = { rows: EditRow[]; fingerprint: string; revision: number; base: PlanRow[] };

const number = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 2 });
const fraction = new Intl.NumberFormat('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export function format(value: number) {
  return Number.isInteger(value) ? number.format(value) : fraction.format(value);
}
export function planCents(value: string) {
  const clean = value.trim().replace(/\s*€$/, '');
  // A dot with three trailing digits is a German thousands separator.
  const german = /^(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d{1,2}0*)?$/.test(clean);
  if (!german && !/^\d+\.\d{1,2}0*$/.test(clean)) return null;
  const amount = Number(german ? clean.replaceAll('.', '').replace(',', '.') : clean);
  return amount < 1e12 ? Math.round(amount * 100) : null;
}
export function toRequest(row: EditRow): PlanRow {
  const { id, previous_budget_id, org_unit_id, action } = row;
  const name = row.name.trim();
  const expense = planCents(row.total_amount);
  const income = row.outgoing_target.trim() ? planCents(row.outgoing_target) : undefined;
  if (!name || !org_unit_id || expense === null || income === null) {
    throw new Error('Bitte Einheit, Namen und nicht negative Beträge mit maximal zwei Nachkommastellen eintragen.');
  }
  return { id, previous_budget_id, org_unit_id, name, action,
    total_amount: (expense / 100).toFixed(2), outgoing_target: income === undefined ? null : (income / 100).toFixed(2) };
}

export function asEdit(row: PlanRow): EditRow {
  return { ...row, key: row.id ? 'id-' + row.id : crypto.randomUUID(),
    total_amount: format(Number(row.total_amount)), outgoing_target: row.outgoing_target == null ? '' : format(Number(row.outgoing_target)) };
}
export function sortRows(rows: EditRow[], units: Unit[]) {
  const order = new Map(units.map((u,i) => [u.id, i]));
  return rows.sort((a,b) => (order.get(a.org_unit_id) ?? Infinity) - (order.get(b.org_unit_id) ?? Infinity)
    || a.name.localeCompare(b.name, 'de') || (a.id || 0) - (b.id || 0));
}

export function previousFor(row: PlanRow | EditRow, plan: Plan) {
  if (row.previous_budget_id != null) return plan.previous.find(p => p.id === row.previous_budget_id);
  // Before the migration older copies had no persistent predecessor.
  const matches = plan.previous.filter(p => !p.already_transferred && p.org_unit_id === row.org_unit_id &&
    p.name.trim().toLocaleLowerCase('de') === row.name.trim().toLocaleLowerCase('de'));
  return matches.length === 1 ? matches[0] : undefined;
}

export function transfer(plan: Plan, rows: EditRow[]) {
  let count = 0;
  for (const previous of plan.previous) {
    if (previous.is_archived || !plan.units.some(u => u.id === previous.org_unit_id)) continue;
    const existing = rows.find(r => r.previous_budget_id === previous.id) ||
      rows.find(r => !r.previous_budget_id && previousFor(r,plan)?.id === previous.id);
    if (existing) {
      // Only prefill untouched zero plans. Never reset a released budget or overwrite an edit.
      if (existing.action !== 'keep' || !existing.id || existing.plan_status === 'released' ||
          planCents(existing.total_amount) !== 0 || planCents(existing.outgoing_target || '0') !== 0) continue;
      existing.total_amount = format(Number(previous.total_amount));
      existing.outgoing_target = previous.outgoing_target == null ? '' : format(Number(previous.outgoing_target));
    } else {
      if (previous.already_transferred) continue;
      rows.push(asEdit({ id: null, name: previous.name, org_unit_id: previous.org_unit_id, previous_budget_id: previous.id,
        total_amount: previous.total_amount, outgoing_target: previous.outgoing_target, can_delete: true, action: 'keep' }));
    }
    count++;
  }
  sortRows(rows, plan.units);
  return count;
}

export function restore(plan: Plan, local?: LocalPlan) {
  const draft = plan.draft;
  const source = local || draft;
  const pending = local?.rows.map(r => ({ ...r })) ?? draft?.rows.map(asEdit) ?? [];
  const rows: EditRow[] = [];
  let conflict = Boolean(local && local.revision !== plan.revision);
  for (const live of plan.rows) {
    const index = pending.findIndex(r => r.id === live.id ||
      (!r.id && r.previous_budget_id != null && r.previous_budget_id === live.previous_budget_id));
    if (index < 0) {
      rows.push(asEdit(live));
      continue;
    }
    const row = pending.splice(index, 1)[0]!;
    const original = source?.base.find(b => b.id === live.id);
    const fresh = asEdit(live);
    if (original) {
      const before = asEdit(original);
      for (const field of ['name','total_amount','outgoing_target','org_unit_id'] as const) {
        if (row[field] === before[field]) Object.assign(row, { [field]: fresh[field] });
        else if (fresh[field] !== before[field] && row[field] !== fresh[field]) conflict = true;
      }
    } else if (live.plan_status === 'released') conflict = true;
    if (row.action === 'delete' && !live.can_delete) {
      // Never silently turn a deletion into another destructive action.
      row.action = 'keep';
      conflict = true;
    }
    rows.push({ ...row, id: live.id, previous_budget_id: live.previous_budget_id,
      can_delete: live.can_delete, plan_status: live.plan_status });
  }
  for (const row of pending) {
    if (row.id || (row.previous_budget_id && plan.previous.some(p => p.id === row.previous_budget_id && p.already_transferred))) {
      conflict = true;
      continue;
    }
    rows.push({ ...row, can_delete: true });
  }
  return { rows: sortRows(rows, plan.units), conflict };
}

export function indicator(actual: number, planned: number, income: boolean, limits: Limits) {
  if (planned <= 0) return null;
  const ratio = actual * 100 / planned;
  const yellow = Number(limits.yellow), orange = Number(limits.orange), red = Number(limits.red);
  const color = !limits.enabled ? 'neutral' :
    limits.red_enabled && (income ? ratio < yellow : ratio >= red) ? 'red' :
    limits.orange_enabled && (income ? ratio < 200 - red : ratio >= orange) ? 'orange' :
    limits.yellow_enabled && (income ? ratio < orange : ratio >= yellow) ? 'yellow' : 'green';
  return { label: number.format(Math.round(ratio * 10) / 10) + ' %', color };
}
