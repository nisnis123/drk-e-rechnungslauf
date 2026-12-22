import { decimalText } from './decimalInput.ts';

export interface ProcessThresholds {
  leadership_information_eur_from: string;
  leadership_approval_eur_above: string;
}

export const defaultThresholds: ProcessThresholds = {
  leadership_information_eur_from: '500.00',
  leadership_approval_eur_above: '1000.00',
};

export const defaultWaiverLimit = '50.00';

export function parseThreshold(value: string, allowZero = false): string | null {
  const normalized = decimalText(value.trim());
  if (!/^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$/.test(normalized) || (!allowZero && Number(normalized) === 0)) return null;
  const [whole, cents = ''] = normalized.split('.');
  return `${whole}.${cents.padEnd(2, '0')}`;
}

export function validThresholds(value: ProcessThresholds, requireOrder = true): ProcessThresholds | null {
  const lower = parseThreshold(value.leadership_information_eur_from);
  const upper = parseThreshold(value.leadership_approval_eur_above);
  return lower && upper && (!requireOrder || Number(lower) < Number(upper))
    ? { leadership_information_eur_from: lower, leadership_approval_eur_above: upper } : null;
}

export function thresholdLabel(value: string): string {
  const parsed = parseThreshold(value);
  return parsed ? Number(parsed).toLocaleString('de-DE', { maximumFractionDigits: 2 }) : '…';
}
