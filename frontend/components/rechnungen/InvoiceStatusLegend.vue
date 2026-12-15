<script setup lang="ts">
import { invoiceStatusGroups, invoiceStatusLegend } from '~/utils/invoiceStatus';
import InvoiceStatusSymbol from './InvoiceStatusSymbol.vue';
defineProps<{ direction: 'incoming' | 'outgoing' }>();
</script>

<template>
  <aside class="status-legend" aria-label="Legende der Rechnungsstatus">
    <ul><li v-for="group in invoiceStatusLegend(direction)" :key="group"><InvoiceStatusSymbol :group="group" /><span>{{ invoiceStatusGroups[group].label }}</span></li></ul>
  </aside>
</template>

<style scoped>
.status-legend{margin:20px 0;color:var(--muted);font-size:12px;line-height:1.5}
ul{display:flex;flex-wrap:wrap;gap:8px 20px;list-style:none;padding:0;margin:0}
li{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}
:deep(.status-symbol){width:22px;height:22px}
:deep(svg){width:13px;height:13px}
@media(max-width:480px){ul{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px 12px}li{white-space:normal;min-width:0}}
</style>
