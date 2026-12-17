import { $fetch as fetchCounts } from 'ofetch';
import type { InjectionKey, Ref } from 'vue';

export interface NavigationCounts { tasks: number; inbox: number }
type TaskPoll = { kind: 'resume' } | { kind: 'counts'; tasks: number } | { kind: 'denied'; status: 401 | 403 };
interface NavigationUpdates {
  taskPoll: Readonly<Ref<TaskPoll | undefined>>;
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
  // Only server checks trigger dashboard refreshes, never the dashboard's own update().
  const taskPoll = ref<TaskPoll>();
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
    taskPoll.value = undefined;
  }

  async function refresh(resumed = false) {
    stop();
    if (!scope.value || document.hidden) return;
    const current = new AbortController();
    request = current;
    newerTotals = {};
    // Load the open dashboard in parallel, even if the count request is slow.
    if (resumed) taskPoll.value = { kind: 'resume' };
    try {
      // Background requests must not trigger the application's loading overlay.
      const result = await fetchCounts<NavigationCounts>('/api/v1/workspace/counts', {
        signal: AbortSignal.any([current.signal, AbortSignal.timeout(15_000)]), retry: 0, cache: 'no-store',
      });
      if (request === current) {
        counts.value = { ...result, ...newerTotals };
        if (!resumed) taskPoll.value = { kind: 'counts', tasks: counts.value.tasks };
      }
    } catch (error) {
      if (request === current) {
        const status = (error as { status?: number }).status;
        if (status === 401 || status === 403) {
          counts.value = undefined;
          taskPoll.value = { kind: 'denied', status };
        }
      }
    } finally {
      if (request === current) {
        request = undefined;
        timer = setTimeout(refresh, 60_000);
      }
    }
  }

  function visibilityChanged() {
    void refresh(true);
  }
  function focused() {
    // Switching tabs can fire both visibilitychange and focus in quick succession.
    if (!document.hidden && !(request && taskPoll.value?.kind === 'resume')) void refresh(true);
  }

  provide(navigationUpdates, { refresh, update, taskPoll });
  onMounted(() => {
    watch(scope, () => {
      counts.value = undefined;
      void refresh();
    }, { immediate: true });
    document.addEventListener('visibilitychange', visibilityChanged);
    window.addEventListener('focus', focused);
  });
  onBeforeUnmount(() => {
    stop();
    document.removeEventListener('visibilitychange', visibilityChanged);
    window.removeEventListener('focus', focused);
  });
  return counts;
}
