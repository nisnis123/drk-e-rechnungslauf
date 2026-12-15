<template>
  <details ref="disclosure" class="document-preview" @toggle="toggled">
    <summary>Rechnungsvorschau · Positionen und Details</summary>
    <div class="preview-content">
      <p v-if="loading" role="status">Rechnungsangaben werden geladen …</p>
      <div v-else-if="error" class="error-box" role="alert"><p>{{ error }}</p><button class="secondary-button" @click="load">Erneut laden</button></div>
      <template v-else-if="data">
        <InvoiceDocumentPreview v-if="hasMetadata" :metadata="metadata" :report="data.validation_report" />
        <p v-else class="notice">Für dieses Dokument sind keine strukturierten Rechnungsangaben gespeichert. {{ data.media_type === 'application/pdf' ? 'Die Positionen können Sie im PDF-Original ansehen.' : 'Beim Bearbeiten kann die Dokumentprüfung erneut ausgeführt werden.' }}</p>
        <details v-if="data.media_type === 'application/pdf'" class="pdf" @toggle="pdfToggled">
          <summary>PDF-Original im Browser ansehen</summary>
          <p v-if="pdfLoading" role="status">PDF wird geladen …</p>
          <p v-if="pdfError" class="error-box" role="alert">{{ pdfError }} <button class="secondary-button" @click="loadPdf">Erneut laden</button></p>
          <RechnungenOriginalPreview v-if="pdfUrl" :url="pdfUrl" :filename="data.filename" :pdf="true" />
        </details>
      </template>
    </div>
  </details>
</template>
<script setup lang="ts">
import InvoiceDocumentPreview from './rechnungen/InvoiceDocumentPreview.vue';
import type { InboxMetadata } from '~/utils/inboxPreview';
import type { DocumentValidationReport } from '~/types/documentValidation';
const props = defineProps<{ documentId: string; version: number }>();
interface Details { filename: string; media_type: string; metadata: InboxMetadata; validation_report?: DocumentValidationReport }
const data = ref<Details | null>(null);
const loading = ref(false); const error = ref(''); const disclosure = ref<HTMLDetailsElement>();
const pdfUrl = ref(''); const pdfLoading = ref(false); const pdfError = ref('');
const metadata = computed(() => data.value?.metadata || {});
const hasMetadata = computed(() => Object.values(metadata.value).some(value => Array.isArray(value) ? value.length > 0 : value != null && value !== ''));
let generation = 0;
function message(e: unknown) { const detail = (e as { data?: { detail?: unknown } }).data?.detail; return typeof detail === 'string' ? detail : 'Die Vorschau konnte nicht geladen werden. Bitte erneut versuchen.'; }
async function load() {
  const ticket = generation;
  loading.value = true; error.value = '';
  try {
    const result = await $fetch<Details>('/api/v1/inbox/documents/' + props.documentId + '/details', { query: { version: props.version } });
    if (ticket === generation) data.value = result;
  } catch (e) { if (ticket === generation) error.value = message(e); }
  finally { if (ticket === generation) loading.value = false; }
}
function toggled(event: Event) { if ((event.target as HTMLDetailsElement).open && !data.value && !loading.value) load(); }
function pdfToggled(event: Event) { if ((event.target as HTMLDetailsElement).open && !pdfUrl.value && !pdfLoading.value) loadPdf(); }
async function loadPdf() {
  const ticket = generation;
  pdfLoading.value = true; pdfError.value = '';
  try {
    const file = await $fetch<Blob>('/api/v1/inbox/documents/' + props.documentId + '/file', { responseType: 'blob' });
    if (ticket === generation) pdfUrl.value = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }));
  } catch (e) { if (ticket === generation) pdfError.value = message(e); }
  finally { if (ticket === generation) pdfLoading.value = false; }
}
function clear() { generation++; if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value); pdfUrl.value = ''; data.value = null; error.value = ''; loading.value = false; pdfLoading.value = false; pdfError.value = ''; }
watch(() => [props.documentId, props.version], () => { clear(); if (disclosure.value?.open) load(); });
onBeforeUnmount(clear);
</script>
<style scoped>
.document-preview { margin-top: 18px; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
summary { cursor: pointer; padding: 16px; font-weight: 650; background: var(--surface-subtle); }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: -3px; }
.preview-content { padding: 18px; min-width: 0; overflow-wrap: anywhere; }
.preview-content > p, .preview-content > div, .preview-content > dl, .preview-content > details { margin-bottom: 18px; }
.pdf > p { margin-top: 16px; }
.notice { padding: 14px; border-radius: 8px; background: var(--surface-subtle); }
@media(max-width:640px) { .preview-content { padding: 14px; } }
</style>
