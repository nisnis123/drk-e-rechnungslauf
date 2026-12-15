import { lineNet } from './outgoingAmounts.ts';
import type { DocumentLine } from '../services/outgoingDocument';

export interface BudgetShare { budget_id: number; amount: string; quantity?: string | null }
export interface DistributionLine { position: string; description: string; amount: string; quantity?: string | null; shares: BudgetShare[] }
export interface DistributionDraft {
  position: string; description: string; amount: string; quantity: string;
  mode: 'amount' | 'quantity' | 'percent'; shares: { budgetId: number | null; value: string }[];
}
export interface BudgetApproval { budget_id: number; budget_name: string; amount: string | number; approved_by: number | null; approved_at: string | null; lead_approved_by?: number | null; lead_approved_at?: string | null }
function scaled(value: string | number, places: number): bigint {
  const text = String(value).trim().replace(',', '.');
  if (!new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`).test(text)) throw Error('Bitte gültige positive Zahlen eingeben.');
  const [whole, fraction = ''] = text.split('.');
  return BigInt(whole!) * 10n ** BigInt(places) + BigInt(fraction.padEnd(places, '0'));
}
export const cents = (value: string | number) => scaled(value, 2);
export function decimal(value: bigint, places = 2): string {
  const sign = value < 0n ? '-' : ''; value = value < 0n ? -value : value;
  const factor = 10n ** BigInt(places);
  return `${sign}${value / factor}.${String(value % factor).padStart(places, '0')}`;
}
const roundDivide = (value: bigint, divisor: bigint) => (value + divisor / 2n) / divisor;

export function shareAmounts(line: DistributionDraft): string[] {
  try {
    if (line.mode === 'amount') return line.shares.map(s => decimal(cents(s.value)));
    const denominator = line.mode === 'quantity' ? scaled(line.quantity, 6) : 100000000n;
    if (denominator <= 0n) return [];
    const weights = line.shares.map(s => scaled(s.value, 6));
    const complete = weights.reduce((a, b) => a + b, 0n) === denominator;
    const total = cents(line.amount); let used = 0n;
    return weights.map((weight, index) => {
      const amount = complete && index === weights.length - 1 ? total - used : roundDivide(total * weight, denominator);
      used += amount; return decimal(amount);
    });
  } catch { return []; }
}

export function distributionError(lines: DistributionDraft[], total?: string): string {
  try {
    const positions = new Set<string>(); let allocated = 0n;
    for (const line of lines) {
      if (!line.description.trim() || !line.position || positions.has(line.position)) return 'Bitte jede Position einmal und mit Beschreibung erfassen.';
      positions.add(line.position);
      const amount = cents(line.amount); if (amount <= 0n) return 'Positionsbeträge müssen größer als null sein.';
      allocated += amount;
      const budgets = line.shares.map(s => s.budgetId);
      if (!budgets.length || budgets.some(b => !b) || new Set(budgets).size !== budgets.length) return 'Bitte jeden Anteil einem anderen Budget zuordnen.';
      const parts = shareAmounts(line);
      if (parts.length !== line.shares.length || parts.some(p => cents(p) < 0n)) return 'Bitte gültige Anteile eingeben.';
      if (line.mode === 'amount') {
        if (parts.reduce((a, b) => a + cents(b), 0n) !== amount) return 'Die Beträge müssen genau den Positionsbetrag ergeben.';
      } else {
        const expected = line.mode === 'quantity' ? scaled(line.quantity, 6) : 100000000n;
        const values = line.shares.map(s => scaled(s.value, 6));
        if (values.some(v => v <= 0n) || values.reduce((a, b) => a + b, 0n) !== expected) return line.mode === 'quantity' ? 'Die Teilmengen müssen genau die Positionsmenge ergeben.' : 'Die Anteile müssen zusammen 100 % ergeben.';
      }
    }
    if (total !== undefined && allocated > cents(total)) return 'Die erfassten Positionen überschreiten den Rechnungsbetrag.';
    return '';
  } catch { return 'Bitte Beträge mit höchstens zwei und Mengen mit höchstens sechs Nachkommastellen eingeben.'; }
}

export function distributionPayload(lines: DistributionDraft[]): DistributionLine[] {
  const issue = distributionError(lines); if (issue) throw Error(issue);
  return lines.map(line => ({ position: line.position, description: line.description.trim(), amount: decimal(cents(line.amount)),
    quantity: line.mode === 'quantity' ? line.quantity.replace(',', '.') : null,
    shares: line.shares.map((share, i) => ({ budget_id: share.budgetId!, amount: shareAmounts(line)[i]!,
      quantity: line.mode === 'quantity' ? share.value.replace(',', '.') : null })) }));
}
export function distributionDraft(lines: DistributionLine[]): DistributionDraft[] {
  return lines.map(line => ({ position: line.position, description: line.description, amount: String(line.amount), quantity: String(line.quantity || ''),
    mode: line.quantity ? 'quantity' : 'amount', shares: line.shares.map(s => ({ budgetId: s.budget_id, value: String(line.quantity ? s.quantity : s.amount) })) }));
}

export function sourceDistributionLines(metadata: Record<string, unknown> | null): DistributionDraft[] {
  const source = metadata?.posten;
  if (!Array.isArray(source)) return [];
  const result: DistributionDraft[] = []; const groups = new Map<string, { base: bigint; tax: bigint }>();
  for (const [index, item] of source.entries()) {
    try {
      const net = cents(item.positions_gesamtpreis_netto);
      const rate = scaled(item.umsatzsteuersatz || '0', 2), key = `${item.steuerkategorie || ''}:${rate}`;
      const group = groups.get(key) || { base: 0n, tax: 0n }; group.base += net;
      const tax = roundDivide(group.base * rate, 10000n), amount = net + tax - group.tax;
      group.tax = tax; groups.set(key, group);
      if (amount <= 0n) continue;
      result.push({ position: String(item.positionsnummer || index + 1), description: String(item.beschreibung || `Position ${index + 1}`), amount: decimal(amount), quantity: item.menge ? String(item.menge) : '', mode: item.menge ? 'quantity' : 'amount', shares: [] });
    } catch { /* Missing source amounts are retained in the standard-budget remainder. */ }
  }
  try {
    const delta = cents(String(metadata?.gesamtbetrag_brutto)) - result.reduce((a, b) => a + cents(b.amount), 0n);
    if (result.length && (delta < 0n ? -delta : delta) <= 1n && cents(result[result.length - 1]!.amount) + delta > 0n) result[result.length - 1]!.amount = decimal(cents(result[result.length - 1]!.amount) + delta);
  } catch { /* The separately validated header total remains authoritative. */ }
  return result;
}

export function documentGrossAmounts(lines: DocumentLine[]): string[] {
  const amounts = lines.map(line => cents(lineNet(line)));
  const groups = new Map<string, number[]>();
  lines.forEach((line, index) => { const key = `${line.steuerkategorie}:${line.umsatzsteuersatz.replace(',', '.')}`; const group = groups.get(key) || []; group.push(index); groups.set(key, group); });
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
