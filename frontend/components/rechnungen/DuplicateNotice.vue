<template>
  <div v-if="failed" class="duplicate-status error-box" role="alert">
    Dublettenprüfung nicht verfügbar.
    <button type="button" class="secondary-button" @click="emit('refresh')">Erneut prüfen</button>
  </div>
  <section v-else-if="report || first" class="duplicate-notice" :class="{ compact }" :data-tone="tone" aria-label="Dublettenprüfung">
    <div class="summary">
      <svg v-if="tone !== 'info'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 4a2 2 0 0 1 3.4 0l8.1 14a2 2 0 0 1-1.7 3H3.9a2 2 0 0 1-1.7-3zM12 9v4M12 17h.01" /></svg>
      <AppIcon v-else name="info" />
      <div class="heading" role="status">
        <strong>{{ title }}<template v-if="first"> · {{ hitLabels[first.status] || 'Im Posteingang' }}</template></strong>
        <div v-if="first">{{ evidenceLabels[first.evidence] }}<template v-if="first.invoice_number"> · Nr. {{ first.invoice_number }}</template><template v-if="hits.length > 1"> · {{ hits.length }} Treffer</template></div>
        <div v-if="report?.restricted">Ein Treffer liegt außerhalb Ihres Zugriffsbereichs. Bitte mit dem Sekretariat klären.</div>
        <div v-if="first?.status === 'paid'">{{ money(first.paid_amount, first.currency || 'EUR') }} bezahlt {{ first.payment_date ? 'am ' + date(first.payment_date) : '· Datum nicht hinterlegt' }}</div>
        <div v-if="first?.status === 'rejected'">{{ first.reason || 'Kein Ablehnungsgrund hinterlegt' }}</div>
        <div v-if="first && !compact && first.line_match">Positionen · {{ lineComparison(first) }}</div>
      </div>
      <div v-if="first" class="tools">
        <NuxtLink v-if="!compact && first.id" :to="link(first)" target="_blank" rel="noopener">{{ first.filename ? 'Eingang' : 'Vorgang' }} öffnen ↗</NuxtLink>
        <button type="button" class="compare" :aria-expanded="expanded" @click="expanded = !expanded">
          {{ expanded ? 'Vergleich schließen' : 'Vergleichen' }} <AppIcon :name="expanded ? 'close' : 'arrow'" />
        </button>
      </div>
    </div>
    <div v-if="expanded" class="comparisons">
      <article v-for="match in hits" :key="match.id">
        <div class="row">
          <strong>{{ hitLabels[match.status] }} · {{ match.filename || match.invoice_number }} · {{ date(match.created_at) }}</strong>
          <NuxtLink v-if="match.id" :to="link(match)" target="_blank" rel="noopener">{{ match.filename ? 'Eingang' : 'Vorgang' }} öffnen ↗</NuxtLink>
        </div>
        <p>{{ evidenceLabels[match.evidence] }}<template v-if="match.same_domain && match.evidence !== 'domain'"> · Gleiche Absenderdomain</template><template v-if="match.same_seller"> · Gleiche Lieferantenkennung</template></p>
        <p v-if="match.status === 'paid'">{{ money(match.paid_amount, match.currency || 'EUR') }} bezahlt {{ match.payment_date ? 'am ' + date(match.payment_date) : '' }}</p>
        <p v-if="match.status === 'rejected'">{{ match.declined_at ? date(match.declined_at) + ' · ' : '' }}{{ match.reason || 'Kein Ablehnungsgrund hinterlegt' }}</p>
        <table>
          <thead><tr><th>Merkmal</th><th>Aktuell</th><th>Vergleich</th></tr></thead>
          <tbody><tr v-for="field in comparison(match)" :key="field.label" :class="{ different: field.different }">
            <th scope="row"><template v-if="field.label === 'Rechnungsnr.'"><span class="long-label">Rechnungsnr.</span><span class="short-label">Nr.</span></template><template v-else>{{ field.label }}</template> {{ field.different ? '≠' : '' }}</th>
            <td>{{ field.left || 'Unbekannt' }}</td><td>{{ field.right || 'Unbekannt' }}</td>
          </tr></tbody>
        </table>
        <p>{{ lineComparison(match) }}</p>
      </article>
    </div>
    <div v-if="!compact && !pending && (!closed || report?.review)" class="resolution">
      <p v-if="report?.review" class="review">
        <strong>{{ decisionLabels[report.review.kind] }}</strong> · {{ report.review.actor }} · {{ reviewTime(report.review.at) }}
        <template v-if="report.review.reason"> · {{ report.review.reason }}</template>
        <b v-if="report.blocked && report.review.kind !== 'request'"> · Daten geändert, bitte erneut prüfen.</b>
      </p>
      <template v-if="!closed">
        <p v-if="report?.hard">Das Original oder die Rechnungsnummer dieses Lieferanten ist bereits erfasst. Eine zweite Buchung ist gesperrt.</p>
        <p v-else-if="report?.blocked">{{ actionHint }}</p>
        <p v-else-if="report && invoiceId">{{ nextHint }}</p>
        <p v-else-if="!report">Weitere Eingänge sind noch keine Buchung. Bitte nur ein Original erfassen.</p>
        <div class="row">
          <button v-if="canIgnore" type="button" class="secondary-button" @click="emit('ignore')">Als Dublette zurückstellen</button>
          <button v-if="report?.blocked && choices.length && !editing" type="button" class="secondary-button" @click="startReview">{{ decision ? 'Vermerk ändern' : choices.length === 1 && choices[0] === 'request' ? 'Klärung anfordern' : 'Treffer klären' }}</button>
          <button v-if="report?.blocked && !compact" type="button" class="text-link" @click="emit('refresh')">Erneut prüfen</button>
        </div>
        <p v-if="decision && !editing" class="review"><b>{{ decisionLabels[decision.kind] }}</b> · {{ decision.reason }} · Wird beim Speichern dokumentiert.</p>
        <div v-if="editing && report && report.blocked && choices.length" class="decision">
          <label class="form-field">Prüfergebnis
            <select v-model="choice"><option disabled value="">Bitte auswählen</option><option v-for="id in choices" :key="id" :value="id">{{ id === 'request' ? 'Klärung beim Sekretariat anfordern' : decisionLabels[id] }}</option></select>
          </label>
          <p v-if="choice === 'request'">Das Sekretariat und die Kasse sehen die Rückfrage im Posteingang. Die Bearbeitung pausiert bis zur Klärung.<template v-if="!invoiceId"> Änderungen am Erfassungsformular werden dabei verworfen.</template></p>
          <label class="form-field">Begründung (mindestens 10 Zeichen)
            <textarea v-model="reason" rows="2" maxlength="1000" placeholder="Was wurde geprüft? Welche Abweichung ist entscheidend?" />
          </label>
          <div class="row">
            <button type="button" class="secondary-button" :disabled="saving" @click="cancel">Abbrechen</button>
            <button type="button" class="primary-button" :disabled="!choice || reason.trim().length < 10 || saving" @click="confirm">{{ choice === 'request' ? 'Klärung anfordern' : 'Entscheidung festhalten' }}</button>
          </div>
        </div>
        <p v-if="saveError" role="alert">{{ saveError }}</p>
      </template>
    </div>
  </section>
