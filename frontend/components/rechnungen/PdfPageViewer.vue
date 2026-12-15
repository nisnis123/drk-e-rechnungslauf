<template>
  <div class="preview-tools" :class="{ 'preview-tools-sticky': !inline }">
    <div class="page-controls" aria-label="PDF-Seiten" role="group">
      <button type="button" class="secondary-button icon-button" aria-label="Vorherige PDF-Seite" :disabled="page <= 1 || !pageCount" @click="changePage(-1)">‹</button>
      <span aria-live="polite">{{ pageCount ? `Seite ${page} von ${pageCount}` : 'PDF-Vorschau' }}</span>
      <button type="button" class="secondary-button icon-button" aria-label="Nächste PDF-Seite" :disabled="page >= pageCount" @click="changePage(1)">›</button>
    </div>
    <button type="button" class="secondary-button zoom-button" :aria-pressed="zoomed" :disabled="!pageCount" @click="zoomed = !zoomed">{{ zoomed ? 'An Breite anpassen' : 'Vergrößern' }}</button>
  </div>
  <div ref="pdfArea" class="pdf-area" :class="{ 'pdf-area-inline': inline }" :aria-busy="rendering">
    <p v-if="pdfError" class="notice" role="alert">Die PDF-Vorschau konnte nicht angezeigt werden. Das PDF steht zum Download bereit.</p>
    <p v-else-if="rendering && !pageCount" class="subtle" role="status">PDF-Vorschau wird geladen …</p>
    <canvas v-show="!pdfError && pageCount" ref="canvas" role="img" :aria-label="`PDF-Seite ${page} von ${pageCount}`" />
  </div>
</template>

<script setup lang="ts">
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from 'pdfjs-dist';

const props = defineProps<{ source: Blob | string; inline?: boolean }>();
const emit = defineEmits<{ rendering: [value: boolean]; pageChange: [] }>();
const pdfArea = ref<HTMLElement>();
const canvas = ref<HTMLCanvasElement>();
const page = ref(1), pageCount = ref(0), width = ref(0);
const zoomed = ref(false), rendering = ref(true), pdfError = ref(false);
let pdfDocument: PDFDocumentProxy | undefined;
let loading: PDFDocumentLoadingTask | undefined;
let currentRender: RenderTask | undefined;
let observer: ResizeObserver | undefined;
let request = 0;
let disposed = false;

async function renderPage() {
  const target = canvas.value;
  if (!pdfDocument || !target || width.value < 1) return;
  const id = ++request;
  currentRender?.cancel();
  rendering.value = true;
  pdfError.value = false;
  try {
    const source = await pdfDocument.getPage(page.value);
    if (disposed || id !== request) return;
    const original = source.getViewport({ scale: 1 });
    const displayWidth = Math.min(width.value, 780) * (zoomed.value ? 1.65 : 1);
    const scale = displayWidth / original.width;
    const displayHeight = original.height * scale;
    const density = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(8_000_000 / (displayWidth * displayHeight)));
    const viewport = source.getViewport({ scale: scale * density });
    target.width = Math.ceil(viewport.width);
    target.height = Math.ceil(viewport.height);
    target.style.width = `${displayWidth}px`;
    target.style.height = `${displayHeight}px`;
    currentRender = source.render({ canvas: target, viewport });
    await currentRender.promise;
  } catch {
    if (!disposed && id === request) pdfError.value = true;
  } finally {
    if (!disposed && id === request) rendering.value = false;
  }
}

function changePage(delta: number) {
  page.value += delta;
  if (pdfArea.value) {
    pdfArea.value.scrollLeft = 0;
    pdfArea.value.scrollTop = 0;
  }
  emit('pageChange');
}

watch(rendering, value => emit('rendering', value), { immediate: true });
watch([width, page, zoomed], renderPage);
onMounted(async () => {
  if (pdfArea.value) {
    observer = new ResizeObserver(entries => { width.value = Math.max(0, entries[0]!.contentRect.width); });
    observer.observe(pdfArea.value);
  }
  try {
    const [library, worker, blob] = await Promise.all([
      import('pdfjs-dist/legacy/build/pdf.mjs'),
      import('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'),
      typeof props.source === 'string' ? $fetch<Blob>(props.source, { responseType: 'blob' }) : props.source,
    ]);
    const bytes = await blob.arrayBuffer();
    if (disposed) return;
    library.GlobalWorkerOptions.workerSrc = worker.default;
    loading = library.getDocument({ data: new Uint8Array(bytes), useWasm: false, enableXfa: false });
    pdfDocument = await loading.promise;
    if (disposed) return;
    pageCount.value = pdfDocument.numPages;
    await renderPage();
  } catch {
    if (!disposed) { pdfError.value = true; rendering.value = false; }
  }
});
onBeforeUnmount(() => {
  disposed = true;
  observer?.disconnect();
  currentRender?.cancel();
  void loading?.destroy().catch(() => {});
});
</script>

<style scoped>
.preview-tools { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px 14px; padding:12px 20px; background:var(--surface); border-bottom:1px solid var(--line); }
.preview-tools-sticky { position:sticky; top:0; z-index:1; }
.page-controls { display:flex; align-items:center; gap:7px; white-space:nowrap; font-size:13px; font-variant-numeric:tabular-nums; }
.icon-button { width:44px; height:44px; padding:0; display:grid; place-items:center; flex-shrink:0; font-size:22px; }
.zoom-button { min-height:44px; }
.pdf-area { overflow:auto; background:var(--surface-subtle); padding:10px 12px; min-height:70px; }
.pdf-area-inline { max-height:clamp(320px,65vh,760px); }
.pdf-area canvas { display:block; max-width:none; margin-inline:auto; background:white; box-shadow:0 1px 5px #14213533; }
.pdf-area p { margin:8px 0; }
@media(max-width:600px) {
  .preview-tools { padding-inline:12px; }
  .pdf-area { padding-inline:6px; }
  .zoom-button { font-size:13px; padding:6px 9px; }
}
</style>
