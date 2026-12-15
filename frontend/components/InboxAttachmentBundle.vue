<template>
  <section class="attachment-bundle" aria-label="Rechnungsoriginale und weitere Anhänge">
    <div class="bundle-heading">
      <div class="bundle-symbol" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M8 3h8l4 4v12a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M16 3v5h4M3 7v12a5 5 0 0 0 5 5M10 12h6M10 16h4"/></svg></div>
      <div><p class="bundle-eyebrow">Ein Vorgang · alle Originale</p><h3>{{ bundle.originals.length > 1 ? 'Diese Dateien gehören zusammen' : 'Rechnungsoriginal festlegen' }}</h3><p>Die gewählte Quelle liefert die Rechnungsdaten. Alle zugeordneten Dateien bleiben beim Vorgang erhalten.</p></div>
      <span class="count-pill">{{ bundle.originals.length }} {{ bundle.originals.length === 1 ? 'Datei' : 'Dateien' }}</span>
    </div>
    <dl v-if="identity.rechnungsnummer" class="identity-strip">
      <div><dt>Rechnungsnummer</dt><dd>{{ identity.rechnungsnummer }}</dd></div>
      <div><dt>Lieferant</dt><dd>{{ identity.lieferant_name || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Bruttobetrag</dt><dd>{{ invoiceMoney(String(identity.gesamtbetrag_brutto ?? ''), String(identity.waehrung || 'EUR')) }}</dd></div>
    </dl>
    <fieldset class="source-grid" :disabled="disabled || !bundle.can_choose">
      <legend class="sr-only">Rechnungsquelle auswählen</legend>
      <label v-for="item in sources" :key="item.id" class="source-option" :class="{ chosen: selectedId === item.id }">
        <input type="radio" name="inbox-source" :value="item.id" :checked="selectedId === item.id" @change="$emit('select', item.id)">
        <span class="source-body"><span class="source-top"><strong>{{ originalLabel(item.kind) }}</strong><span v-if="item.kind === 'zugferd'" class="recommended">Bevorzugt</span></span><span class="filename">{{ item.filename }}</span><span class="source-caption">{{ item.kind === 'zugferd' ? 'PDF mit eingebetteten Rechnungsdaten' : item.kind === 'xml' ? 'Strukturierte Rechnungsdaten als XML' : 'Angaben anhand des Originals prüfen' }}</span><span v-if="selectedId === item.id" class="selection-label">✓ Als Rechnungsquelle ausgewählt</span></span>
      </label>
    </fieldset>
    <p v-if="evidence.length" class="match-proof"><span aria-hidden="true">✓</span><span><strong>Zuordnung nachvollzogen</strong><br>{{ evidence.join(' · ') }}</span></p>
    <p v-if="sources.length > 1" class="bundle-note">Sekretariat und zuständige Budgetverantwortliche können die Quelle bis zur Genehmigung wechseln. Nach einem Wechsel müssen die Angaben erneut geprüft werden.</p>
    <div v-if="supporting.length" class="supporting"><strong>Beilagen zum selben Vorgang</strong><a v-for="item in supporting" :key="item.id" :href="fileUrl(item.id)">{{ item.filename }} <span>Herunterladen ↗</span></a></div>

    <section v-if="bundle.needs_review" class="attachment-review" aria-labelledby="attachment-review-title">
      <div class="review-heading"><span class="step-number" aria-hidden="true">!</span><div><h3 id="attachment-review-title">Weitere Anhänge: gleicher oder eigener Vorgang?</h3><p>{{ bundle.can_resolve ? 'Diese Anhänge lassen sich nicht sicher automatisch zuordnen. Bitte jede Datei ansehen und entscheiden, bevor eine Rechnung erfasst wird.' : 'Das Sekretariat klärt zuerst die weiteren Anhänge dieser Nachricht. Danach kann dieser Vorgang erfasst werden.' }}</p></div></div>
      <form v-if="bundle.can_resolve" @submit.prevent="submit">
        <article v-for="item in bundle.pending" :key="item.id" class="decision-row">
          <div class="decision-file"><span class="file-type">{{ originalLabel(item.kind) }}</span><strong>{{ item.filename }}</strong><a :href="fileUrl(item.id)">Original herunterladen ↗</a></div>
          <InboxDocumentPreview :document-id="item.id" :version="item.version" />
          <label class="form-field">Zu welchem Vorgang gehört diese Datei?
            <select v-model="assignments[item.id]" required :disabled="disabled">
              <option disabled value="">Bitte bewusst auswählen …</option>
              <option :value="item.id">Eigener Vorgang · separat erfassen</option>
              <template v-if="item.kind === 'pdf'"><option v-for="target in bundle.targets.filter(t => t.id !== item.id)" :key="target.id" :value="target.id">Gleicher Vorgang wie {{ target.filename }}</option></template>
            </select>
          </label>
          <p v-if="item.kind === 'uncertain'" class="bundle-note">Die strukturierten Daten sind noch nicht verlässlich geprüft. Die Datei bleibt zunächst ein eigener Vorgang.</p>
        </article>
        <div class="review-footer"><p>{{ remaining ? `${remaining} ${remaining === 1 ? 'Entscheidung fehlt' : 'Entscheidungen fehlen'}` : 'Alle Anhänge eingeordnet. Zuordnung jetzt bestätigen.' }}</p><button class="primary-button" :disabled="disabled || remaining > 0">Zuordnung bestätigen</button></div>
      </form>
    </section>
  </section>
</template>
<script setup lang="ts">
import { originalLabel, type InboxBundle } from '~/types/inboxBundle';
import { invoiceMoney } from '~/utils/invoiceDisplay';
const props = defineProps<{ bundle: InboxBundle; selectedId: string; disabled?: boolean }>();
const emit = defineEmits<{ select: [id: string]; resolve: [assignments: Record<string, string>] }>();
const sources = computed(() => props.bundle.originals.filter(item => item.role !== 'supporting'));
const supporting = computed(() => props.bundle.originals.filter(item => item.role === 'supporting'));
const evidence = computed(() => [...new Set(sources.value.flatMap(item => item.evidence))]);
const identity = computed(() => props.bundle.originals.find(item => item.id === props.selectedId)?.metadata || {});
const assignments = ref<Record<string, string>>({});
watch(() => props.bundle, value => { assignments.value = Object.fromEntries(value.pending.map(item => [item.id, ''])); }, { immediate: true });
const remaining = computed(() => props.bundle.pending.filter(item => !assignments.value[item.id]).length);
const fileUrl = (id: string) => '/api/v1/inbox/documents/' + id + '/file';
function submit() { if (!remaining.value && !props.disabled) emit('resolve', { ...assignments.value }); }
</script>
<style scoped>
.attachment-bundle { border:1px solid var(--line); border-radius:16px; padding:24px; margin:20px 0 28px; background:var(--surface); color:var(--text); }
.identity-strip { display:grid; grid-template-columns:1fr 1.4fr 1fr; gap:16px; padding:18px 0; margin:18px 0 0; border-top:1px solid var(--line); border-bottom:1px solid var(--line); }.identity-strip dt { color:var(--muted); font-size:.74rem; margin-bottom:6px; }.identity-strip dd { margin:0; font-size:.88rem; font-weight:650; overflow-wrap:anywhere; }
.bundle-heading { display:flex; align-items:flex-start; gap:16px; }.bundle-heading > div:nth-child(2) { flex:1; min-width:0; }.bundle-symbol { width:44px; height:48px; flex-shrink:0; border-radius:12px; display:grid; place-items:center; color:var(--accent); background:var(--surface-subtle); }.bundle-symbol svg { width:27px; height:27px; }
.bundle-eyebrow { font-size:.7rem; text-transform:uppercase; letter-spacing:.1em; font-weight:700; color:var(--muted); margin:0 0 6px; }h3 { font-size:1.08rem; font-weight:700; margin:0 0 8px; }p { font-size:.88rem; line-height:1.65; margin:0; color:var(--muted); }.count-pill,.recommended { font-size:.72rem; font-weight:700; border-radius:20px; padding:5px 9px; background:var(--surface-subtle); white-space:nowrap; }
.source-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr)); gap:12px; padding:0; margin:22px 0 14px; border:0; }.source-option { display:flex; gap:12px; padding:18px; border:1px solid var(--line); border-radius:12px; cursor:pointer; min-width:0; transition:border-color .15s,box-shadow .15s; }.source-option:hover { border-color:var(--accent); }.source-option.chosen { border:2px solid var(--accent); padding:17px; background:var(--surface-subtle); }.source-option:focus-within { outline:3px solid var(--accent-line); outline-offset:3px; }.source-option input { margin:5px 0 0; accent-color:var(--accent); width:18px; height:18px; flex-shrink:0; }.source-body { display:grid; gap:9px; min-width:0; flex:1; }.source-top { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; }.filename { overflow-wrap:anywhere; font-size:.88rem; }.source-caption { color:var(--muted); font-size:.8rem; line-height:1.5; }.selection-label { color:var(--accent); font-size:.78rem; font-weight:700; }.match-proof { display:flex; align-items:start; gap:10px; background:var(--surface-subtle); padding:14px; border-radius:10px; font-size:.8rem; }.match-proof > span:first-child { color:var(--success-text); font-weight:700; }.match-proof strong { color:var(--text); }.bundle-note { margin-top:12px; font-size:.8rem; }
.supporting { display:grid; gap:10px; margin-top:20px; font-size:.85rem; }.supporting a { display:flex; justify-content:space-between; gap:12px; overflow-wrap:anywhere; }.supporting a span { color:var(--muted); }
.attachment-review { border-top:1px solid var(--line); margin-top:24px; padding-top:24px; }.review-heading { display:flex; gap:12px; }.step-number { width:28px; height:28px; border:1px solid var(--accent-line); color:var(--accent); border-radius:50%; display:grid; place-items:center; flex-shrink:0; font-weight:700; }.decision-row { margin-top:18px; padding:18px; border:1px solid var(--line); border-radius:12px; }.decision-file { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; font-size:.85rem; }.decision-file strong { flex:1; overflow-wrap:anywhere; }.decision-file a { font-size:.78rem; }.file-type { background:var(--surface-subtle); padding:5px 8px; border-radius:5px; font-size:.7rem; }.decision-row .form-field { margin-top:16px; }.decision-row select { width:100%; }.review-footer { display:flex; align-items:center; justify-content:space-between; gap:16px; margin-top:18px; }
@media(max-width:640px) { .attachment-bundle { padding:16px; }.identity-strip { grid-template-columns:1fr 1fr; }.identity-strip > div:nth-child(2) { grid-column:1 / -1; grid-row:2; }.bundle-symbol,.count-pill { display:none; }.decision-row { padding:14px; }.review-footer { align-items:stretch; flex-direction:column; }.decision-file a { width:100%; } }
</style>
