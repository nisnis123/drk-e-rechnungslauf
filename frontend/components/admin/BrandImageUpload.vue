<template>
  <form class="surface-card image-settings" @submit.prevent="upload">
    <h2 class="section-title">{{ title }}</h2>
    <div v-if="kind !== 'background'" class="logo-example" :class="kind"><img v-if="imageUrl" :src="imageUrl" :alt="title" ><span v-else>Noch kein eigenes Logo</span></div>
    <p class="subtle">{{ kind === 'background' ? 'Querformat mit ruhiger Bildmitte empfohlen.' : 'PNG oder WebP mit transparentem Hintergrund empfohlen.' }} Hochgeladene Bilder sind auf der Anmeldeseite öffentlich sichtbar.</p>
    <label class="form-field">{{ kind === 'background' ? 'Hintergrundbild' : 'Logo' }} auswählen<input ref="input" type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy || disabled" :aria-describedby="hintId" @change="select" ></label>
    <p :id="hintId" class="subtle">JPEG, PNG oder WebP · Original bis 32 MiB und 64 Megapixel. Automatisch verkleinert auf {{ kind === 'background' ? 'maximal 2560 Pixel Kantenlänge, 3,7 Megapixel und 1 MiB' : 'maximal 1024 × 512 Pixel und 512 KiB' }}. Seitenverhältnis bleibt erhalten; Metadaten werden entfernt.</p>
    <p v-if="file" class="subtle">Ausgewählt: {{ file.name }} · {{ size(file.size) }}. Die optimierte Vorschau erscheint nach „Bild übernehmen“.</p>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="report" class="optimization-result" role="status">{{ report }}</p>
    <div class="actions"><button type="submit" class="primary-button" :disabled="busy || disabled || !file">{{ busy ? 'Bild wird verarbeitet …' : 'Bild übernehmen' }}</button><button v-if="file" type="button" class="secondary-button" :disabled="busy" @click="clear">Auswahl verwerfen</button><button v-if="custom" type="button" class="secondary-button" :disabled="busy || disabled" @click="reset">{{ kind === 'background' ? 'Standard wiederherstellen' : 'Eigenes Logo entfernen' }}</button></div>
  </form>
</template>
<script setup lang="ts">
import { FetchError } from 'ofetch';
import type { BrandingSettings } from '~/composables/useBranding';
const props = defineProps<{ title: string; kind: 'background' | 'light' | 'dark'; revision: number; imageUrl?: string | null; custom: boolean; disabled?: boolean }>();
const emit = defineEmits<{ changed: [value: BrandingSettings]; busy: [value: boolean] }>();
const file = ref<File | null>(null); const input = ref<HTMLInputElement>(); const busy = ref(false); const error = ref(''); const report = ref(''); const hintId = useId();
const path = computed(() => '/api/v1/admin/branding/' + (props.kind === 'background' ? 'background' : 'logo/' + props.kind));
const size = (bytes: number) => bytes >= 1024 * 1024 ? (bytes / 1024 / 1024).toLocaleString('de-DE', { maximumFractionDigits: 2 }) + ' MiB' : Math.ceil(bytes / 1024) + ' KiB';
function clear() { file.value = null; if (input.value) input.value.value = ''; }
function select(event: Event) {
  error.value = ''; report.value = '';
  const selected = (event.target as HTMLInputElement).files?.[0]; clear();
  if (!selected) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(selected.type)) { error.value = 'Bitte JPEG, PNG oder WebP auswählen.'; return; }
  if (selected.size > 32 * 1024 * 1024) { error.value = 'Dieses Original ist größer als 32 MiB. Bitte zunächst eine kleinere Exportdatei auswählen.'; return; }
  file.value = selected;
}
async function perform(work: () => Promise<BrandingSettings>) {
  if (busy.value || props.disabled) return;
  busy.value = true; emit('busy', true); error.value = ''; report.value = '';
  try {
    const result = await work(); emit('changed', result); clear();
    const info = result.processed_image;
    report.value = info ? `${info.resized ? 'Automatisch verkleinert' : 'Bild übernommen'}: ${info.original_width} × ${info.original_height} → ${info.width} × ${info.height} Pixel; ${size(info.input_bytes)} → ${size(info.output_bytes)}. Metadaten entfernt.` : 'Das eigene Bild wurde entfernt.';
  } catch (cause: unknown) { error.value = cause instanceof FetchError && typeof cause.data?.detail === 'string' ? cause.data.detail : 'Das Bild konnte nicht gespeichert werden. Bitte erneut versuchen.'; }
  finally { busy.value = false; emit('busy', false); }
}
function upload() {
  if (!file.value) return;
  const data = new FormData(); data.append('file', file.value);
  return perform(() => $fetch<BrandingSettings>(path.value, { method: 'POST', query: { revision: props.revision }, body: data }));
}
function reset() { return perform(() => $fetch<BrandingSettings>(path.value, { method: 'DELETE', query: { revision: props.revision } })); }
</script>
<style scoped>
.image-settings { padding:24px; display:flex; flex-direction:column; align-items:flex-start; gap:16px; min-width:0; }.image-settings .form-field { width:100%; }.image-settings .subtle { overflow-wrap:anywhere; max-width:100%; }.actions { display:flex; flex-wrap:wrap; gap:10px; }.logo-example { min-height:110px; width:100%; border-radius:10px; display:grid; place-items:center; padding:20px; border:1px solid var(--line); }.logo-example.light { background:#fff; color:#25303b; }.logo-example.dark { background:#182231; color:#e4eaf3; }.logo-example img { max-height:90px; max-width:100%; object-fit:contain; }.optimization-result { padding:12px; border-radius:8px; background:var(--success-bg); color:var(--success-text); font-size:13px; line-height:1.6; overflow-wrap:anywhere; }
@media(max-width:600px) { .image-settings { padding:18px; }.actions { width:100%; }.actions>button { flex:1 1 100%; } }
</style>
