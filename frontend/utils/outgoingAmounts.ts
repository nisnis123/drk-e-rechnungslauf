// Integer arithmetic mirrors the server's half-up line rounding. Only a draft
// estimate; the independently validated server document remains authoritative.
function scaled(value: string | undefined, places: number): bigint {
  const text = (value || '0').trim().replace(',', '.');
  if (!new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`).test(text)) throw Error('decimal');
  const [whole, fraction = ''] = text.split('.');
  return BigInt(whole!) * 10n ** BigInt(places) + BigInt(fraction.padEnd(places, '0'));
}
/** Calculate a unit price from the gross bank charge using the editor's tax rate. */
export function returnFeeNet(gross: string, rate: string): string {
  const divisor = 10000n + scaled(rate, 2);
  const net = (scaled(gross, 2) * 10000n + divisor / 2n) / divisor;
  return `${net / 100n}.${String(net % 100n).padStart(2, '0')}`;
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

export function discountPaymentTerms(rate: number, days: number): string {
  if (!(rate > 0 && rate <= 100) || !Number.isInteger(days) || days < 1 || days > 365) return '';
  const period = days === 1 ? '1 Tag' : `${days} Tagen`;
  return `Bei Zahlung innerhalb von ${period} nach Rechnungsdatum können Sie ${String(rate).replace('.', ',')} % Skonto abziehen.`;
}

/** Round the deduction to cents first, just as the payment matching code does. */
export function discountTransfer(gross: bigint, rate: string, prepaid: string, rounding: string, currency: string): string {
  const basisPoints = scaled(rate, 2);
  const adjustment = rounding.startsWith('-') ? -scaled(rounding.slice(1), 2) : scaled(rounding, 2);
  const payable = gross - scaled(prepaid, 2) + adjustment;
  if (payable <= 0n || adjustment < -99n || adjustment > 99n || basisPoints <= 0n || basisPoints > 10000n || !/^[A-Z]{3}$/.test(currency)) return '';
  const transfer = payable - (payable * basisPoints + 5000n) / 10000n;
  const amount = `${(transfer / 100n).toLocaleString('de-DE')},${String(transfer % 100n).padStart(2, '0')}`;
  return `Mit Skonto überweisen Sie ${amount} ${currency === 'EUR' ? '€' : currency}.`;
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
