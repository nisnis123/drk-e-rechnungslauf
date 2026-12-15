<template>
  <div class="loading-feedback" role="status" aria-live="polite" aria-atomic="true">
    <span class="loading-spinner" aria-hidden="true" />
    <div class="loading-copy"><strong>{{ label }}</strong><p v-if="detail">{{ detail }}</p></div>
    <span class="loading-track" aria-hidden="true"><span /></span>
  </div>
</template>
<script setup lang="ts">
defineProps<{ label: string; detail?: string }>();
</script>
<style scoped>
.loading-feedback { position: relative; display: flex; align-items: center; gap: 14px; padding: 18px 20px 22px; overflow: hidden; border: 1px solid var(--accent-line); border-radius: 12px; background: var(--surface); color: var(--text); }
.loading-copy { min-width: 0; }.loading-copy strong { display: block; font-size: .95rem; }.loading-copy p { margin: 5px 0 0; color: var(--muted); font-size: .85rem; line-height: 1.5; }
.loading-spinner { flex: 0 0 24px; height: 24px; border: 3px solid var(--line); border-top-color: var(--accent); border-radius: 50%; animation: loading-spin .85s linear infinite; }
.loading-track { position: absolute; height: 3px; bottom: 0; left: 0; right: 0; background: var(--surface-subtle); }.loading-track span { display: block; width: 35%; height: 100%; background: var(--accent); animation: loading-slide 1.8s ease-in-out infinite; }
@keyframes loading-spin { to { transform: rotate(360deg); } }@keyframes loading-slide { from { transform: translateX(-100%); } to { transform: translateX(390%); } }
@media (prefers-reduced-motion: reduce) { .loading-spinner, .loading-track span { animation: none; }.loading-track span { width: 100%; opacity: .6; } }
</style>
