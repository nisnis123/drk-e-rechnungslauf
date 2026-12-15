<template>
  <details ref="panel" @toggle="onToggle">
    <summary>Versanddiagnose <span v-if="until">· aktiv bis {{ localTime(until) }}</span></summary>
    <p>Die Diagnose erfasst nur neue Schritte für diese Versand-ID. Sie löst keinen Versand aus.
      Aktivierung und jede Einsicht werden mit Konto, Zeitpunkt und Begründung protokolliert.</p>
    <form @submit.prevent="submit">
      <label class="form-field">Begründung für {{ until ? 'die Einsicht' : 'die Aktivierung' }}
        <input
          v-model="reason" required minlength="10" maxlength="300" :disabled="busy"
          autocomplete="off" placeholder="Z. B. Ticketnummer und Prüfanlass">
      </label>
      <small>Mindestens 10 Zeichen. Bitte keine Namen, Adressen oder Nachrichteninhalte eingeben.</small>
      <button class="secondary-button" :disabled="busy || reason.trim().length < 10">
        {{ until ? 'Diagnose einsehen' : 'Für 15 Minuten aktivieren' }}
      </button>
    </form>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <ol v-if="entries.length">
      <li v-for="(entry, index) in entries" :key="index">
        <time :datetime="entry.time">{{ localTime(entry.time) }}</time> ·
        {{ phases[entry.phase] || entry.phase }} · {{ entry.state }}
        <span v-if="entry.duration_ms != null"> · {{ entry.duration_ms }} ms</span>
        <div v-if="entry.attempt_id">Versuch {{ entry.attempt_count }} · <code>{{ entry.attempt_id }}</code></div>
        <div v-if="entry.error_code">{{ entry.error_code }} {{ entry.exception }}</div>
        <code v-for="(frame, i) in entry.frames" :key="i" class="frame">{{ frame }}</code>
      </li>
    </ol>
  </details>
</template>

<script setup lang="ts">
import { supportReference } from '~/utils/supportReference';

interface Entry {
  time: string;
  phase: string;
  state: string;
  duration_ms?: number;
  attempt_count: number;
  attempt_id: string | null;
  error_code: string | null;
  exception?: string;
  frames?: string[];
}
const props = defineProps<{ mailId: string; until: string | null }>();
const emit = defineEmits<{ change: [until: string | null] }>();
const phases: Record<string, string> = {
  preparation: 'Vorbereitung', transport: 'Übermittlung', configuration: 'Versandweg',
  schedule: 'Zeitplanung', snapshot: 'Aktualitätsprüfung',
  retry: 'Wiederholung freigegeben', confirm_sent: 'Versand manuell bestätigt',
};
const panel = ref<HTMLDetailsElement>();
const entries = ref<Entry[]>([]);
const busy = ref(false);
const reason = ref('');
const error = ref('');
const notice = ref('');
const localTime = (time: string) => new Date(time).toLocaleString('de-DE');
let timer: ReturnType<typeof setTimeout> | undefined;
let generation = 0;

function clear() {
  generation++;
  entries.value = [];
  reason.value = error.value = notice.value = '';
}
function onToggle() {
  if (!panel.value?.open) clear();
}
function expire() {
  clear();
  emit('change', null);
  notice.value = 'Die Diagnose ist abgelaufen.';
}
watch(() => props.until, until => {
  clearTimeout(timer);
  if (until) timer = setTimeout(expire, Math.max(0, Date.parse(until) - Date.now()));
  else entries.value = [];
}, { immediate: true });
onBeforeUnmount(() => {
  clearTimeout(timer);
  clear();
});

async function submit() {
  if (busy.value || reason.value.trim().length < 10) return;
  const action = props.until ? 'view' : 'enable';
  const current = generation;
  busy.value = true;
  error.value = notice.value = '';
  entries.value = [];
  try {
    const result = await $fetch<{ expires_at: string; entries: Entry[] }>(
      '/api/v1/mail-outbox/' + props.mailId + '/diagnostics/' + action,
      { method: 'POST', retry: 0, body: { reason: reason.value.trim() } },
    );
    if (Date.parse(result.expires_at) <= Date.now()) return expire();
    emit('change', result.expires_at);
    if (current !== generation || !panel.value?.open) return;
    reason.value = '';
    entries.value = result.entries;
    if (action === 'enable') notice.value = 'Diagnose aktiviert. Für die Einsicht ist eine eigene Begründung erforderlich.';
    else if (!entries.value.length) notice.value = 'Seit der Aktivierung wurden noch keine Schritte erfasst.';
  } catch (e) {
    if (current !== generation) return;
    const failure = e as { status?: number; data?: { detail?: unknown } };
    if (failure.status === 410) return expire();
    const detail = failure.data?.detail;
    error.value = (typeof detail === 'string' ? detail : 'Die Diagnose konnte nicht geladen werden.')
      + ' Bitte die Versandkontrolle neu laden.' + supportReference(e);
  } finally {
    busy.value = false;
  }
}
</script>

<style scoped>
details { margin: 16px 0; padding: 14px; background: var(--surface-subtle); border-radius: 10px; overflow-wrap: anywhere; }
summary { cursor: pointer; font-weight: 600; }
form { display: grid; gap: 10px; }
button { justify-self: start; }
li { margin-top: 12px; line-height: 1.6; }
.frame { display: block; font-size: .85rem; }
</style>
