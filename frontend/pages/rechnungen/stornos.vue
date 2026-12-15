<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Rechnungen</p><h1 class="page-title">Korrekturen und Rückzahlungen</h1></div>
      <template #actions><NuxtLink class="secondary-button" to="/rechnungen/Rechnungseingang">Zum Rechnungseingang</NuxtLink></template>
    </WorkspacePageHeader>
    <template v-if="selected">
      <NuxtLink class="secondary-button" to="/rechnungen/stornos">Zur Arbeitsliste</NuxtLink>
      <RechnungenIncomingCancellationCase :key="selected" :case-id="selected" />
    </template>
    <div v-else class="correction-workspace">
      <nav class="surface-card workspace-tabs" aria-label="Korrekturbereich">
        <NuxtLink to="/rechnungen/stornos" class="secondary-button" :class="{ active: view === 'incoming' }" :aria-current="view === 'incoming' ? 'page' : undefined">
          <AppIcon name="inbox" /><span><strong>Eingang</strong><small>Belege zuordnen</small></span>
        </NuxtLink>
        <NuxtLink to="/rechnungen/stornos?view=cash" class="secondary-button" :class="{ active: view === 'cash' }" :aria-current="view === 'cash' ? 'page' : undefined">
          <AppIcon name="check" /><span><strong>Kasse</strong><small>Ausgleiche erfassen</small></span>
        </NuxtLink>
      </nav>
      <section class="surface-card cases" :aria-busy="loading">
        <header class="heading">
          <h2>{{ view === 'cash' ? 'Offene Ausgleiche' : 'Eingehende Korrekturbelege' }}</h2>
          <label v-if="view === 'cash'" class="form-field">Richtung<select v-model="direction" @change="restart">
            <option value="all">Alle</option><option value="incoming">Vom Lieferanten</option><option value="outgoing">An den Kunden</option>
          </select></label>
          <label v-else class="form-field">Status<select v-model="state" @change="restart">
            <option value="review">Zuordnung offen</option><option value="refund_pending">Stornoausgleich offen</option><option value="all">Alle Korrekturbelege</option>
          </select></label>
        </header>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
        <p v-if="loading" role="status">Arbeitsliste wird geladen …</p>
        <template v-if="!loading && !error && view === 'incoming'">
          <p v-if="!items.length">Keine Belege in dieser Ansicht.</p>
          <article v-for="item in items" :key="item.id" class="case-row">
            <div>
              <h3>{{ item.state === 'review' ? 'Korrekturbeleg' : item.kind === 'partial' ? 'Teilgutschrift' : 'Storno' }} {{ item.invoice_number }}</h3>
              <p class="subtle">{{ invoiceTimestamp(item.created_at) }}</p>
              <p v-if="item.amount"><strong>{{ invoiceMoney(item.amount, item.currency || '') }}</strong></p>
              <p>{{ item.reason }}</p>
            </div>
            <NuxtLink class="secondary-button" :to="'/rechnungen/stornos?case=' + item.id">{{ item.state === 'review' ? 'Zuordnen' : 'Beleg ansehen' }}</NuxtLink>
          </article>
        </template>
        <template v-if="!loading && !error && view === 'cash'">
          <p v-if="!canSettle">Die Kasse bearbeitet offene Rückzahlungen und Verrechnungen.</p>
          <template v-else>
            <p class="subtle">Hier stehen Vorgänge mit einem offenen Guthaben zur Rückzahlung oder Verrechnung. Korrekturbelege finden Sie bei der jeweiligen Rechnung.</p>
            <p v-if="!cashItems.length">Keine offenen Ausgleiche in dieser Ansicht.</p>
          </template>
          <article v-for="item in cashItems" :key="item.id" class="cash-case">
            <div class="case-row">
              <div>
                <h3>{{ item.is_outgoing ? 'An Kunden auszahlen' : 'Vom Lieferanten zu erhalten' }}</h3>
                <p>{{ item.party }} <span class="subtle">· {{ item.number }}</span></p>
                <NuxtLink class="subtle" :to="'/rechnungen/' + (item.is_outgoing ? 'RechnungsDetails' : 'RechnungseingangEinzelansicht') + '?id=' + item.id">Originalrechnung ansehen</NuxtLink>
              </div>
              <div class="cash-amount">
                <strong>{{ invoiceMoney(item.balance.refundable, item.currency || '') }}</strong>
                <button class="secondary-button" :aria-expanded="expanded === item.id" @click="expanded = expanded === item.id ? '' : item.id">Ausgleich erfassen</button>
              </div>
            </div>
            <RechnungenInvoiceSettlementForm
              v-if="expanded === item.id" :invoice-id="item.id" :version="item.version"
              :maximum="item.balance.refundable" :currency="item.currency || 'EUR'" closable @saved="saved" @close="expanded = ''" />
          </article>
          <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        </template>
        <nav v-if="total > 25" class="actions" aria-label="Arbeitsliste seitenweise anzeigen">
          <button class="secondary-button" :disabled="page === 1 || loading" @click="page--; load()">Zurück</button>
          <span>Seite {{ page }}</span>
          <button class="secondary-button" :disabled="page * 25 >= total || loading" @click="page++; load()">Weiter</button>
        </nav>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { uuidFromQuery } from '~/utils/invoiceIds';
