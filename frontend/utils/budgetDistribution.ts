import { lineNet } from './outgoingAmounts.ts';
import { decimalText, scaledDecimal as scaled } from './decimalInput.ts';
import type { DocumentLine } from '../services/outgoingDocument';

export interface BudgetShare { budget_id: number; amount: string; quantity?: string | null }
export interface DistributionLine { position: string; description: string; amount: string; quantity?: string | null; shares: BudgetShare[] }
export interface DistributionDraft {
  position: string; description: string; amount: string; quantity: string;
  mode: 'amount' | 'quantity' | 'percent'; shares: { budgetId: number | null; value: string }[];
}
export interface BudgetApproval { budget_id: number; budget_name: string; amount: string | number; approved_by: number | null; approved_at: string | null; lead_approved_by?: number | null; lead_approved_at?: string | null }
export const cents = (value: string | number) => scaled(value, 2);
export const positionCents = (value: string | number) => scaled(value, 2, true);
export function decimal(value: bigint, places = 2): string {
  const sign = value < 0n ? '-' : ''; value = value < 0n ? -value : value;
  const factor = 10n ** BigInt(places);
  return `${sign}${value / factor}.${String(value % factor).padStart(places, '0')}`;
}
const abs = (value: bigint) => value < 0n ? -value : value;
// Match Decimal ROUND_HALF_UP on both sides of zero.
function roundDivide(value: bigint, divisor: bigint): bigint {
  const magnitude = (abs(value) + abs(divisor) / 2n) / abs(divisor);
  return (value < 0n) !== (divisor < 0n) ? -magnitude : magnitude;
}

function basis(line: DistributionDraft, mode: DistributionDraft['mode']) {
  if (mode === 'quantity') return scaled(line.quantity, 6, true);
  if (mode === 'percent') return 100000000n;
  return positionCents(line.amount);
}
function portions(line: DistributionDraft, total: bigint, split = false): bigint[] {
  const denominator = split ? 2n : basis(line, line.mode);
  if (!denominator) return [];
  const weights = split ? [1n, 1n] : line.shares.map(s => scaled(s.value, line.mode === 'amount' ? 2 : 6, line.mode !== 'percent'));
  const complete = weights.every(weight => weight * denominator >= 0n) &&
    weights.reduce((a, b) => a + b, 0n) === denominator;
  let used = 0n;
  return weights.map((weight, index) => {
    // Keep existing allocations stable. Never spend the last cent twice when
    // several small shares round up (also enforced by DistributionLine).
    const remaining = total - used;
    const rounded = roundDivide(total * weight, denominator);
    const value = complete && (index === weights.length - 1 || abs(rounded) > abs(remaining)) ? remaining : rounded;
    used += value;
    return value;
  });
}
export function shareAmounts(line: DistributionDraft): string[] {
  try { return portions(line, positionCents(line.amount)).map(amount => decimal(amount)); }
  catch { return []; }
}

/** Start a two-way split, or convert an existing split to the requested mode. */
export function shareInputs(line: DistributionDraft, newMode?: DistributionDraft['mode']): string[] {
  const mode = newMode ?? line.mode;
  const places = mode === 'amount' ? 2 : 6;
  const count = newMode ? line.shares.length : 2;
  try {
    const values = portions(line, basis(line, mode), !newMode);
    if (values.length !== count) return Array(count).fill('');
    return values.map(value => decimal(value, places).replace(/\.?0+$/, ''));
  } catch { return Array(count).fill(''); }
}

export function distributionRemainder(lines: DistributionDraft[], total: string): bigint {
  return cents(total) - lines.reduce((sum, line) => sum + positionCents(line.amount), 0n);
}

export function distributionTotals(lines: DistributionDraft[], total: string, standardBudget?: number | null): Map<number, bigint> {
  const totals = new Map<number, bigint>();
  for (const line of lines) {
    const amounts = shareAmounts(line);
    line.shares.forEach(({ budgetId }, i) => {
      if (budgetId) totals.set(budgetId, (totals.get(budgetId) || 0n) + positionCents(amounts[i]!));
    });
  }
  if (standardBudget) totals.set(standardBudget, (totals.get(standardBudget) || 0n) + distributionRemainder(lines, total));
  return totals;
}

export function distributionError(lines: DistributionDraft[], total?: string, standardBudget?: number | null): string {
  try {
    const positions = new Set<string>();
    for (const line of lines) {
      if (!line.description.trim() || !line.position || positions.has(line.position)) return 'Bitte jede Position einmal und mit Beschreibung erfassen.';
      positions.add(line.position);
      const amount = positionCents(line.amount);
      if (!amount || (amount < 0n && line.position.startsWith('manual:'))) return 'Bitte einen gültigen Positionsbetrag eingeben.';
      const budgets = line.shares.map(s => s.budgetId);
      if (!budgets.length || budgets.some(b => !b)) return 'Bitte für jede Position und jeden Anteil ein Budget auswählen.';
      if (new Set(budgets).size !== budgets.length) return 'Bitte jeden Anteil einem anderen Budget zuordnen.';
      const parts = shareAmounts(line);
      if (parts.length !== line.shares.length) return 'Bitte gültige Anteile eingeben.';
      if (parts.some(p => positionCents(p) * amount < 0n)) return 'Die Anteile müssen das Vorzeichen des Positionsbetrags haben.';
      if (line.mode === 'amount') {
        if (parts.reduce((a, b) => a + positionCents(b), 0n) !== amount) return 'Die Beträge müssen genau den Positionsbetrag ergeben.';
      } else {
        const quantity = line.mode === 'quantity';
        const expected = basis(line, line.mode);
        if (expected < 0n && line.position.startsWith('manual:')) return 'Bitte eine positive Positionsmenge eingeben.';
        const values = line.shares.map(s => scaled(s.value, 6, quantity));
        if (values.some(v => v * expected <= 0n) || values.reduce((a, b) => a + b, 0n) !== expected) return quantity ? 'Die Teilmengen müssen dasselbe Vorzeichen haben und genau die Positionsmenge ergeben.' : 'Die Anteile müssen zusammen 100 % ergeben.';
      }
    }
    if (total !== undefined) {
      if (distributionRemainder(lines, total) < 0n) return 'Die erfassten Positionen überschreiten den Rechnungsbetrag.';
      for (const [budget, amount] of distributionTotals(lines, total, standardBudget)) {
        if (amount < 0n) return `Die Abzüge für Budget B${budget} übersteigen die zugeordneten Beträge.`;
      }
    }
    return '';
  } catch { return 'Bitte Beträge mit höchstens zwei und Mengen mit höchstens sechs Nachkommastellen eingeben.'; }
}