</template>
<script setup lang="ts">
import { invoiceDate as date, invoiceMoney as money, invoiceTimestamp as reviewTime } from '~/utils/invoiceDisplay';
import { decisionLabels, hitLabels, evidenceLabels, lineComparison, type DecisionKind, type Comparison,
  type DuplicateReport, type DuplicateDecision, type DuplicateHit } from '~/utils/invoiceDuplicates';

const props = defineProps<{
  report?: DuplicateReport | null; documents?: DuplicateHit[]; current?: Comparison; compact?: boolean; initiallyExpanded?: boolean;
  canIgnore?: boolean; canRequest?: boolean; closed?: boolean; invoiceId?: string; version?: number; pending?: boolean; failed?: boolean; stage?: string;
}>();
const emit = defineEmits<{ ignore: []; refresh: []; request: [reason: string] }>();
const decision = defineModel<DuplicateDecision | null>({ default: null });
const expanded = ref(!!props.initiallyExpanded && !!(props.report?.matches.length || props.documents?.length));
const editing = ref(false), saving = ref(false), saveError = ref('');
const choice = ref<DecisionKind | ''>(''), reason = ref('');
const hits = computed(() => [...props.report?.matches || [], ...props.documents || []]);
const first = computed(() => hits.value[0]);
const title = computed(() => props.report?.review && !props.report.blocked ? decisionLabels[props.report.review.kind] :
  first.value?.evidence === 'domain' ? 'Lieferant ungeklärt' : 'Mögliche Dublette');
