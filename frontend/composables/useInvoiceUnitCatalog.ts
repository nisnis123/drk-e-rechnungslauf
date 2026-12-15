import type { InvoiceUnitEntry } from '~/utils/invoiceUnits';

export function useInvoiceUnitCatalog() {
  const api = useApi();
  const { data: units, status, execute } = useAsyncData(
    'invoice-unit-catalog',
    () => api.get<InvoiceUnitEntry[]>('/api/v1/outgoing/units'),
    { server: false, immediate: false, deep: false },
  );
  const load = () => {
    if (!units.value) void execute({ dedupe: 'defer' });
  };
  return { units, status, load };
}
