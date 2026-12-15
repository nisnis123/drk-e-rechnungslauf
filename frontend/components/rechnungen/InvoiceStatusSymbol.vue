<script setup lang="ts">
import { invoiceStatusGroups, type InvoiceStatusGroup } from '~/utils/invoiceStatus';
defineProps<{ group: InvoiceStatusGroup }>();
</script>

<template>
  <span class="status-symbol" :class="'status-' + group" aria-hidden="true">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path :d="invoiceStatusGroups[group].icon" /></svg>
  </span>
</template>

<style scoped>
.status-symbol{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;flex-shrink:0;border:1px solid var(--status-line);border-radius:50%;background:var(--status-bg);color:var(--status-ink)}
svg{width:17px;height:17px}
.status-draft,.status-closed,.status-unknown{--status-bg:var(--surface-subtle);--status-ink:var(--muted);--status-line:var(--field-border)}
.status-review{--status-bg:var(--warning-bg);--status-ink:var(--warning-text);--status-line:var(--warning-line)}
.status-ready{--status-bg:var(--info-bg);--status-ink:var(--info-text);--status-line:var(--info-line)}
.status-waiting{--status-bg:#f3edff;--status-ink:#6d3daf;--status-line:#b49bd6}
.status-paid{--status-bg:var(--success-bg);--status-ink:var(--success-text);--status-line:var(--success-line)}
.status-attention,.status-rejected{--status-bg:var(--danger-bg);--status-ink:var(--danger-text);--status-line:var(--danger-line)}
@media(prefers-color-scheme:dark){.status-waiting{--status-bg:#322446;--status-ink:#d9bbff;--status-line:#8d6eb5}}
@media(forced-colors:active){.status-symbol{border-color:CanvasText;color:CanvasText;background:Canvas}}
</style>
