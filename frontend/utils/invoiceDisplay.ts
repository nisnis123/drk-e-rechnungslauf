import { decimalText } from './decimalInput.ts';

import type { IssuedCredit } from '~/types/invoiceCorrection';

type QuantitySource = string | number | null | undefined;

/** Format quantities exactly, omitting only insignificant fractional zeros. */
export function invoiceQuantity(value: QuantitySource): string {
  if (value == null || value === '') return 'Nicht hinterlegt';
  const match = /^(-?)(\d+)(?:[.,](\d+))?$/.exec(String(value));
  if (!match) return 'Nicht lesbar';
  const fraction = (match[3] || '').replace(/0+$/, '');
  return match[1] + match[2]!.replace(/\B(?=(\d{3})+(?!\d))/g, '.') + (fraction ? ',' + fraction : '');
}

// Common UN/ECE Rec 20 and Rec 21 units used in invoices:
// https://docs.peppol.eu/poacc/billing/3.0/codelist/UNECERec20/
const invoiceUnits: Record<string, string | readonly [string, string]> = {
  H87: 'Stück', C62: ['Einheit', 'Einheiten'],
  E48: ['Dienstleistungseinheit', 'Dienstleistungseinheiten'],
  '1I': ['Pauschale', 'Pauschalen'], SET: ['Set', 'Sets'],
  PR: ['Paar', 'Paare'], DZN: 'Dutzend',
  HUR: ['Stunde', 'Stunden'], MIN: ['Minute', 'Minuten'], SEC: ['Sekunde', 'Sekunden'],
  DAY: ['Tag', 'Tage'], WEE: ['Woche', 'Wochen'], MON: ['Monat', 'Monate'], ANN: ['Jahr', 'Jahre'],
  E49: ['Arbeitstag', 'Arbeitstage'],
  KGM: 'kg', GRM: 'g', MGM: 'mg', TNE: 't',
  MTR: 'm', KMT: 'km', CMT: 'cm', MMT: 'mm', MTK: 'm²', MTQ: 'm³',
  LTR: 'Liter', MLT: 'ml', HLT: 'hl',
  KWH: 'kWh', MWH: 'MWh', KWT: 'kW', WTT: 'W',
  XPK: ['Packung', 'Packungen'], XPA: ['Päckchen', 'Päckchen'],
  XCT: ['Karton', 'Kartons'], XBX: ['Kiste', 'Kisten'], XBG: ['Beutel', 'Beutel'],
  XBO: ['Flasche', 'Flaschen'], XRO: ['Rolle', 'Rollen'], XPX: ['Palette', 'Paletten'],
};

/** Translate known codes; preserve unknown codes and existing free-text units. */
export function invoiceUnit(value: string | null | undefined, quantity?: QuantitySource): string {
  const code = value?.trim() || '';
  const label = Object.hasOwn(invoiceUnits, code.toUpperCase()) ? invoiceUnits[code.toUpperCase()] : undefined;
  if (!label) return code;
  if (typeof label === 'string') return label;
  const singular = quantity != null && /^-?0*1(?:[.,]0+)?$/.test(String(quantity));
  return label[singular ? 0 : 1];
}

/** Present exact API decimal strings without rounding them through Number. */
export function invoiceMoney(value: string | number | null | undefined, currency = 'EUR'): string {
  if (value == null) return 'Nicht hinterlegt';
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value));
  if (!match) return 'Ungültiger Betrag';
  return match[1] + match[2]!.replace(/\B(?=(\d{3})+(?!\d))/g, '.') + ',' +
    (match[3] || '').padEnd(2, '0') + ' ' + currency;
}

/** Invoice dates represent calendar dates, not instants in the viewer's zone. */
export function invoiceDate(value: string | null | undefined): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(value || '');
  return match ? `${match[3]}.${match[2]}.${match[1]}` : 'Nicht hinterlegt';
}

/** Database event timestamps are UTC even when legacy responses omit the Z. */
export function invoiceTimestamp(value: string | null | undefined, timeZone?: string): string {
  if (!value) return 'Nicht hinterlegt';
  const date = new Date(/Z$|[+-]\d{2}:?\d{2}$/.test(value) ? value : value + 'Z');
  return Number.isNaN(date.getTime()) ? 'Nicht hinterlegt' : date.toLocaleString('de-DE', { timeZone });
}

export function invoiceClosed(invoice: { is_archived: boolean; status: string; is_paid?: boolean }): boolean {
  return invoice.is_archived || invoice.is_paid === true ||
    ['PAID', 'paid', 'rejected', 'archived', 'ARCHIVED', 'OUT_PAYMENT_RECEIVED_BOOKED', 'OUT_PROCESS_CLOSED'].includes(invoice.status);
}

/** Sum cents separately per currency; never imply an exchange rate. */
export function invoiceTotals(items: Array<{ amount: string | number; currency?: string }>): string {
  const totals = new Map<string, bigint>();
  for (const item of items) {
    const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(decimalText(item.amount));
    if (!match) return 'Summe nicht verfügbar';
    const cents = (BigInt(match[2]!) * 100n + BigInt((match[3] || '').padEnd(2, '0'))) * (match[1] ? -1n : 1n);
    const currency = item.currency || 'EUR';
    totals.set(currency, (totals.get(currency) || 0n) + cents);
  }
  if (!totals.size) return 'Keine offenen Rechnungen';
  return [...totals.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([currency, total]) => {
    const absolute = total < 0n ? -total : total;
    return invoiceMoney(`${total < 0n ? '-' : ''}${absolute / 100n}.${String(absolute % 100n).padStart(2, '0')}`, currency);
  }).join(' · ');
}
export function creditStatus(credit: IssuedCredit): string {
  if (credit.refund_status === 'PAID') return 'Ausgezahlt';
  if (credit.refund_status === 'rejected') return 'Abgelehnt';
  if (credit.refund_invoice_id) return credit.state === 'issued' ? 'Auszahlung offen' : 'In Freigabe und Zustellung';
  return credit.state === 'issued' ? 'Zustellung dokumentiert' : 'Versand vorgemerkt';
}
