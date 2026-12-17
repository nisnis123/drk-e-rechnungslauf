<template>
  <div class="intake-check" :class="{ pinned: visible }">
    <div role="status" aria-atomic="true">
      <button
        v-if="visible" type="button" class="check-action" :data-tone="tone"
        :aria-haspopup="failed ? undefined : 'dialog'" :disabled="disabled" @click="open">
        <AppIcon :name="tone === 'info' ? 'info' : 'alert'" />
        <span class="summary">
          <strong>{{ title }}</strong>
          <span v-if="first && !failed" class="match">{{ hitLabels[first.status] }}<template v-if="first.invoice_number"> · {{ first.invoice_number }}</template></span>
        </span>
        <span v-if="locked" class="locked">Speichern gesperrt</span>
        <span class="action">{{ failed ? 'Erneut prüfen' : locked ? 'Prüfen' : 'Details' }} <AppIcon name="arrow" /></span>
      </button>
    </div>
    <div v-if="!visible" class="legend"><slot /></div>
    <RechnungenInvoiceWorkflowDialog v-if="showDetails" title="Dublettenprüfung" invoice-number="" @close="showDetails = false">
      <RechnungenDuplicateNotice
        v-model="decision" :report="report" :documents="documents" :current="current"
        :can-ignore="canIgnore" :can-request="canRequest" @refresh="refresh"
        @ignore="ignore" @request="reason => { showDetails = false; emit('request', reason) }" />
      <div class="legend"><slot /></div>
    </RechnungenInvoiceWorkflowDialog>
  </div>
</template>

<script setup lang="ts">
import { hitLabels, type Comparison, type DuplicateDecision, type DuplicateReport, type DuplicateHit } from '~/utils/invoiceDuplicates';

const props = defineProps<{
  report?: DuplicateReport | null; documents?: DuplicateHit[]; current?: Comparison;
  pending?: boolean; failed?: boolean; disabled?: boolean; canIgnore?: boolean; canRequest?: boolean;
}>();
const decision = defineModel<DuplicateDecision | null>({ default: null });
const emit = defineEmits<{ refresh: []; ignore: []; request: [reason: string] }>();
const showDetails = ref(false);
const first = computed(() => props.report?.matches[0] ?? props.documents?.[0]);
const visible = computed(() => !props.pending && !!(props.failed || props.report || first.value));
const reviewed = computed(() => !!decision.value || !!(props.report?.review && !props.report.blocked));
const locked = computed(() => props.failed || (props.report?.blocked && !reviewed.value));
const title = computed(() => props.failed ? 'Dublettenprüfung fehlgeschlagen' : reviewed.value ? 'Treffer geprüft'
  : props.report?.hard ? 'Dublette erkannt' : 'Mögliche Dublette');
const tone = computed(() => props.failed ? 'danger' : reviewed.value ? 'info'
  : props.report?.hard || first.value?.status === 'paid' ? 'danger' : 'warning');

function refresh() {
  showDetails.value = false;
  emit('refresh');
}
function open() {
  if (props.failed) refresh();
  else if (visible.value) showDetails.value = true;
}
async function ignore() {
  showDetails.value = false;
  await nextTick(); // Close the modal before moving focus to the reason field.
  emit('ignore');
}
watch([() => props.pending, () => props.report, decision], () => { showDetails.value = false; });
</script>

<style scoped>
/* Both states occupy the same row. The comparison dialog is outside the form flow. */
.intake-check { position:relative; min-width:0; min-height:46px; container-type:inline-size; }
.pinned { position:sticky; top:8px; z-index:12; }
.legend { color:var(--muted); font-size:.8125rem; line-height:1.45; display:flex; align-items:center; min-height:46px; }
.check-action {
  --ink:var(--warning-text); --fill:var(--warning-bg); --edge:var(--warning-line);
  display:flex; align-items:center; gap:10px; height:46px; width:100%; text-align:left;
  border:1px solid var(--edge); border-left-width:4px; background:var(--fill); color:var(--ink);
  padding:0 14px; border-radius:9px; font-size:.875rem; line-height:1.2; cursor:pointer;
}
.check-action[data-tone=danger] { --ink:var(--danger-text); --fill:var(--danger-bg); --edge:var(--danger-line); }
.check-action[data-tone=info] { --ink:var(--info-text); --fill:var(--info-bg); --edge:var(--info-line); }
.check-action svg { flex:none; width:18px; height:18px; }
.check-action > svg { border:1px solid currentColor; border-radius:50%; }
.summary { display:flex; gap:10px; align-items:baseline; min-width:0; }
.summary strong { flex:none; }
.match { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.locked { margin-left:auto; white-space:nowrap; }
.action { display:flex; align-items:center; gap:8px; font-weight:650; white-space:nowrap; }
.summary + .action { margin-left:auto; }
.check-action:hover .action { text-decoration:underline; text-underline-offset:3px; }
@container (max-width:620px) {
  .locked { display:none; }
  .action { margin-left:auto; }
  .summary { display:grid; gap:2px; }
  .match { font-size:.75rem; }
  .check-action { padding:0 9px; gap:7px; font-size:.8125rem; }
  .action svg { display:none; }
}
/* The mobile header can reach 81px with a custom logo. */
@media(max-width:767px) { .pinned { top:89px; } }
</style>
