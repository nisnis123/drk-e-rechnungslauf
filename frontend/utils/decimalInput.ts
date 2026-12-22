/** Plain decimals only. Resolve any thousands separators before calling this. */
export function decimalText(value: string | number): string {
  const text = String(value);
  const match = /^(-?\d+)[.,](\d+)$/.exec(text);
  if (!match) return text;
  const digits = match[2]!;
  let end = digits.length;
  while (end && digits[end - 1] === '0') end--;
  const fraction = digits.slice(0, end);
  return fraction ? match[1] + '.' + fraction : match[1]!;
}

/** Compare source values without losing precision or changing identifiers. */
export function comparableDecimal(value: string | number): string {
  const text = decimalText(String(value).trim());
  if (!/^-?\d+(?:\.\d+)?$/.test(text)) return text;
  const normalized = text.replace(/^(-?)0+(?=\d)/, '$1');
  return normalized === '-0' ? '0' : normalized;
}

/** Convert to fixed point without rounding away significant digits. */
export function scaledDecimal(value: string | number, places: number, signed = false): bigint {
  const text = decimalText(String(value).trim());
  const negative = signed && text.startsWith('-');
  const digits = negative ? text.slice(1) : text;
  const [whole, fraction = ''] = digits.split('.');
  if (!/^\d+(?:\.\d+)?$/.test(digits) || fraction.length > places) throw Error('Ungültige Dezimalzahl.');
  const units = BigInt(whole! + fraction.padEnd(places, '0'));
  return negative ? -units : units;
}

/** The API limits money to twelve integer digits, so cents fit in a safe integer. */
export function moneyCents(value: string, signed = false): number {
  const text = decimalText(value);
  if (!/^-?\d{1,12}(?:\.\d{1,2})?$/.test(text) || (!signed && text.startsWith('-'))) return NaN;
  return Number(scaledDecimal(text, 2, signed));
}
