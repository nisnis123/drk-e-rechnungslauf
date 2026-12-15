<script setup lang="ts">
import type { Invoice } from '~/services/invoiceService';
import InvoiceCharts from './InvoiceCharts.vue';
const props = defineProps<{ invoices: Invoice[]; outgoing: boolean }>();
defineEmits<{ close: [] }>();
const currencies = computed(() => [...new Set(props.invoices.map(invoice => invoice.currency || 'EUR'))].sort());
const currency = ref(currencies.value.includes('EUR') ? 'EUR' : currencies.value[0] || 'EUR');
const shownInvoices = computed(() => props.invoices.filter(invoice => (invoice.currency || 'EUR') === currency.value)
  .map(invoice => invoice.current_amounts ? { ...invoice, amount: invoice.current_amounts.gross } : invoice));
const closeButton = ref<HTMLButtonElement | null>(null);
onMounted(() => closeButton.value?.focus());
</script>

<template>
  <div class="charts-overlay" @click.self="$emit('close')" @keydown.esc="$emit('close')">
    <section class="charts-dialog surface-card" role="dialog" aria-modal="true" aria-labelledby="invoice-charts-title">
      <header><div><h2 id="invoice-charts-title">{{ outgoing ? 'Ausgangsrechnungen' : 'Eingangsrechnungen' }} – Charts</h2><p class="subtle">Auswertung der geladenen Rechnungen im gewählten Status und Suchfilter.</p></div><button ref="closeButton" class="icon-button" type="button" aria-label="Charts schließen" @click="$emit('close')"><AppIcon name="close" /></button></header>
      <label v-if="currencies.length > 1" class="currency-choice">Währung <select v-model="currency"><option v-for="value in currencies" :key="value" :value="value">{{ value }}</option></select></label>
      <InvoiceCharts :invoices="shownInvoices" :currency="currency" />
    </section>
  </div>
</template>

<style scoped>
.charts-overlay{position:fixed;inset:0;z-index:60;padding:20px;background:rgb(0 0 0/.6);display:flex;align-items:center;justify-content:center}.charts-dialog{width:100%;max-width:1400px;max-height:92vh;overflow:auto;padding:24px}.charts-dialog>header{display:flex;gap:16px;align-items:start;justify-content:space-between}.charts-dialog h2{margin:0;font-size:22px}.charts-dialog header p{margin:8px 0 0;font-size:13px}.currency-choice{display:flex;align-items:center;gap:12px;margin-top:16px}.currency-choice select{padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--text)}
@media(max-width:600px){.charts-overlay{padding:8px}.charts-dialog{padding:16px}}
</style>
