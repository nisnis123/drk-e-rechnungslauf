<template>
  <Teleport to="body">
    <dialog ref="dialog" class="invoice-preview-dialog" :aria-labelledby="titleId" @cancel.prevent="!busy && emit('close')">
      <div class="preview-layout">
        <header class="preview-heading">
          <div><h2 :id="titleId">{{ title }}</h2><slot name="subtitle" /></div>
          <button type="button" class="secondary-button icon-button" aria-label="Vorschau schließen" :disabled="busy" @click="emit('close')"><AppIcon name="close" /></button>
        </header>
        <div ref="scrollArea" class="preview-scroll">
          <RechnungenPdfPageViewer
            :key="pdfUrl" :source="pdf ?? pdfUrl"
            @rendering="rendering = $event" @page-change="scrollToTop" />
          <div class="preview-details">
            <div class="document-actions">
              <a class="secondary-button" :href="pdfUrl" :download="pdfName || ''">PDF herunterladen</a>
              <a v-if="xmlUrl" class="secondary-button" :href="xmlUrl" :download="xmlName || ''">XML herunterladen</a>
            </div>
            <slot />
          </div>
        </div>
        <footer class="preview-actions">
          <button type="button" class="secondary-button" :disabled="busy" @click="emit('close')">{{ closeLabel || 'Zurück zum Formular' }}</button>
          <slot name="actions" :loading="rendering" />
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>

<script setup lang="ts">
defineProps<{ title: string; pdf?: Blob; pdfUrl: string; pdfName?: string; xmlUrl?: string; xmlName?: string; busy?: boolean; closeLabel?: string }>();
const emit = defineEmits<{ close: [] }>();
const titleId = useId();
const dialog = ref<HTMLDialogElement>();
const scrollArea = ref<HTMLElement>();
const rendering = ref(true);
function scrollToTop() {
  if (scrollArea.value) scrollArea.value.scrollTop = 0;
}
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());
</script>

<style scoped>
.invoice-preview-dialog{width:min(920px,calc(100vw - 32px));height:min(900px,calc(100dvh - 32px));max-width:none;max-height:none;overflow:hidden;padding:0;border:1px solid var(--line);border-radius:16px;background:var(--surface);color:var(--text)}.invoice-preview-dialog::backdrop{background:#0b1528aa}
.preview-layout{height:100%;display:grid;grid-template-rows:auto minmax(0,1fr) auto;min-width:0}.preview-heading,.preview-actions{display:flex;justify-content:space-between;align-items:center;gap:8px 14px;padding:12px 20px}.preview-heading{border-bottom:1px solid var(--line)}.preview-heading h2{font-size:clamp(17px,3vw,23px);line-height:1.25;margin:0;overflow-wrap:anywhere}.preview-heading :deep(p){margin:4px 0 0}.preview-scroll{overflow:auto;overscroll-behavior:contain}.icon-button{width:44px;height:44px;padding:0;display:grid;place-items:center;flex-shrink:0;font-size:22px}.icon-button svg{width:18px;height:18px}
.preview-details{padding:18px 20px;display:grid;gap:14px}.document-actions,.preview-actions{display:flex;gap:8px;flex-wrap:wrap}.preview-actions{justify-content:flex-end;border-top:1px solid var(--line);padding-bottom:max(12px,env(safe-area-inset-bottom))}
@media(max-width:600px){.invoice-preview-dialog{margin:0;width:100%;height:100dvh;border:0;border-radius:0}.preview-heading{padding: max(10px,env(safe-area-inset-top)) 12px 10px}.preview-actions,.preview-details{padding-inline:12px}.preview-actions>*{flex:1 1 auto}.preview-actions :deep(button){min-height:44px;white-space:normal}}
</style>
