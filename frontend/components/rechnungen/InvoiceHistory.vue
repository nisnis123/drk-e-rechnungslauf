<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import type { HistoryEntry } from '~/utils/invoiceHistory';
import InvoiceHistoryEntries from './InvoiceHistoryEntries.vue';

const props = defineProps<{ invoiceId: string }>();
const events = ref<HistoryEntry[]>([]), nextBefore = ref<number | null>(null);
const loaded = ref(false), busy = ref(false), error = ref('');
const olderOpen = ref(false), olderRequested = ref(false);
const recentEvents = computed(() => events.value.slice(0, 2));
const olderEvents = computed(() => events.value.slice(2));
const hasOlder = computed(() => olderEvents.value.length > 0);
let generation = 0;

async function load(older = false) {
  if (busy.value || (older && !nextBefore.value)) return;
  const current = generation, invoiceId = props.invoiceId;
  busy.value = true; error.value = '';
  try {
    // Fetch one extra event to decide whether older history can be expanded.
    const response = await $fetch<{ items: HistoryEntry[]; next_before: number | null }>('/api/v1/invoices/' + invoiceId + '/history',
      { query: { limit: older ? 20 : 3, ...(older && nextBefore.value ? { before: nextBefore.value } : {}) } });
    if (current !== generation) return;
    const known = new Set(older ? events.value.map(event => event.id) : []);
    events.value = [...(older ? events.value : []), ...response.items.filter(event => !known.has(event.id))];
    nextBefore.value = response.next_before; loaded.value = true;
  } catch {
    if (current === generation) error.value = older ? 'Ältere Einträge konnten nicht geladen werden.' : 'Der Verlauf konnte nicht geladen werden.';
  } finally {
    if (current === generation) busy.value = false;
  }
}
function reset() {
  generation++; events.value = []; nextBefore.value = null; loaded.value = false;
  busy.value = false; error.value = ''; olderOpen.value = false; olderRequested.value = false;
  void load();
}
function toggleOlder(event: Event) {
  olderOpen.value = (event.target as HTMLDetailsElement).open;
  if (olderOpen.value && !olderRequested.value) {
    olderRequested.value = true;
    void load(true);
  }
}
watch(() => props.invoiceId, reset);
onMounted(reset);
onBeforeUnmount(() => generation++);
</script>
<template>
  <section id="invoice-history" class="history" :aria-busy="busy">
    <header class="history-header"><div><h2 class="section-title">Änderungsverlauf</h2><p>Bearbeitungen, Entscheidungen und Kommentare.</p></div><span class="history-order"><AppIcon name="history" />Neueste zuerst</span></header>
    <div class="history-content">
      <p v-if="!loaded && busy" class="history-empty" role="status">Verlauf wird geladen …</p>
      <div v-else-if="!loaded && error" class="error-box" role="alert">{{ error }} <button type="button" class="secondary-button" @click="load()">Erneut laden</button></div>
      <p v-else-if="loaded && !events.length" class="history-empty">Noch keine Einträge im Änderungsverlauf.</p>
      <InvoiceHistoryEntries v-if="recentEvents.length" :events="recentEvents" />
      <details v-if="hasOlder" class="history-older" @toggle="toggleOlder">
        <summary><AppIcon name="chevron" /><span>{{ olderOpen ? 'Ältere Änderungen ausblenden' : 'Ältere Änderungen anzeigen' }}</span></summary>
        <div v-if="olderOpen" class="history-older-content">
          <InvoiceHistoryEntries :events="olderEvents" />
          <p v-if="error" class="error-box" role="alert">{{ error }}</p>
          <button v-if="nextBefore" type="button" class="secondary-button history-load-more" :disabled="busy" @click="load(true)">{{ busy ? 'Einträge werden geladen …' : error ? 'Erneut laden' : 'Weitere ältere Einträge laden' }}</button>
        </div>
      </details>
    </div>
  </section>
</template>
<style scoped>
.history{scroll-margin-top:90px;container:invoice-history/inline-size;margin-top:24px;min-width:0;background:var(--surface);border:1px solid var(--line);border-radius:14px;overflow-wrap:anywhere}.history-header{display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:14px 20px;padding:22px 24px 20px;border-bottom:1px solid var(--line)}.history-header h2{font-size:22px;font-weight:600;line-height:1.35;letter-spacing:-.35px}.history-header p{margin:7px 0 0;font-size:12px;line-height:1.6;color:var(--muted)}.history-order{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--muted);margin-top:6px;white-space:nowrap}.history-order svg{width:14px;height:14px;flex-shrink:0}.history-content{padding:22px 24px 0;min-width:0}.history-empty{font-size:13px;line-height:1.7;color:var(--muted);padding-bottom:22px;margin:0}.history-older{border-top:1px solid var(--line);margin:0 -24px}.history-older>summary{display:flex;align-items:center;gap:8px;cursor:pointer;list-style:none;min-height:48px;padding:14px 24px;color:var(--muted);font-size:12px;line-height:1.6}.history-older>summary::-webkit-details-marker{display:none}.history-older>summary svg{width:14px;height:14px;flex-shrink:0;transform:rotate(-90deg)}.history-older[open]>summary svg{transform:rotate(0)}.history-older>summary:hover{color:var(--text)}.history-older>summary:focus-visible{outline:2px solid var(--accent-text);outline-offset:-4px;border-radius:8px}.history-older-content{padding:8px 24px 20px}.history-load-more{font-size:12px;min-height:40px}.history-content>.error-box{margin-bottom:22px}.history-older-content>.error-box{margin-bottom:12px}
@container invoice-history (max-width:420px){.history-header{padding:19px 17px 17px}.history-header h2{font-size:21px}.history-order{margin-top:0}.history-content{padding:18px 17px 0}.history-older{margin:0 -17px}.history-older>summary{padding:14px 17px}.history-older-content{padding:8px 17px 18px}}
@media(pointer:coarse){.history-load-more{min-height:44px}}
</style>
