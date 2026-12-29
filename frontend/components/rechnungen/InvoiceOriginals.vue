<template>
  <section v-if="(result?.items.length || 0) > 1 || error" class="originals-card" aria-label="Originale dieses Vorgangs">
    <div class="originals-heading"><div><p class="eyebrow">Zusammengehörige Dateien</p><h2>Ein Vorgang. Alle Originale.</h2></div><span v-if="result" class="file-count">{{ result.items.length }}</span></div>
    <p class="intro">Die aktive Rechnungsquelle bestimmt Daten und Prüfbericht. Alternative Originale und Beilagen bleiben jederzeit verfügbar.</p>
    <p v-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="secondary-button" :disabled="busy" @click="emit('changed')">Rechnung neu laden</button></p>
    <div v-if="result" class="original-list">
      <article v-for="item in result.items" :key="item.id" class="original-row" :class="{ active: item.id === result.active_id, selecting: item.id === selected?.id }">
        <div class="format-icon" aria-hidden="true">{{ item.media_type === 'application/xml' || item.kind === 'xml' ? 'XML' : 'PDF' }}</div>
        <div class="original-info"><div class="original-title"><strong>{{ item.role === 'supporting' ? (item.media_type === 'application/xml' ? 'Weitere XML-Ausfertigung' : 'Beilage') : originalLabel(item.kind, item.validation_report) }}</strong><span v-if="item.id === result.active_id" class="active-label">Aktive Quelle</span><span v-else-if="item.kind === 'zugferd' && item.role !== 'supporting'" class="subtle">Bevorzugtes Format</span></div><p class="filename">{{ item.filename }}</p><p v-if="item.evidence.length" class="evidence">{{ item.evidence.join(' · ') }}</p>
          <div class="original-actions"><a :href="fileUrl(item.id)">Original herunterladen ↗</a><button v-if="result.can_switch && item.selectable && item.id !== result.active_id" type="button" class="secondary-button" :disabled="busy" @click="choose(item)">Diese Quelle prüfen und wählen</button></div>
        </div>
      </article>
    </div>
    <p v-if="result?.locked_reason" class="locked-note">{{ result.locked_reason }} Alle Originale bleiben einsehbar.</p>
    <p v-else-if="result && result.items.filter(i => i.selectable).length > 1" class="locked-note">Quellenwechsel vor der Genehmigung: durch das Sekretariat oder die zuständigen Budgetverantwortlichen.</p>
    <form v-if="selected" ref="selectionForm" class="source-review" tabindex="-1" @submit.prevent="save">
      <h3>Auf {{ originalLabel(selected.kind) }} wechseln</h3><p>{{ selected.filename }}</p>
      <InvoiceDocumentPreview :metadata="selected.metadata" :report="selected.validation_report" />
      <p class="locked-note">Die Rechnungsdaten und der Prüfbericht werden aus dieser Datei neu übernommen. Bereits dokumentierte Erstprüfungen bleiben im Verlauf erhalten und müssen für die neue Quelle wiederholt werden.</p>
      <label class="form-field">Grund für den Wechsel<textarea v-model="reason" required minlength="5" maxlength="500" rows="2" :disabled="busy" placeholder="Zum Beispiel: Die separat gelieferte XML soll als Rechnungsquelle verwendet werden." /></label>
      <label class="review-check"><input v-model="reviewed" type="checkbox" required :disabled="busy"> Ich habe dieses Original geprüft und möchte es als Rechnungsquelle verwenden.</label>
      <div class="form-actions"><button type="button" class="secondary-button" :disabled="busy" @click="selected = null">Abbrechen</button><button class="primary-button" :disabled="busy || !reviewed || reason.trim().length < 5">{{ busy ? 'Original wird geprüft …' : 'Rechnungsquelle wechseln' }}</button></div>
    </form>
  </section>