import { invoiceMoney, invoiceTimestamp } from '~/utils/invoiceDisplay';
import type { IncomingCancellationCase } from '~/types/incomingCancellation';
import type { SettlementItem } from '~/types/invoiceCorrection';

definePageMeta({ middleware: ['auth'] });
const route = useRoute();
const selected = computed(() => uuidFromQuery(route.query.case));
const view = computed(() => route.query.view === 'cash' ? 'cash' : 'incoming');
const state = ref('review'), direction = ref('all'), page = ref(1), total = ref(0);
const loading = ref(false), error = ref(''), notice = ref(''), expanded = ref(''), canSettle = ref(false);
const items = ref<IncomingCancellationCase[]>([]), cashItems = ref<SettlementItem[]>([]);
let request = 0;
async function load() {
  const sequence = ++request;
  if (selected.value) return;
  loading.value = true; error.value = '';
  try {
    if (view.value === 'cash') {
      const response = await $fetch<{ items: SettlementItem[]; total: number; can_settle: boolean }>('/api/v1/invoice-corrections/settlements',
        { query: { direction: direction.value, page: page.value } });
      if (sequence !== request) return;
      cashItems.value = response.items; total.value = response.total; canSettle.value = response.can_settle;
    } else {
      const response = await $fetch<{ items: IncomingCancellationCase[]; total: number }>('/api/v1/incoming-cancellations',
        { query: { state: state.value, page: page.value } });
      if (sequence !== request) return;
      items.value = response.items; total.value = response.total;
    }
  } catch { if (sequence === request) error.value = 'Die Arbeitsliste konnte nicht geladen werden.'; }
  finally { if (sequence === request) loading.value = false; }
}
function restart() { page.value = 1; total.value = 0; expanded.value = ''; notice.value = ''; void load(); }
function saved() { expanded.value = ''; notice.value = 'Ausgleich erfasst.'; void load(); }
watch([view, selected], restart, { immediate: true });
</script>

<style scoped>
.correction-workspace { display:grid; grid-template-columns:minmax(155px,220px) minmax(0,1fr); align-items:start; gap:16px; }
.workspace-tabs { padding:12px; display:grid; gap:8px; }
.workspace-tabs a { justify-content:flex-start; text-align:left; }
.workspace-tabs a.active { color:var(--accent-text); background:var(--accent-soft); border-color:var(--accent-line); }
.workspace-tabs small { display:block; font-size:.8rem; color:var(--muted); }
.cases { padding:20px; }
.heading,.case-row,.actions,.cash-amount { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; }
.heading { margin-bottom:16px; }
.heading h2 { font-size:1.15rem; }
.form-field { display:grid; gap:4px; }
.case-row,.cash-case { padding:14px 0; border-top:1px solid var(--line); }
.cash-case .case-row { padding:0; border:0; }
.case-row > div { min-width:0; overflow-wrap:anywhere; }
.case-row p { margin:5px 0; }
.subtle { color:var(--muted); font-size:.85rem; }
.cash-amount strong { font-variant-numeric:tabular-nums; }
.actions { margin-top:14px; justify-content:flex-start; }
@media(max-width:640px) { .correction-workspace { grid-template-columns:1fr; } .workspace-tabs { grid-template-columns:repeat(2,minmax(0,1fr)); } .cases { padding:15px; } }
</style>
