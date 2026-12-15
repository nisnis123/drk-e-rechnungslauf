const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function uuidFromQuery(value: unknown): string | null {
  return typeof value === 'string' && uuidPattern.test(value) ? value.toLowerCase() : null;
}

/** Matches the UUIDv8 conversion in PostgreSQL migration 0036. */
export async function legacyInvoiceId(scope: 'invoice' | 'cancellation', value: unknown): Promise<string | null> {
  if (typeof value !== 'string' || !/^[1-9][0-9]{0,9}$/.test(value) || !globalThis.crypto?.subtle) return null;
  const data = new TextEncoder().encode(`drk-invoice-uuid/v1/${scope}/${value}`);
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', data), 0, 16);
  bytes[6] = (bytes[6]! & 0x0f) | 0x80;
  bytes[8] = (bytes[8]! & 0x0f) | 0x80;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
