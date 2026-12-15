<template>
  <div class="workspace-page audit-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Nachvollziehbarkeit</p><h1 class="page-title">Auditprotokoll</h1></div>
      <template #description><p class="page-description">Wer hat wann was geändert? Rechnungen, Buchungen und Systemereignisse in einem gemeinsamen Verlauf.</p></template>
      <template #actions><div class="export-actions"><button class="secondary-button" :disabled="busy || exporting" @click="download('csv')">CSV exportieren</button><button class="secondary-button" :disabled="busy || exporting" @click="download('json')">JSON exportieren</button></div></template>
    </WorkspacePageHeader>
    <form class="surface-card filters" @submit.prevent="skip = 0; load()">
      <label class="form-field search">Suche<input v-model="filters.q" maxlength="100" placeholder="Rechnungsnummer, Vorgang oder Person"></label>
      <label class="form-field">Bereich<select v-model="filters.category"><option value="all">Alle Ereignisse</option><option value="invoice">Rechnungen</option><option value="budget_booking">Budgetbuchungen</option><option value="budget">Budgets und Ampelstatus</option><option value="budget_policy">Budgetregeln</option><option value="security">System &amp; Sicherheit</option></select></label>
      <label class="form-field">Person<input v-model="filters.actor" maxlength="100" placeholder="Name oder Benutzer-ID"></label>
      <label class="form-field">Aktion<input v-model="filters.action" maxlength="100" placeholder="z. B. workflow oder export"></label>
      <label class="form-field">Von<input v-model="filters.from" type="date"></label>
      <label class="form-field">Bis einschließlich<input v-model="filters.to" type="date"></label>
      <div class="filter-actions"><button class="primary-button" :disabled="busy">Filter anwenden</button><button type="button" class="secondary-button" :disabled="busy" @click="reset">Zurücksetzen</button></div>
    </form>
    <div class="result-heading"><p><strong>{{ total }}</strong> Ereignisse <span class="subtle">· neueste zuerst</span></p><p class="subtle">Unveränderliche Einträge · Export verwendet die angewendeten Filter</p></div>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <LoadingState v-if="busy" label="Auditprotokoll wird geladen …" />
    <p v-else-if="!items.length && !error" class="surface-card empty-state">Keine Ereignisse für diese Filter gefunden.</p>
    <ol v-else class="timeline">
      <li v-for="item in items" :key="item.id" class="surface-card event" :class="{ financial: item.entity_type !== 'security' }">
        <header><div><span class="category">{{ categoryLabel(item.entity_type) }}</span><h2>{{ auditLabel(item.action) }}</h2></div><time :datetime="item.occurred_at">{{ invoiceTimestamp(item.occurred_at) }}</time></header>
        <div class="event-context"><span class="actor"><AppIcon name="user" /><strong>{{ item.actor_name }}</strong><small v-if="item.actor_id">#{{ item.actor_id }}</small></span><span v-if="item.invoice_number" class="reference">Rechnung {{ item.invoice_number }}</span><span v-else-if="item.entity_id" class="reference">Vorgang {{ item.entity_id }}</span><span v-if="item.version" class="subtle">Belegversion {{ item.version }}</span></div>
        <p v-if="item.actor_name_source === 'current_profile'" class="historical-note">Älterer Eintrag: Der Name wird aus dem heutigen Benutzerprofil ergänzt.</p>
        <div v-if="item.changes.length" class="change-table" role="table" aria-label="Geänderte Angaben">
          <div class="change-head" role="row"><span role="columnheader">Angabe</span><span role="columnheader">Vorher</span><span role="columnheader">Nachher</span></div>
          <div v-for="change in item.changes" :key="change.field" class="change-row" role="row"><strong role="cell">{{ change.label }}</strong><span role="cell" class="before"><small>Vorher</small>{{ value(change.field, change.before) }}</span><span role="cell"><small>Nachher</small>{{ value(change.field, change.after) }}</span></div>
        </div>
        <p v-if="item.action === 'process.reauthentication_failed'" class="historical-note">{{ reauthenticationHint(item.details) }}</p>
        <details v-if="Object.keys(item.details).length"><summary>{{ item.changes.length ? 'Gespeicherte Angaben' : 'Ereignisdetails' }}</summary><dl><template v-for="(detail, key) in item.details" :key="key"><dt>{{ fieldLabels[key] || key }}</dt><dd>{{ value(key, detail) }}</dd></template></dl></details>
        <footer><code>{{ item.action }} · {{ item.id }}</code><NuxtLink v-if="item.entity_type === 'invoice' && can('invoice.read')" :to="(item.is_outgoing ? '/rechnungen/RechnungsDetails?id=' : '/rechnungen/RechnungseingangEinzelansicht?id=') + item.entity_id">Rechnung ansehen ↗</NuxtLink></footer>
      </li>
    </ol>
    <nav v-if="total > 25" class="pagination" aria-label="Auditseiten"><button class="secondary-button" :disabled="busy || skip === 0" @click="skip -= 25; load(false)">Zurück</button><span>{{ skip + 1 }}–{{ Math.min(skip + 25, total) }} von {{ total }}</span><button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; load(false)">Weiter</button></nav>
  </div>
