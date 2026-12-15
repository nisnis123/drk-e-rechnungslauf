<template>
  <Teleport to="body">
    <dialog ref="dialog" class="cancellation-dialog" aria-labelledby="cancellation-title" @cancel.prevent="!busy && emit('close')">
      <form @submit.prevent="mode === 'storno' ? openPreview(true) : submit()">
        <div class="heading"><h2 id="cancellation-title">Rechnungsworkflow abbrechen</h2><button type="button" class="secondary-button" :disabled="busy" aria-label="Schließen" @click="emit('close')">×</button></div>
        <p v-if="loading" role="status">Verfügbare Optionen werden geladen …</p>
        <p v-if="error && !previewOpen" class="error-box" role="alert">{{ error }}</p>
        <template v-if="options">
          <p>Der Workflow endet. Die ursprüngliche Rechnung und der bisherige Verlauf bleiben erhalten.</p>
          <fieldset :disabled="busy">
            <legend>Wie möchten Sie abbrechen?</legend>
            <label class="choice"><input v-model="mode" type="radio" value="internal"><span><strong>Nur intern abbrechen</strong><small>Es wird keine Stornorechnung an den Empfänger geschickt.</small></span></label>
            <label class="choice"><input v-model="mode" type="radio" value="storno" :disabled="!options.cancellation_available"><span><strong>Abbrechen und Stornorechnung versenden</strong><small>Die bereits versendete Rechnung wird vollständig storniert.</small></span></label>
          </fieldset>
          <p v-if="!options.cancellation_available" class="subtle">{{ options.cancellation_reason }}</p>
          <template v-if="mode === 'storno'">
            <p v-if="preparing" role="status">Stornorechnung wird erstellt und geprüft …</p>
            <button v-if="!draft && !preparing" type="button" class="secondary-button" @click="prepare">Stornorechnung vorbereiten</button>
            <template v-if="draft">
              <div class="document-summary"><strong>Stornorechnung {{ draft.cancellation_number }}</strong><p>Zur Rechnung {{ draft.original_invoice_number }} · {{ invoiceMoney(draft.totals.gross, draft.document.waehrung) }}</p><p>Der Beleg wird vollständig aus der Originalrechnung erstellt und kann nicht bearbeitet werden.</p></div>
              <button type="button" class="secondary-button" @click="openPreview(false)">PDF ansehen</button>
              <p><strong>An:</strong> {{ draft.recipient }}</p>
              <p class="subtle">Betreff und Nachricht können Sie vor dem Versand anpassen.</p>
              <fieldset :disabled="busy">
                <label class="form-field">Betreff<input v-model="draft.subject" required maxlength="200"></label>
                <label class="form-field">Nachricht<textarea v-model="draft.body" required maxlength="10000" rows="8" /></label>
              </fieldset>
              <RechnungenMailAttachments v-model="draft.attachment_options.include_additional_file"
                :options="draft.attachment_options" :disabled="busy" />
              <p class="subtle">Der Versand erfolgt über das Rechnungspostfach. Den Versandstatus finden Sie anschließend am Vorgang und im Postausgang.</p>
            </template>
          </template>
          <fieldset v-if="options.cancel" :disabled="busy">
            <label class="form-field">Grund für den Abbruch
              <textarea v-model="comment" required maxlength="2000" rows="3" />
            </label>
            <label class="choice"><input v-model="confirmed" type="checkbox" required>
              {{ mode === 'storno' ? 'Ich bestätige den Abbruch und den Versand der Stornorechnung.' : 'Ich bestätige den internen Abbruch des Rechnungsworkflows.' }}
            </label>
          </fieldset>
          <div class="actions"><button type="button" class="secondary-button" :disabled="busy" @click="emit('close')">Zurück</button><button class="primary-button" :disabled="busy || !options.cancel || !confirmed || !comment.trim() || (mode === 'storno' && (!draft || preparing || !draft.subject.trim() || !draft.body.trim()))">{{ busy ? 'Wird verarbeitet …' : mode === 'storno' ? 'Stornorechnung prüfen' : 'Workflow intern abbrechen' }}</button></div>
        </template>
      </form>
    </dialog>
  </Teleport>
  <RechnungenInvoicePreviewDialog
    v-if="previewOpen && draft" :title="`Geprüfte Stornorechnung ${draft.cancellation_number}`"
    :pdf-url="`${base}/cancellation-document/pdf`" :pdf-name="draft.file_name"
    :xml-url="`${base}/cancellation-document/xml`" :xml-name="draft.xml_name" :busy="busy" @close="previewOpen = false">
    <template #subtitle><p class="subtle">Zur Rechnung {{ draft.original_invoice_number }} · {{ invoiceMoney(draft.totals.gross, draft.document.waehrung) }}</p></template>
    <EInvoiceValidationReport v-if="draft.validation_report" :report="draft.validation_report" context="outgoing" compact />
    <p v-if="confirmDispatch">Versand an {{ draft.recipient }}</p>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <template v-if="confirmDispatch" #actions="{ loading: pdfLoading }">
      <button type="button" class="primary-button" :disabled="busy || pdfLoading" @click="submit">{{ busy ? 'Wird verarbeitet …' : 'Abbrechen und Stornorechnung versenden' }}</button>
    </template>
  </RechnungenInvoicePreviewDialog>
