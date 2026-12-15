<template>
  <nav v-if="pages > 1" class="queue-pagination" :aria-label="label">
    <button class="secondary-button" :disabled="disabled || page <= 1" @click="$emit('change', page - 1)"><AppIcon name="arrow" class="back" /> Zurück</button>
    <span aria-live="polite">Seite {{ page }} von {{ pages }}</span>
    <button class="secondary-button" :disabled="disabled || page >= pages" @click="$emit('change', page + 1)">Weiter <AppIcon name="arrow" /></button>
  </nav>
</template>
<script setup lang="ts">
defineProps<{ page: number; pages: number; label: string; disabled?: boolean }>();
defineEmits<{ change: [page: number] }>();
</script>
<style scoped>
.queue-pagination{display:flex;align-items:center;justify-content:space-between;gap:12px;border-top:1px solid var(--line);padding:16px 0 0;font-size:11px;color:var(--muted)}.back{transform:rotate(180deg)}button:disabled{opacity:.45}@media(max-width:420px){.queue-pagination{gap:6px}.queue-pagination button{padding:8px;font-size:11px}.queue-pagination svg{display:none}}
</style>
