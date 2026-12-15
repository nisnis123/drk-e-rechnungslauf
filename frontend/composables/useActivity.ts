export type ActivityKind = 'read' | 'write' | 'navigation' | 'operation';
export interface Activity { id: number; label: string; kind: ActivityKind; startedAt: number }

/** Per-app display state only: no response data, tokens or permission caching. */
export function useActivity() {
  const active = useState<Activity[]>('request-activity', () => []);
  const sequence = useState('request-activity-sequence', () => 0);
  function begin(label: string, kind: ActivityKind = 'operation') {
    const id = ++sequence.value;
    active.value.push({ id, label, kind, startedAt: Date.now() });
    return {
      update(label: string) { const item = active.value.find(item => item.id === id); if (item) item.label = label; },
      finish() { active.value = active.value.filter(item => item.id !== id); },
    };
  }
  const current = computed(() => {
    const priority = { read: 0, navigation: 1, write: 2, operation: 3 };
    return active.value.reduce<Activity | null>((best, item) =>
      !best || priority[item.kind] > priority[best.kind] ? item : best, null);
  });
  return { begin, current };
}