</template>
<script setup lang="ts">
import { invoiceMoney } from '~/utils/invoiceDisplay';
import type { DocumentValidationReport } from '~/types/documentValidation';
const comment = ref('');
const confirmed = ref(false);

interface Options { cancel: boolean; cancellation_available: boolean; cancellation_reason: string | null; invoice_version: number }
interface Draft {
  recipient: string; subject: string; body: string; file_name: string; xml_name: string;
  attachment_options: import('~/utils/invoiceDispatch').AttachmentOptions;
  cancellation_number: string; original_invoice_number: string; expected_invoice_version: number;
  totals: { gross: string }; document: { waehrung: string };
  validation_report?: DocumentValidationReport;
}
const props = defineProps<{ invoiceId: string }>();
const emit = defineEmits<{ close: []; cancelled: [] }>();
const dialog = ref<HTMLDialogElement>();
const mode = ref<'internal' | 'storno'>('internal');
const options = ref<Options | null>(null), draft = ref<Draft | null>(null);
const loading = ref(true), preparing = ref(false), busy = ref(false), error = ref('');
const previewOpen = ref(false), confirmDispatch = ref(false);
let disposed = false;
const base = `/api/v1/workflows/invoice/${props.invoiceId}`;
function message(e: unknown) {
  const detail = (e as { data?: { detail?: unknown } }).data?.detail;
  return typeof detail === 'string' ? detail : 'Der Vorgang konnte nicht abgeschlossen werden. Bitte neu laden und erneut prüfen.';
}
onMounted(async () => {
  dialog.value?.showModal();
  try {
    options.value = await $fetch<Options>(`${base}/cancel-options`);
    if (!options.value.cancel) error.value = 'Der Workflow kann von Ihnen derzeit nicht abgebrochen werden.';
  } catch (e) { error.value = message(e); }
  finally { loading.value = false; }
});
watch(mode, value => {
  confirmed.value = false;
  if (value === 'storno' && !draft.value) prepare();
});
onBeforeUnmount(() => { disposed = true; dialog.value?.close(); });
async function prepare() {
  if (!options.value?.cancel || preparing.value) return;
  preparing.value = true; error.value = '';
  try {
    const result = await $fetch<Draft>(`${base}/cancellation-draft`, { method: 'POST', retry: 0,
      body: { expected_invoice_version: options.value.invoice_version } });
    if (disposed) return;
    draft.value = result;
  } catch (e) { if (!disposed) error.value = message(e); }
  finally { preparing.value = false; }
}
function openPreview(dispatching: boolean) {
  if (!draft.value || busy.value) return;
  confirmDispatch.value = dispatching;
  previewOpen.value = true;
  error.value = '';
}
async function submit() {
  if (!options.value?.cancel || busy.value || !confirmed.value || !comment.value.trim() ||
      (mode.value === 'storno' && (!draft.value || !confirmDispatch.value))) return;
  busy.value = true; error.value = '';
  try {
    const d = draft.value;
    await $fetch(`${base}/cancel`, { method: 'POST', retry: 0, body: { comment: comment.value.trim(), confirmed: confirmed.value, ...(mode.value === 'storno' && d ? {
      expected_invoice_version: d.expected_invoice_version, send_cancellation: true,
      cancellation_number: d.cancellation_number, mail: { subject: d.subject, body: d.body, include_additional_file: d.attachment_options.include_additional_file },
    } : { expected_invoice_version: options.value.invoice_version, send_cancellation: false }) } });
    emit('cancelled');
  } catch (e) { error.value = message(e); }
  finally { busy.value = false; }
}
</script>
<style scoped>
.cancellation-dialog{width:min(760px,calc(100vw - 24px));max-height:calc(100dvh - 32px);overflow:auto;border:1px solid var(--line);border-radius:18px;background:var(--surface);color:var(--text);padding:28px}.cancellation-dialog::backdrop{background:#06132199;backdrop-filter:blur(5px)}.heading,.actions{display:flex;justify-content:space-between;align-items:center;gap:12px}.heading h2{font-size:22px}.cancellation-dialog p{margin:16px 0;overflow-wrap:anywhere}fieldset{border:0;padding:0;min-width:0}legend{font-weight:650;margin:12px 0}.choice{display:flex;align-items:flex-start;gap:12px;padding:14px 0;cursor:pointer}.choice input{margin-top:4px}.choice small{display:block;color:var(--muted);margin-top:5px}.form-field{display:grid;gap:8px;margin:18px 0}.form-field input,.form-field textarea{width:100%;min-width:0}.subtle{font-size:13px;line-height:1.6;color:var(--muted)}.document-summary{padding:16px;background:var(--surface-subtle);border-radius:10px;margin:16px 0}.document-summary p{margin-bottom:0}.actions{margin-top:24px}@media(max-width:520px){.cancellation-dialog{padding:20px}.actions{flex-direction:column-reverse}.actions button{width:100%}}
</style>
