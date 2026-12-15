<template>
  <details class="setup-guide surface-card" :open="initialOpen">
    <summary>
      <span><strong>{{ title }}</strong><span class="guide-subtitle">{{ subtitle }}</span></span>
      <span class="guide-chevron" aria-hidden="true">⌄</span>
    </summary>
    <div class="guide-content"><slot /></div>
  </details>
</template>
<script setup lang="ts">
defineProps<{ title: string; subtitle: string; initialOpen?: boolean }>();
</script>
<style scoped>
.setup-guide { min-width:0; margin-bottom:22px; border-color:var(--line); }
summary { display:flex; align-items:center; justify-content:space-between; gap:16px; padding:20px 24px; cursor:pointer; list-style:none; color:var(--navy, var(--info-text)); }
summary::-webkit-details-marker { display:none; }summary:focus-visible { outline:3px solid var(--info-line); outline-offset:3px; border-radius:12px; }
summary>span:first-child { min-width:0; }summary strong { display:block; font-size:1.06rem; }
.guide-subtitle { display:block; margin-top:5px; font-size:.9rem; color:var(--muted); }.guide-chevron { font-size:1.5rem; flex-shrink:0; }
details[open] .guide-chevron { transform:rotate(180deg); }
.guide-content { padding:0 24px 24px; line-height:1.65; overflow-wrap:anywhere; min-width:0; }
.guide-content :deep(p) { margin:8px 0; }.guide-content :deep(h3) { margin:0 0 8px; font-size:1.04rem; }
.guide-content :deep(.guide-steps) { list-style:none; padding:0; margin:24px 0; counter-reset:setup-step; display:grid; gap:24px; }
.guide-content :deep(.guide-steps>li) { position:relative; padding-left:42px; min-width:0; counter-increment:setup-step; }
.guide-content :deep(.guide-steps>li::before) { content:counter(setup-step); position:absolute; left:0; top:0; display:grid; place-items:center; width:29px; height:29px; border-radius:50%; background:#073254; color:white; font-weight:700; font-size:.9rem; }
.guide-content :deep(.guide-note) { padding:14px 16px; background:var(--surface-subtle); border-left:3px solid var(--info-line); border-radius:6px; }
.guide-content :deep(.guide-warning) { padding:14px 16px; background:var(--surface-subtle); border-left:3px solid var(--warning-line); color:var(--warning-text); border-radius:6px; }
.guide-content :deep(.guide-fields) { display:grid; gap:14px; margin:16px 0; }
.guide-content :deep(.guide-table-wrap) { max-width:100%; overflow-x:auto; margin:12px 0; }
.guide-content :deep(table) { width:100%; border-collapse:collapse; font-size:.88rem; }
.guide-content :deep(th),.guide-content :deep(td) { text-align:left; padding:9px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
.guide-content :deep(th) { background:var(--surface-subtle); font-weight:650; }.guide-content :deep(code) { font-size:.88em; overflow-wrap:anywhere; }
.guide-content :deep(.guide-troubleshooting) { border-top:1px solid var(--line); margin-top:20px; padding-top:12px; }
.guide-content :deep(.guide-troubleshooting summary) { cursor:pointer; font-weight:650; padding:8px 0; }
.guide-content :deep(dl) { display:grid; gap:4px; }.guide-content :deep(dt) { font-weight:650; margin-top:10px; }.guide-content :deep(dd) { margin:0; }
.guide-content :deep(.guide-sources) { font-size:.82rem; color:var(--muted); margin-top:20px; }.guide-content :deep(a) { text-decoration:underline; text-underline-offset:3px; }
@media(max-width:600px) { summary { padding:18px; }.guide-content { padding:0 18px 18px; }.guide-content :deep(.guide-steps>li) { padding-left:0; padding-top:38px; } }
</style>