</template>
<script setup lang="ts">
import { originalLabel, type BundleOriginal } from '~/types/inboxBundle';
import InvoiceDocumentPreview from './InvoiceDocumentPreview.vue';
const props = defineProps<{ invoiceId: string; version: number }>();
const emit = defineEmits<{ changed: [] }>();
interface Originals { active_id: string | null; can_switch: boolean; locked_reason: string | null; items: BundleOriginal[] }
const result = ref<Originals | null>(null); const selected = ref<BundleOriginal | null>(null);
const busy = ref(false); const error = ref(''); const reason = ref(''); const reviewed = ref(false); const selectionForm = ref<HTMLElement>();
const base = computed(() => '/api/v1/inbox/invoices/' + props.invoiceId);
const fileUrl = (id: string) => base.value + '/originals/' + id + '/file';
async function load() {
  try { error.value = ''; result.value = await $fetch<Originals>(base.value + '/originals'); }
  catch { error.value = 'Die zugehörigen Originale konnten nicht geladen werden.'; }
}
async function choose(item: BundleOriginal) { selected.value = item; reason.value = ''; reviewed.value = false; await nextTick(); selectionForm.value?.focus(); selectionForm.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
async function save() {
  if (busy.value || !selected.value || !reviewed.value) return;
  busy.value = true; error.value = '';
  try {
    await $fetch(base.value + '/source', { method: 'PUT', headers: { 'If-Match': String(props.version) },
      body: { document_id: selected.value.id, reason: reason.value, reviewed: reviewed.value }, timeout: 130000, retry: 0 });
    selected.value = null; emit('changed');
  } catch (cause: unknown) { const detail = (cause as { data?: { detail?: unknown } }).data?.detail; error.value = typeof detail === 'string' ? detail : 'Die Rechnungsquelle konnte nicht gewechselt werden. Bitte neu laden und erneut prüfen.'; }
  finally { busy.value = false; }
}
onMounted(load);
</script>
<style scoped>
.originals-card { border:1px solid var(--line); border-radius:14px; padding:24px; background:var(--surface); min-width:0; }.originals-heading { display:flex; justify-content:space-between; align-items:center; gap:16px; }.eyebrow { color:var(--muted); text-transform:uppercase; font-size:.7rem; letter-spacing:.1em; font-weight:700; margin:0 0 8px; }h2 { font-size:1.15rem; font-weight:700; margin:0; }.file-count { border-radius:50%; background:var(--surface-subtle); width:36px; height:36px; display:grid; place-items:center; color:var(--accent); font-weight:700; flex-shrink:0; }.intro { color:var(--muted); font-size:.85rem; line-height:1.65; margin:14px 0 20px; }.original-list { display:grid; gap:12px; }.original-row { display:flex; gap:14px; padding:16px; border:1px solid var(--line); border-radius:10px; }.original-row.active { border-color:var(--accent-line); background:var(--surface-subtle); }.original-row.selecting { outline:2px solid var(--accent); }.format-icon { border:1px solid var(--line); border-radius:6px; height:40px; min-width:36px; display:grid; place-items:center; font-size:.6rem; font-weight:800; color:var(--muted); }.original-info { min-width:0; flex:1; }.original-title { display:flex; flex-wrap:wrap; gap:8px 12px; align-items:center; font-size:.85rem; }.active-label { color:var(--accent); font-size:.72rem; font-weight:700; }.filename { font-size:.85rem; margin:8px 0; overflow-wrap:anywhere; }.evidence { color:var(--muted); font-size:.74rem; line-height:1.65; }.original-actions { display:flex; align-items:center; flex-wrap:wrap; gap:10px 16px; margin-top:12px; font-size:.8rem; }.original-actions button { font-size:.8rem; }.locked-note { color:var(--muted); font-size:.8rem; line-height:1.65; margin:18px 0 0; }.source-review { border-top:1px solid var(--line); padding-top:22px; margin-top:22px; }.source-review h3 { font-weight:700; }.source-review > p { margin:12px 0; overflow-wrap:anywhere; }.source-review .form-field { margin-top:18px; }.review-check { display:flex; gap:10px; align-items:flex-start; line-height:1.6; margin:18px 0; font-size:.85rem; }.review-check input { margin-top:5px; }.form-actions { display:flex; justify-content:flex-end; flex-wrap:wrap; gap:10px; }.subtle { color:var(--muted); font-size:.72rem; }
@media(max-width:640px) { .originals-card { padding:18px; }.format-icon { display:none; }.original-row { padding:14px; }.form-actions > * { flex:1; } }
</style>
