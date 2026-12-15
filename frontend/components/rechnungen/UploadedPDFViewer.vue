<template>
  <div class="bg-white rounded-lg shadow-md">
    <div v-if="loading" class="pdf-state flex items-center justify-center bg-hellgrau" role="status">
      <div class="text-center">
        <div 
          class="animate-spin rounded-full h-12 w-12 border-b-2 border-drk_rot mx-auto mb-4"
        />
        <p class="text-dunkelgrau">PDF wird geladen...</p>
      </div>
    </div>

    <div v-else-if="error" class="pdf-state flex items-center justify-center bg-hellgrau" role="alert">
      <div class="text-center max-w-md">
        <!-- Icon für verschiedene Fehlertypen -->
        <div class="mb-4">
          <svg v-if="errorType === 'no-pdf'" class="h-16 w-16 text-mittelgrau mx-auto" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" />
          </svg>
          <svg v-else class="h-16 w-16 text-drk_rot mx-auto" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
        </div>
        
        <p class="text-dunkelgrau font-medium text-lg mb-2">{{ errorTitle }}</p>
        <p class="text-mittelgrau text-sm mb-4">{{ errorMessage }}</p>
        <!-- Hilfreiche Aktionen je nach Fehlertyp -->
        <div v-if="errorType === 'no-pdf'" class="space-y-2">
          <p class="text-sm text-mittelgrau">
            Verwenden Sie den Originaldownload, falls eine andere Dateiform gespeichert ist.
          </p>
        </div>
        <button 
          v-else 
          class="px-4 py-2 bg-drk_rot text-white rounded-md hover:bg-dunkelrot"
          @click="loadPDF"
        >
          Erneut versuchen
        </button>
      </div>
    </div>

    <div v-else-if="pdfBlob && pdfUrl" class="w-full">
      <div class="pdf-toolbar">
        <p v-if="plainPdf" class="pdf-note">Keine eRechnung · Aus diesem PDF können keine strukturierten Rechnungsdaten ausgelesen werden.</p>
        <a class="primary-button pdf-download" :href="pdfUrl" :download="`Rechnung_${invoiceNumber}.pdf`"><AppIcon name="download" />PDF herunterladen</a>
      </div>
      <!-- Safari blocks blob frames under the application's frame-ancestors policy. -->
      <RechnungenPdfPageViewer :source="pdfBlob" inline />
    </div>

    <div v-else class="pdf-state flex items-center justify-center bg-hellgrau">
      <p class="text-dunkelgrau">Keine PDF-Datei zum Anzeigen vorhanden</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, shallowRef, watch, onUnmounted } from 'vue';
import { useInvoiceService } from '~/services/invoiceService';

// Props
const props = defineProps({
  invoiceId: { type: String, required: false, default: undefined },
  invoiceNumber: { type: String, default: 'Dokument' },
  plainPdf: { type: Boolean, default: false },
});

// Emit events
defineEmits(['upload-pdf']);

const invoiceService = useInvoiceService();

// State
const loading = ref(true);
const error = ref<string | null>(null);
const errorType = ref<'no-pdf' | 'general' | null>(null);
const errorTitle = ref('');
const errorMessage = ref('');
const pdfUrl = ref<string | null>(null);
const pdfBlob = shallowRef<Blob | null>(null);

let request = 0;
function clearPdf() {
  if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value);
  pdfUrl.value = null;
  pdfBlob.value = null;
}

async function loadPDF() {
  const current = ++request;
  clearPdf();
  error.value = null;
  errorType.value = null;
  if (!props.invoiceId) {
    loading.value = false;
    return;
  }
  loading.value = true;
  try {
    const blob = await invoiceService.getInvoiceFile(props.invoiceId);
    if (current !== request) return;
    if (!blob.size) throw new Error('Die empfangene PDF-Datei ist leer.');
    pdfBlob.value = blob.type === 'application/pdf' ? blob : new Blob([blob], { type: 'application/pdf' });
    pdfUrl.value = URL.createObjectURL(pdfBlob.value);
  } catch (err) {
    if (current !== request) return;
    const missing = (err as { status?: number })?.status === 404 || (err instanceof Error && err.message.includes('404'));
    errorType.value = missing ? 'no-pdf' : 'general';
    errorTitle.value = missing ? 'Keine PDF-Vorschau verfügbar' : 'PDF konnte nicht geladen werden';
    errorMessage.value = missing ? 'Für diese Rechnung wurde keine PDF-Datei hochgeladen.'
      : err instanceof Error ? err.message : 'Ein unbekannter Fehler ist aufgetreten.';
    error.value = errorTitle.value;
  } finally {
    if (current === request) loading.value = false;
  }
}

watch(() => props.invoiceId, loadPDF, { immediate: true });
onUnmounted(() => {
  request++;
  clearPdf();
});
</script>
<style scoped>
.pdf-state { min-height:160px; padding:20px; }
.pdf-toolbar{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:12px 20px;padding:12px}.pdf-note{flex:1 1 260px;margin:0;font-size:12px;line-height:1.6;color:var(--muted)}.pdf-download{display:inline-flex;align-items:center;justify-content:center;gap:8px;margin-left:auto;flex-shrink:0;font-size:13px}.pdf-download svg{width:16px;height:16px;flex-shrink:0}
</style>