const tone = computed(() => props.report && !props.report.blocked ? 'info' :
  first.value?.status === 'paid' ? 'danger' : first.value?.status === 'rejected' && !props.report?.restricted ? 'info' : 'warning');
const payment = computed(() => ['PAID', 'MARK_AS_PAID'].includes(props.stage || ''));
const nextHint = computed(() => {
  if (payment.value) return 'Vor der Zahlung den Zahlungsstatus beider Vorgänge abgleichen. Das System prüft die Treffer bei der Bestätigung erneut.';
  if (props.stage === 'LEAD_APPROVAL') return 'Vor der Leitungsfreigabe den Prüfvermerk und den verknüpften Vorgang abgleichen.';
  return 'Bitte Leistung, Bestellung und Abweichungen anhand der Originale prüfen.';
});
const actionHint = computed(() => {
  if (props.report?.review?.kind === 'request') return 'Die Rückfrage liegt im Posteingang für das Sekretariat und die Kasse. Die Bearbeitung pausiert bis zur Klärung.';
  if (props.invoiceId && !props.report?.can_review) return 'Die zuständige Bearbeitung muss den Treffer vor dem nächsten Schritt klären.';
  if (first.value?.evidence === 'domain') return 'Die Domain allein belegt keine Dublette. Bitte den Lieferanten am Original prüfen und zuordnen.';
  if (payment.value) return 'Zahlung gesperrt. Bitte den früheren Vorgang und seinen Zahlungsstatus abgleichen.';
  if (props.stage === 'LEAD_APPROVAL') return 'Leitungsfreigabe gesperrt. Bitte die Abweichungen zum verlinkten Vorgang prüfen und begründen.';
  if (first.value?.status === 'rejected') return 'Ablehnungsgrund und Änderungen prüfen. Eine korrigierte oder ergänzte Einreichung ist möglich.';
  if (first.value?.status === 'open') return 'Parallele Bearbeitung vermeiden. Bitte zuerst klären, welcher Vorgang weiterläuft.';
  return props.invoiceId ? 'Freigabe und Zahlung erfordern eine dokumentierte Klärung.' : 'Vor der Übernahme bitte die Treffer prüfen und die Entscheidung begründen.';
});
const choices = computed<DecisionKind[]>(() => {
  const values = props.report?.choices || [];
  if (!props.invoiceId) return props.canRequest ? [...values, 'request'] : values;
  if (!props.report?.can_review) return [];
  return props.report.review?.kind === 'request' ? values : [...values, 'request'];
});
function startReview() {
  if (choices.value.length === 1) choice.value = choices.value[0]!;
  editing.value = true;
}
function cancel() {
  editing.value = false; choice.value = decision.value?.kind || ''; reason.value = decision.value?.reason || ''; saveError.value = '';
}
watch(() => props.report?.fingerprint, () => { expanded.value = false; cancel(); });
function link(item: DuplicateHit) {
  return (item.filename ? '/posteingang?document=' : '/rechnungen/RechnungseingangEinzelansicht?id=') + encodeURIComponent(item.id);
}
function comparison(match: DuplicateHit) {
  const left = props.report?.current || props.current || {};
  const amount = (item: Comparison) => item.amount ? money(String(item.amount).replace(',', '.'), item.currency || 'Währung unbekannt') : '';
  return [
    ['Lieferant', left.supplier_name, match.supplier_name],
    ['Rechnungsnr.', left.invoice_number, match.invoice_number],
    ['Brutto', amount(left), amount(match)],
    ['Datum', left.invoice_date && date(left.invoice_date), match.invoice_date && date(match.invoice_date)],
    ['Bestellung', left.order, match.order],
    ['Positionen', left.lines || null, match.lines || null],
  ].map(([label, a, b]) => ({ label: String(label), left: a, right: b, different: !!a && !!b && a !== b }));
}
async function confirm() {
  if (!choice.value || !props.report || saving.value) return;
  const value = { kind: choice.value, reason: reason.value.trim(), fingerprint: props.report.fingerprint };
  if (!props.invoiceId) {
    if (choice.value === 'request') emit('request', value.reason);
    else { decision.value = value; editing.value = false; }
    return;
  }
  saving.value = true; saveError.value = '';
  try {
    await $fetch('/api/v1/incoming-e-invoices/invoice/' + props.invoiceId + '/duplicate-review', {
      method: 'POST', headers: { 'If-Match': String(props.version) }, body: value, retry: 0,
    });
    emit('refresh');
  } catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    saveError.value = typeof detail === 'string' ? detail : 'Prüfvermerk konnte nicht gespeichert werden. Bitte erneut prüfen.';
  } finally { saving.value = false; }
}
</script>
<style scoped>
.duplicate-notice:not(:first-child), .duplicate-status:not(:first-child) { margin-top:18px; }
.duplicate-notice:not(:last-child), .duplicate-status:not(:last-child) { margin-bottom:18px; }
.duplicate-status.error-box { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; }
.duplicate-notice { --fill: var(--warning-bg); --ink: var(--warning-text); --edge: var(--warning-line); background:var(--fill); color:var(--ink); border:1px solid var(--edge); border-left:4px solid var(--edge); border-radius:10px; font-size:.875rem; line-height:1.55; overflow-wrap:anywhere; min-width:0; }
.duplicate-notice[data-tone=danger] { --fill:var(--danger-bg); --ink:var(--danger-text); --edge:var(--danger-line); }
.duplicate-notice[data-tone=info] { --fill:var(--info-bg); --ink:var(--info-text); --edge:var(--info-line); }
.duplicate-notice.compact { margin:0; border-radius:0; border-width:0 0 1px 4px; }
.summary { display:flex; flex-wrap:wrap; position:relative; align-items:center; gap:12px; padding:14px 20px 14px 56px; }
.summary > svg { position:absolute; top:14px; left:20px; width:24px; height:24px; }
.heading { flex:1 1 19rem; min-width:0; }
.heading strong { font-size:1rem; color:inherit; }
.tools,.row,.compare { display:flex; flex-wrap:wrap; align-items:center; gap:12px 16px; }
.row { justify-content:space-between; }
.row:empty { display:none; }
.compare { flex-wrap:nowrap; gap:8px; padding:9px 14px; border:1px solid var(--edge); background:var(--surface); color:var(--ink); border-radius:8px; font-weight:650; cursor:pointer; }
.compare svg { flex-shrink:0; width:16px; height:16px; }
.compare:hover { background:var(--surface-hover); }
a,.text-link { color:inherit; text-decoration:underline; text-underline-offset:3px; cursor:pointer; font-weight:600; }
.comparisons,.resolution { padding:0 20px 14px; }
.resolution { display:grid; gap:14px; }
.review { border-top:1px solid var(--edge); padding-top:10px; }
.comparisons article,.decision { padding:14px; background:var(--surface); color:var(--text); border-radius:8px; display:grid; gap:10px; }
.decision textarea { field-sizing:content; min-height:calc(2lh + 24px); }
.comparisons article + article { margin-top:10px; }
.comparisons a { color:var(--accent-text); }
table { width:100%; table-layout:fixed; text-align:left; font-size:.82rem; }
td,th { padding:6px; border-bottom:1px solid var(--line); vertical-align:top; }
th:first-child { width:max(24%, 7.5rem); }
.short-label { display:none; }
.different { color:var(--warning-text); background:var(--warning-bg); }
@media(max-width:850px) {
  .summary { padding-inline:47px 14px; }
  .summary > svg { left:14px; }
  .comparisons,.resolution { padding:0 14px 14px; }
  .comparisons article { padding:8px; }
  td,th { padding:5px 3px; }
}
@media(max-width:520px) {
  th:first-child { width:max(29%, 5rem); }
  .long-label { display:none; }
  .short-label { display:inline; }
}
@media(max-width:380px) {
  .compare { padding-inline:10px; gap:6px; }
  .comparisons { padding-inline:8px; }
  .comparisons article { padding-inline:6px; }
  table { font-size:.75rem; }
  td,th { padding-inline:2px; }
  td { letter-spacing:-.02em; }
  th:first-child { width:4.5rem; }
}
</style>
