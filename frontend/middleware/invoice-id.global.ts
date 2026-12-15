import { legacyInvoiceId } from '~/utils/invoiceIds';

const invoicePages = new Set([
  'rechnungsdetails', 'rechnungsausgangeinzelansicht', 'rechnungseingangeinzelansicht',
  'neuerechnung', 'eingangerfassen', 'rechnungseingangeditieren',
]);

export default defineNuxtRouteMiddleware(async (to) => {
  const match = /^\/rechnungen\/([^/]+)\/?$/i.exec(to.path);
  const page = match?.[1]?.toLowerCase();
  if (!page) return;
  const isCancellation = page === 'stornos';
  if (!isCancellation && !invoicePages.has(page)) return;

  const parameter = isCancellation ? 'case' : 'id';
  const uuid = await legacyInvoiceId(isCancellation ? 'cancellation' : 'invoice', to.query[parameter]);
  if (uuid) return navigateTo({ path: to.path, query: { ...to.query, [parameter]: uuid }, hash: to.hash }, { replace: true });
});
