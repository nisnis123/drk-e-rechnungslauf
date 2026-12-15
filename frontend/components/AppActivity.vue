<template>
  <div v-if="visible && current" class="app-activity">
    <LoadingState :label="current.label" :detail="slow ? 'Die Verarbeitung läuft noch. Bitte warten Sie auf die Bestätigung.' : undefined" />
  </div>
</template>
<script setup lang="ts">
const { current } = useActivity();
const visible = ref(false);
const slow = ref(false);
let reveal: ReturnType<typeof setTimeout> | undefined;
let waiting: ReturnType<typeof setTimeout> | undefined;
watch(() => current.value?.id, () => {
  clearTimeout(reveal); clearTimeout(waiting);
  slow.value = false;
  if (!current.value) { visible.value = false; return; }
  if (current.value.kind !== 'read') visible.value = true;
  else if (!visible.value) reveal = setTimeout(() => { visible.value = true; }, 200);
  waiting = setTimeout(() => { slow.value = true; }, Math.max(0, 10000 - (Date.now() - current.value.startedAt)));
}, { immediate: true });
onBeforeUnmount(() => { clearTimeout(reveal); clearTimeout(waiting); });
</script>
<style scoped>
.app-activity { position: fixed; z-index: 1000; bottom: max(22px, env(safe-area-inset-bottom)); right: 24px; width: min(440px, calc(100vw - 32px)); pointer-events: none; filter: drop-shadow(0 8px 24px #0002); }
@media (max-width: 640px) { .app-activity { right: 16px; bottom: max(16px, env(safe-area-inset-bottom)); } }
</style>
