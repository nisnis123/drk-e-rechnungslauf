import { decimalText } from './decimalInput.ts';

export const monitoringStages = [
  { key: 'yellow', flag: 'yellow_enabled', color: 'Gelb', title: 'Vorwarnung' },
  { key: 'orange', flag: 'orange_enabled', color: 'Orange', title: 'Überschreitung' },
  { key: 'red', flag: 'red_enabled', color: 'Rot', title: 'Budgetsperre' },
] as const;

export type StageKey = typeof monitoringStages[number]['key'];
type Threshold = StageKey | 'zero_limit';
export interface BudgetPolicy extends Record<Threshold, string>, Record<typeof monitoringStages[number]['flag'], boolean> {
  enabled: boolean;
  revision: number;
}

export function monitoringActive(policy: BudgetPolicy) {
  return policy.enabled && monitoringStages.some(stage => policy[stage.flag]);
}

// Keep the euro limit as a decimal string, including amounts beyond Number's exact cent range.
function decimal(raw: string, digits: number) {
  const match = /^(\d+)(?:[,.](\d{1,2}))?$/.exec(decimalText(String(raw).trim()));
  if (!match) return '';
  const whole = match[1]!.replace(/^0+(?=\d)/, '');
  const fraction = (match[2] || '').replace(/0+$/, '');
  if (whole.length > digits || (whole === '0' && !fraction)) return '';
  return fraction ? whole + '.' + fraction : whole;
}

export function normalizedPolicy(policy: BudgetPolicy): BudgetPolicy {
  return {
    ...policy, yellow: decimal(policy.yellow, 10), orange: decimal(policy.orange, 10),
    red: decimal(policy.red, 10), zero_limit: decimal(policy.zero_limit, 16),
  };
}

export function policyFields(policy: BudgetPolicy): BudgetPolicy {
  const fields = normalizedPolicy(policy);
  for (const key of ['yellow', 'orange', 'red', 'zero_limit'] as const) {
    fields[key] = fields[key].replace('.', ',');
  }
  return fields;
}

export function thresholdError(policy: BudgetPolicy) {
  if (!policy.yellow || !policy.orange || !policy.red)
    return 'Geben Sie für jede Stufe einen positiven Prozentsatz mit höchstens zehn Vor- und zwei Nachkommastellen ein.';
  if (!(Number(policy.yellow) < Number(policy.orange) && Number(policy.orange) < Number(policy.red)))
    return 'Gelb muss unter Orange liegen und Orange unter Rot. Das gilt auch für ausgeschaltete Stufen.';
  return '';
}

export function invalidStage(policy: BudgetPolicy, key: StageKey) {
  if (!policy[key]) return true;
  const yellowOrder = !!policy.yellow && !!policy.orange && Number(policy.yellow) >= Number(policy.orange);
  const redOrder = !!policy.orange && !!policy.red && Number(policy.orange) >= Number(policy.red);
  return (key !== 'red' && yellowOrder) || (key !== 'yellow' && redOrder);
}

export function policyChanges(before: BudgetPolicy, after: BudgetPolicy) {
  const changes: { label: string; from: string; to: string }[] = [];
  function compare(key: Exclude<keyof BudgetPolicy, 'revision'>, label: string) {
    const display = (value: string | boolean) => typeof value === 'boolean'
      ? (value ? 'Ein' : 'Aus') : value.replace('.', ',') + (key === 'zero_limit' ? ' €' : ' %');
    if (before[key] !== after[key]) changes.push({ label, from: display(before[key]), to: display(after[key]) });
  }
  compare('enabled', 'Vereinsweit');
  for (const stage of monitoringStages) {
    compare(stage.flag, stage.color);
    compare(stage.key, stage.title);
  }
  compare('zero_limit', '0-€-Budgets');
  return changes;
}

export function scaleMaximum(red: number) {
  return Math.max(125, Math.ceil(red * 1.12 / 5) * 5);
}

// Strict ordering also applies to switches that are temporarily off.
export function sliderBounds(policy: BudgetPolicy, key: StageKey, maximum: number) {
  const below = key === 'red' ? policy.orange : key === 'orange' ? policy.yellow : '0';
  const above = key === 'yellow' ? policy.orange : key === 'orange' ? policy.red : null;
  return {
    min: (Math.round(Number(below) * 100) + 1) / 100,
    max: above ? (Math.round(Number(above) * 100) - 1) / 100 : Math.min(maximum, 9999999999.99),
  };
}
