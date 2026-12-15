export const referencePattern = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;

export function supportReference(error: unknown): string {
  const err = error as { response?: Response; data?: { request_id?: unknown } };
  if (!err?.response || err.response.status < 500) return '';
  const id = err.response.headers.get('x-request-id') || err.data?.request_id;
  return typeof id === 'string' && referencePattern.test(id) ? ' Support-Referenz ' + id : '';
}
