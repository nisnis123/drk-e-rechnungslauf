import { proxyRequest } from 'h3';

export default defineEventHandler((event) => {
  const config = useRuntimeConfig(event);
  const incoming = getRequestURL(event);
  const target = new URL(config.apiInternalUrl);
  target.pathname = incoming.pathname;
  target.search = incoming.search;
  const allowed = new Set(['drk_session', 'drk_login', '__Host-drk_session', '__Host-drk_login']);
  const cookie = (getHeader(event, 'cookie') || '').split(';')
    .map(value => value.trim()).filter(value => allowed.has(value.split('=')[0] || '')).join('; ');
  // OCR plus optional local inference can take up to four minutes after
  // upload. Keep the proxy deadline above the bounded worker deadlines.
  const documentRoute = /^\/api\/v1\/(?:ocr|incoming-e-invoices|outgoing-e-invoices)(?:\/|$)/.test(incoming.pathname);
  return proxyRequest(event, target.href, {
    headers: { cookie }, streamRequest: true,
    fetchOptions: { signal: AbortSignal.timeout(documentRoute ? 330_000 : 180_000), redirect: 'manual' },
  });
});
