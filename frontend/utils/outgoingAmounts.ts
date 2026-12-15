// Integer arithmetic mirrors the server's half-up line rounding. Only a draft
// estimate; the independently validated server document remains authoritative.
function scaled(value: string | undefined, places: number): bigint {
  const text = (value || '0').trim().replace(',', '.');
  if (!new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`).test(text)) throw Error('decimal');
  const [whole, fraction = ''] = text.split('.');
  return BigInt(whole!) * 10n ** BigInt(places) + BigInt(fraction.padEnd(places, '0'));
}
export function lineNet(line: { menge: string; einzelpreis_netto: string; rabatt_prozent: string; rabatt_betrag?: string }): string {
  try {
    const base = (scaled(line.menge, 6) * scaled(line.einzelpreis_netto, 6) + 5000000000n) / 10000000000n;
    const absolute = scaled(line.rabatt_betrag, 2), rate = scaled(line.rabatt_prozent, 2);
    if (absolute && rate || rate > 10000n || absolute > base) return '—';
    const net = base - (absolute || (base * rate + 5000n) / 10000n);
    return `${net / 100n},${String(net % 100n).padStart(2, '0')}`;
  } catch { return '—'; }
}
export function dueDate(date: string, days: number): string {
  const value = new Date(`${date}T12:00:00Z`);
  if (!Number.isFinite(value.getTime())) return '';
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export const MIN_PAYMENT_DAYS = 14;
export function paymentDaysError(value: unknown): string {
  if (value !== '' && value != null && Number.isFinite(Number(value)) && Number(value) < MIN_PAYMENT_DAYS)
    return `Das Zahlungsziel muss mindestens ${MIN_PAYMENT_DAYS} Tage betragen.`;
  if (!Number.isInteger(Number(value)) || Number(value) > 365 || value === '' || value == null)
    return `Bitte ein Zahlungsziel von ${MIN_PAYMENT_DAYS} bis 365 ganzen Tagen eingeben.`;
  return '';
}

export function standardPaymentTerms(days: number, manualInvoiceDate = false): string {
  const reference = manualInvoiceDate ? 'nach Versand der Rechnung' : 'nach Rechnungsdatum';
  return `Bitte überweisen Sie den Rechnungsbetrag innerhalb von ${days} Tagen ${reference} unter Angabe der Rechnungsnummer.`;
}

export function isStandardPaymentTerms(text: string): boolean {
  const days = Number(/innerhalb von (\d+) Tagen/.exec(text)?.[1]);
  return Number.isInteger(days) && (text === standardPaymentTerms(days) || text === standardPaymentTerms(days, true));
}

export function paymentDeadlineError(invoiceDate: string, deadline: string): string {
  const earliest = dueDate(invoiceDate, MIN_PAYMENT_DAYS);
  if (earliest && (!deadline || deadline < earliest))
    return `Das Zahlungsziel muss mindestens ${MIN_PAYMENT_DAYS} Tage nach dem Rechnungsdatum liegen. Bitte wählen Sie den ${earliest.split('-').reverse().join('.')} oder ein späteres Datum.`;
  return '';
}
