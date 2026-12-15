export interface SourceCorrection { original: unknown; value: unknown }
export type SourceCorrections = Record<string, SourceCorrection>;

function normalized(key: string, value: unknown): string {
  if (value == null || value === '') return '';
  if (['amount', 'payment_amount', 'total_net_amount', 'total_tax_amount', 'discount_percentage'].includes(key)) {
    const amount = Number(String(value).replace(',', '.'));
    return Number.isFinite(amount) ? String(amount) : String(value);
  }
  if (key.endsWith('_date') || key.startsWith('service_period_')) return String(value).slice(0, 10);
  if (key === 'iban') return String(value).replace(/\s/g, '').toUpperCase();
  return String(value);
}

export function incomingCorrections(source: Record<string, unknown>, current: Record<string, unknown>): SourceCorrections {
  return Object.fromEntries(Object.entries(source).filter(([key, value]) => key in current &&
    normalized(key, value) !== normalized(key, current[key])).map(([key, original]) => [key, { original, value: current[key] }]));
}