</template>
<script setup lang="ts">
import { auditLabel, auditValue, reauthenticationHint } from '~/utils/auditDisplay';
import { invoiceTimestamp } from '~/utils/invoiceDisplay';
import { statusDisplayMap } from '~/components/rechnungen/types';
definePageMeta({ middleware: ['auth'] });
interface Event { id: string; occurred_at: string; actor_id: string | null; actor_name: string; actor_name_source: string; entity_type: string; entity_id: string; invoice_number?: string; is_outgoing?: boolean; version?: number; action: string; changes: { field: string; label: string; before: unknown; after: unknown }[]; details: Record<string, unknown> }
const { can } = useAccess();
const blank = () => ({ q: '', category: 'all', actor: '', action: '', from: '', to: '' });
const filters = reactive(blank());
const applied = ref<Record<string, string>>({});
const items = ref<Event[]>([]); const skip = ref(0); const total = ref(0); const busy = ref(false); const exporting = ref(false); const error = ref(''); const notice = ref('');
const categoryLabel = (key: string) => ({ invoice: 'Rechnung', budget_booking: 'Budgetbuchung', budget: 'Budget', budget_policy: 'Budgetregeln', security: 'System & Sicherheit' }[key] || key);
const fieldLabels: Record<string, string> = { invoice_number: 'Rechnungsnummer', amount: 'Bruttobetrag', currency: 'Währung', status: 'Status', reason: 'Begründung', budget_id: 'Budget', invoice_id: 'Rechnung', count: 'Anzahl', before: 'Vorher', after: 'Nachher', description: 'Beschreibung', supplier_name: 'Lieferant', customer_name: 'Empfänger', due_date: 'Zahlungsfrist', items: 'Positionen', treasury_review_required: 'Zusätzliche Leitungsfreigabe' };
Object.assign(fieldLabels, { attempt_id: 'Versuchs-ID', attempt_count: 'Versuchsnummer', resolution: 'Entscheidung' });
function value(field: string, val: unknown) {
  if (field === 'status') return statusDisplayMap[String(val)] || auditValue(val);
  if (field === 'resolution' && val === 'retry') return 'Erneuter Versand freigegeben';
  if (field === 'resolution' && val === 'confirm_sent') return 'Versand manuell bestätigt';
  return auditValue(val);
}
function query() {
  const result: Record<string, string> = { q: filters.q, category: filters.category, actor: filters.actor, action: filters.action };
  if (filters.from) result.since = new Date(filters.from + 'T00:00:00').toISOString();
  if (filters.to) { const day = new Date(filters.to + 'T00:00:00'); day.setDate(day.getDate() + 1); result.until = day.toISOString(); }
  return result;
}
function failure(caught: unknown) { const detail = (caught as { data?: { detail?: unknown } }).data?.detail; return typeof detail === 'string' ? detail : 'Das Auditprotokoll konnte nicht abgerufen werden.'; }
async function load(apply = true) {
  if (busy.value) return;
  busy.value = true; error.value = ''; notice.value = '';
  try { if (apply) applied.value = query(); const result = await $fetch<{ items: Event[]; total: number }>('/api/v1/audit', { query: { ...applied.value, skip: skip.value } }); items.value = result.items; total.value = result.total; }
  catch (caught) { error.value = failure(caught); items.value = []; }
  finally { busy.value = false; }
}
function reset() { Object.assign(filters, blank()); skip.value = 0; void load(); }
async function download(format: 'csv' | 'json') {
  if (exporting.value) return;
  exporting.value = true; error.value = '';
  try { const blob = await $fetch<Blob>('/api/v1/audit', { query: { ...applied.value, export: format }, responseType: 'blob', retry: 0 }); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'Auditprotokoll.' + format; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); notice.value = 'Export erstellt. Der Export ist selbst im Auditprotokoll dokumentiert.'; }
  catch (caught) {
    const response = (caught as { data?: unknown }).data;
    if (response instanceof Blob) { try { error.value = failure({ data: JSON.parse(await response.text()) }); } catch { error.value = failure(caught); } }
    else error.value = failure(caught);
  }
  finally { exporting.value = false; }
}
onMounted(load);
</script>
<style scoped>
.audit-page{display:grid;gap:24px}.export-actions,.filter-actions,.pagination{display:flex;flex-wrap:wrap;gap:12px;align-items:center}.filters{padding:24px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:18px}.search{grid-column:span 2}.filter-actions{grid-column:span 2;align-self:end}.result-heading{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}.timeline{list-style:none;padding:0;margin:0;display:grid;gap:18px}.event{padding:24px;min-width:0;border-left:4px solid var(--line);container-type:inline-size}.event.financial{border-left-color:var(--accent-line)}header{display:flex;justify-content:space-between;align-items:start;gap:20px}header>div{min-width:0}h2{font-size:1.12rem;font-weight:700;margin:7px 0 16px;overflow-wrap:anywhere}.category{text-transform:uppercase;letter-spacing:.08em;font-size:.7rem;color:var(--muted);font-weight:700}time{font-size:.8rem;color:var(--muted);white-space:nowrap}.event-context{display:flex;gap:12px 20px;align-items:center;flex-wrap:wrap;font-size:.85rem}.actor{display:flex;align-items:center;gap:8px}.actor svg{width:17px;height:17px}.actor small{color:var(--muted)}.reference{padding:6px 10px;border-radius:7px;background:var(--surface-subtle)}.historical-note{font-size:.75rem;color:var(--muted);margin:10px 0}.change-table{margin-top:20px;font-size:.85rem}.change-row,.change-head{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.5fr) minmax(0,1.5fr);gap:20px;padding:12px;border-bottom:1px solid var(--line)}.change-head{background:var(--surface-subtle);color:var(--muted);border-radius:8px;font-size:.75rem}.change-row>span{white-space:pre-wrap;overflow-wrap:anywhere;min-width:0}.change-row small{display:none}.before{color:var(--muted)}summary{cursor:pointer;min-height:44px;padding:14px 0;font-size:.85rem;font-weight:650}dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:10px;padding:16px;background:var(--surface-subtle);border-radius:8px;font-size:.85rem}dt{color:var(--muted)}dd{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}footer{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px;margin-top:20px;font-size:.75rem}code{color:var(--muted);overflow-wrap:anywhere}.pagination{justify-content:center}.notice{padding:16px;border-radius:10px;background:var(--surface-subtle)}
@container(max-width:620px){header{flex-direction:column;gap:0}.change-head{display:none}.change-row{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px 16px;padding:14px 0}.change-row>strong{grid-column:1/-1}.change-row small{display:block;color:var(--muted);margin-bottom:4px}dl{grid-template-columns:minmax(0,1fr)}}
@media(max-width:800px){.filters{grid-template-columns:repeat(2,minmax(0,1fr))}.event{padding:18px}}@media(max-width:440px){.filters{grid-template-columns:minmax(0,1fr);padding:18px}.search,.filter-actions{grid-column:auto}.filter-actions>*{flex:1}}
</style>
