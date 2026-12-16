import { $fetch as fetchCounts } from 'ofetch';
import type { InjectionKey } from 'vue';

export interface NavigationCounts { tasks: number; inbox: number }
interface NavigationUpdates {
  refresh: () => void;
  update: (totals: Partial<NavigationCounts>) => void;
}
const navigationUpdates: InjectionKey<NavigationUpdates> = Symbol('navigation-updates');

export function useNavigationUpdates() {
  return inject(navigationUpdates)!;
}

// The layout owns one refresh cycle for both the sidebar and the mobile menu.
export function useNavigationCounts() {
  const { user } = useAuth();
  const { access, can } = useAccess();
  const counts = ref<NavigationCounts>();
  const scope = computed(() => user.value && can('invoice.read') ? JSON.stringify([user.value.id, access.value]) : null);
  let request: AbortController | undefined;
  let timer: ReturnType<typeof setTimeout>;
  let newerTotals: Partial<NavigationCounts> = {};

  function update(totals: Partial<NavigationCounts>) {
    if (!scope.value) return;
    counts.value = { tasks: 0, inbox: 0, ...counts.value, ...totals };
    // A slower background response must not restore a just-completed case.
    if (request) Object.assign(newerTotals, totals);
  }

  function stop() {
    clearTimeout(timer);
    request?.abort();
    request = undefined;
  }

  async function refresh() {
    stop();
    if (!scope.value || document.hidden) return;
    const current = new AbortController();
    request = current;
    newerTotals = {};
    try {
      // Background requests must not trigger the application's loading overlay.
      const result = await fetchCounts<NavigationCounts>('/api/v1/workspace/counts', {
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(15_000)]), retry: 0, cache: 'no-store',
      });
      if (request === current) counts.value = { ...result, ...newerTotals };
    } catch (error) {
      if (request === current) {
        const status = (error as { status?: number }).status;
        if (status === 401 || status === 403) counts.value = undefined;
      }
    } finally {
      if (request === current) {
        request = undefined;
        timer = setTimeout(refresh, 60_000);
      }
    }
  }

  provide(navigationUpdates, { refresh, update });
  onMounted(() => {
    watch(scope, () => {
      counts.value = undefined;
      void refresh();
    }, { immediate: true });
    document.addEventListener('visibilitychange', refresh);
  });
  onBeforeUnmount(() => {
    stop();
    document.removeEventListener('visibilitychange', refresh);
  });
  return counts;
}