export function distributionPayload(lines: DistributionDraft[]): DistributionLine[] {
  const issue = distributionError(lines); if (issue) throw Error(issue);
  return lines.map(line => {
    const amounts = shareAmounts(line);
    return { position: line.position, description: line.description.trim(), amount: decimal(positionCents(line.amount)),
      quantity: line.mode === 'quantity' ? decimalText(line.quantity.trim()) : null,
      shares: line.shares.map((share, i) => ({ budget_id: share.budgetId!, amount: amounts[i]!,
        quantity: line.mode === 'quantity' ? decimalText(share.value.trim()) : null })) };
  });
}
export function distributionDraft(lines: DistributionLine[]): DistributionDraft[] {
  return lines.map(line => ({ position: line.position, description: line.description, amount: String(line.amount), quantity: String(line.quantity || ''),
    mode: line.quantity ? 'quantity' : 'amount', shares: line.shares.map(s => ({ budgetId: s.budget_id, value: String(line.quantity ? s.quantity : s.amount) })) }));
}

export function readDistributionSource(metadata: Record<string, unknown> | null) {
  const source = metadata?.posten;
  const invalid: string[] = [];
  const result: DistributionDraft[] = []; const groups = new Map<string, { base: bigint; tax: bigint }>();
  if (!Array.isArray(source)) return { lines: result, invalid };
  for (const [index, item] of source.entries()) {
    try {
      const net = positionCents(item.positions_gesamtpreis_netto);
      const rate = scaled(item.umsatzsteuersatz || '0', 2), key = `${item.steuerkategorie || ''}:${rate}`;
      const group = groups.get(key) || { base: 0n, tax: 0n }; group.base += net;
      const tax = roundDivide(group.base * rate, 10000n), amount = net + tax - group.tax;
      group.tax = tax; groups.set(key, group);
      if (!amount) continue;
      const quantity = item.menge ? decimalText(item.menge) : '';
      result.push({ position: String(item.positionsnummer || index + 1), description: String(item.beschreibung || `Position ${index + 1}`),
        amount: decimal(amount), quantity, mode: quantity ? 'quantity' : 'amount', shares: [] });
    } catch { invalid.push(String(item?.positionsnummer || index + 1)); }
  }
  try {
    const delta = distributionRemainder(result, String(metadata?.gesamtbetrag_brutto));
    const last = result.at(-1);
    if (last && abs(delta) <= 1n && positionCents(last.amount) + delta !== 0n) last.amount = decimal(positionCents(last.amount) + delta);
  } catch { /* The separately validated header total remains authoritative. */ }
  return { lines: result, invalid };
}

export function sourceDistributionLines(metadata: Record<string, unknown> | null) {
  return readDistributionSource(metadata).lines;
}

export function documentGrossAmounts(lines: DocumentLine[]): string[] {
  const amounts = lines.map(line => cents(lineNet(line)));
  const groups = new Map<string, number[]>();
  lines.forEach((line, index) => { const key = `${line.steuerkategorie}:${scaled(line.umsatzsteuersatz, 2)}`; const group = groups.get(key) || []; group.push(index); groups.set(key, group); });
  for (const indexes of groups.values()) {
    const rate = scaled(lines[indexes[0]!]!.umsatzsteuersatz, 2);
    let base = 0n, previousTax = 0n;
    for (const i of indexes) {
      base += amounts[i]!; const tax = roundDivide(base * rate, 10000n);
      amounts[i] = amounts[i]! + tax - previousTax; previousTax = tax;
    }
  }
  return amounts.map(value => decimal(value));
}

export function documentBudgetAllocation(lines: DocumentLine[], sectionBudgets: Record<string, number | null>, standardBudget: number | null): DistributionLine[] {
  const amounts = documentGrossAmounts(lines);
  return lines.flatMap((line, index) => {
    const amount = amounts[index]!;
    if (cents(amount) <= 0n) return [];
    const section = sectionBudgets[line.abschnitt_id || ''];
    const budget = section === undefined ? standardBudget : section;
    if (!budget) throw Error('Bitte jedem Abschnitt ein Budget zuordnen.');
    const quantity = line.menge.trim().replace(',', '.');
    return [{ position: String(index + 1), description: line.beschreibung, amount, quantity,
      shares: [{ budget_id: budget, amount, quantity }] }];
  });
}
