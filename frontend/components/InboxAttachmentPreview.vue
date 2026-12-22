<template>
  <div class="file-preview">
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <template v-if="file.media_type === 'application/pdf'">
      <RechnungenOriginalPreview v-if="url" :url="url" :filename="file.filename" pdf />
      <p v-else-if="!error" role="status">PDF wird geladen …</p>
    </template>
    <RechnungenInvoiceDocumentPreview v-else :metadata="file.metadata" :report="file.validation_report" />
    <a v-if="!url" class="secondary-button" :href="path"><AppIcon name="download" />Original herunterladen</a>
  </div>
</template>
<script setup lang="ts">
import type { BundleOriginal } from '~/types/inboxBundle';
const props = defineProps<{ file: BundleOriginal }>();
const path = '/api/v1/inbox/documents/' + props.file.id + '/file';
const url = ref('');
const error = ref('');
const controller = new AbortController();
onMounted(async () => {
  if (props.file.media_type !== 'application/pdf') return;
  try {
    const blob = await $fetch<Blob>(path, { responseType: 'blob', signal: controller.signal });
    if (!controller.signal.aborted) url.value = URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }));
  } catch {
    if (!controller.signal.aborted) error.value = 'Die PDF-Vorschau konnte nicht geladen werden.';
  }
});
onBeforeUnmount(() => {
  controller.abort();
  if (url.value) URL.revokeObjectURL(url.value);
});
</script>
<style scoped>
.file-preview { display:grid; gap:12px; }
.file-preview :deep(object) { height:60dvh; min-height:240px; }
</style>
