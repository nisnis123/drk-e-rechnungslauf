<template>
  <div class="copy-value">
    <label :for="id">{{ label }}</label>
    <div class="copy-row" :class="{ multiline }">
      <textarea v-if="multiline" :id="id" ref="field" :value="value" readonly :rows="Math.min(14, value.split('\n').length + 1)" spellcheck="false" @focus="select" />
      <input v-else :id="id" ref="field" :value="value" readonly spellcheck="false" @focus="select">
      <button type="button" class="secondary-button" :aria-label="label + ' kopieren'" @click="copy">Kopieren</button>
    </div>
    <p class="copy-status" role="status">{{ status }}</p>
  </div>
</template>
<script setup lang="ts">
const props = defineProps<{ label: string; value: string; multiline?: boolean }>();
const id = useId();
const field = ref<HTMLInputElement | HTMLTextAreaElement | null>(null);
const status = ref('');
function select() { field.value?.select(); }
async function copy() {
  try { await navigator.clipboard.writeText(props.value); status.value = 'Kopiert.'; }
  catch { field.value?.focus(); select(); status.value = 'Bitte den markierten Text mit Strg+C bzw. ⌘C kopieren.'; }
}
watch(() => props.value, () => { status.value = ''; });
</script>
<style scoped>
.copy-value { min-width:0; margin:12px 0; }.copy-value>label { display:block; font-size:.88rem; font-weight:650; margin-bottom:6px; }
.copy-row { display:flex; gap:8px; align-items:start; min-width:0; }.copy-row input,.copy-row textarea { width:100%; min-width:0; font-size:.85rem; font-family:ui-monospace,monospace; font-weight:400; background:var(--surface-subtle); }
.copy-row textarea { line-height:1.6; resize:vertical; white-space:pre-wrap; overflow-wrap:anywhere; }.copy-row button { flex-shrink:0; }.copy-row.multiline { flex-direction:column; }
.copy-status { font-size:.82rem; color:var(--muted); min-height:1.3em; margin:3px 0 0; }
@media(max-width:550px) { .copy-row { flex-direction:column; } }
</style>
