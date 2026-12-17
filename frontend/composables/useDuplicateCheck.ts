import { $fetch as checkDuplicates } from 'ofetch';
import { duplicateBlocked, type DuplicateDecision, type DuplicateHit, type DuplicateReport } from '~/utils/invoiceDuplicates';

export function useDuplicateCheck(input: () => Record<string, unknown> | null) {
  const report = ref<DuplicateReport | null>(null);
  const documents = ref<DuplicateHit[]>([]);
  const decision = ref<DuplicateDecision | null>(null);
  const pending = ref(false);
  const failed = ref(false);
  const sessionExpired = ref(false);
  const revision = ref(0);
  const blocked = computed(() => pending.value || failed.value || duplicateBlocked(report.value, decision.value));
  function refresh() { revision.value++; }
  // Serialize only matching fields. A note or budget edit cannot discard a review.
  watch([() => JSON.stringify(input()), revision], ([body], _, cleanup) => {
    decision.value = null;
    report.value = null;
    documents.value = [];
    failed.value = false;
    sessionExpired.value = false;
    pending.value = body !== 'null';
    if (!pending.value) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        // A live field check must not open the global loading overlay while typing.
        const result = await checkDuplicates<{ report: DuplicateReport | null; documents: DuplicateHit[] }>(
          '/api/v1/incoming-e-invoices/duplicate-check',
          { method: 'POST', body: JSON.parse(body), signal: controller.signal, retry: 0, timeout: 15000 });
        if (controller.signal.aborted) return;
        report.value = result.report;
        documents.value = result.documents;
      } catch (error) {
        if (!controller.signal.aborted) {
          failed.value = true;
          sessionExpired.value = (error as { status?: number }).status === 401;
        }
      } finally {
        if (!controller.signal.aborted) pending.value = false;
      }
    }, 250);
    cleanup(() => { clearTimeout(timer); controller.abort(); });
  }, { immediate: true, flush: 'sync' });
  return reactive({ report, documents, decision, pending, failed, sessionExpired, blocked, refresh });
}
