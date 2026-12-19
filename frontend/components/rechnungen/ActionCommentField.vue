<script setup lang="ts">
const comment = defineModel<string>({ default: '' });
defineProps<{ disabled?: boolean; hideLabel?: boolean; required?: boolean }>();
</script>
<template>
  <label class="action-comment-field">
    <template v-if="!hideLabel">Kommentar {{ required ? '(erforderlich)' : '(optional)' }}</template>
    <textarea v-model="comment" rows="3" maxlength="2000" :disabled="disabled" :aria-label="hideLabel ? 'Interner Kommentar (optional)' : undefined" :required="required" :placeholder="required ? 'Prüfung begründen …' : 'Optionalen Kommentar ergänzen …'" />
  </label>
</template>
<style scoped>
.action-comment-field{display:grid;gap:8px;margin:16px 0 0;font-size:12px;font-weight:600;color:var(--text);min-width:0}.action-comment-field textarea{width:100%;min-width:0;box-sizing:border-box;resize:vertical;padding:10px 12px;border:1px solid var(--field-border);border-radius:8px;background:var(--surface);color:var(--text);font:inherit;font-weight:400;line-height:1.6}
@media(pointer:coarse){.action-comment-field textarea{font-size:16px}}
</style>
