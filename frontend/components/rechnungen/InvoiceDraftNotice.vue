<script setup lang="ts">
defineProps<{ restored: boolean; dirty: boolean; savingFile: boolean; error: string; disabled: boolean }>();
defineEmits<{ discard: [] }>();

const updateAvailable = ref(false);
useRuntimeHook('app:manifest:update', () => { updateAvailable.value = true; });
function refreshEditor() {
  window.location.reload();
}
</script>
<template>
  <div class="draft-notice">
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-else-if="dirty" role="status">{{ savingFile ? 'Rechnungsoriginal wird lokal gesichert …' : restored ? 'Lokaler Entwurf wiederhergestellt. Änderungen werden automatisch in diesem Browser gespeichert.' : 'Entwurf lokal in diesem Browser gespeichert.' }}</p>
    <p v-else>Ihre Eingaben werden automatisch als Entwurf in diesem Browser gespeichert.</p>
    <template v-if="updateAvailable && !error && !savingFile">
      <span role="status">Für das Rechnungsformular ist eine neue Version verfügbar.</span>
      <button type="button" class="secondary-button" :disabled="disabled" @click="refreshEditor">Neu laden</button>
    </template>
    <button v-if="dirty" type="button" class="secondary-button" :disabled="disabled || savingFile" @click="$emit('discard')">Entwurf verwerfen</button>
  </div>
</template>
<style scoped>
.draft-notice { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 16px; margin: 20px 0; border-radius: 10px; background: var(--surface-subtle); line-height: 1.6; }
.draft-notice p { flex: 1; min-width: 220px; margin: 0; }
</style>
