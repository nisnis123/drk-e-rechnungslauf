<script setup lang="ts">
import { useInvoiceService, type InvoiceOverview } from '~/services/invoiceService';
import { invoiceTotals } from '~/utils/invoiceDisplay';
import HelpHint from '~/components/HelpHint.vue';
const props = defineProps<{ outgoing: boolean }>();
const service = useInvoiceService();
const overview = ref<InvoiceOverview | null>(null);
const error = ref(false);
const totals = (items: Array<{ currency: string; amount: string }>) => invoiceTotals(items.length ? items : [{ currency: 'EUR', amount: '0.00' }]);
async function load() {
  error.value = false;
  try { overview.value = await service.getOverview(props.outgoing); }
  catch { error.value = true; }
}
onMounted(load);
</script>

<template>
  <section class="invoice-overview" aria-label="Kurzübersicht Rechnungen">
    <p v-if="error" role="status">Die Kurzübersicht konnte nicht geladen werden. <button type="button" class="text-button" @click="load">Erneut laden</button></p>
    <dl v-else-if="overview">
      <div><dt>Gesamt {{ outgoing ? 'Ausgangsrechnungen' : 'Eingangsrechnungen' }}</dt><dd>{{ overview.total }}</dd></div>
      <div><dt>Offene Rechnungen</dt><dd>{{ totals(overview.open_amounts) }}</dd></div>
      <div><dt>Aktionen erforderlich</dt><dd>{{ overview.actions_required }}</dd></div>
      <div :class="{ 'other-direction': !outgoing }"><dt class="annual-label"><span>Einnahmen dieses Jahr</span><HelpHint label="Einnahmen dieses Jahr" :text="`Jahressummen ${overview.year} nach Rechnungsdatum, abzüglich Teilgutschriften und einschließlich offener Rechnungen.`" /></dt><dd>{{ totals(overview.annual_income) }}</dd></div>
      <div :class="{ 'other-direction': outgoing }"><dt class="annual-label"><span>Ausgaben dieses Jahr</span><HelpHint label="Ausgaben dieses Jahr" :text="`Jahressummen ${overview.year} nach Rechnungsdatum, abzüglich Teilgutschriften und einschließlich offener Rechnungen.`" /></dt><dd>{{ totals(overview.annual_expenses) }}</dd></div>
    </dl>
    <p v-else class="subtle" role="status">Kurzübersicht wird geladen …</p>
  </section>
</template>

<style scoped>
.invoice-overview{margin:24px 0}.invoice-overview dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:0}
.invoice-overview dl>div{padding:16px;background:var(--surface);border:1px solid var(--line);border-radius:10px;min-width:0}
.invoice-overview dt{font-size:13px;font-weight:600;margin-bottom:8px}.invoice-overview dd{font-size:22px;font-weight:700;color:var(--accent-text);margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.annual-label{display:flex;align-items:center;justify-content:space-between;gap:6px}
@media(min-width:768px) and (max-width:1279px){.invoice-overview .other-direction{display:none}}
@media(min-width:1280px){.invoice-overview dl{grid-template-columns:repeat(5,minmax(0,1fr))}}
@media(max-width:767px){.invoice-overview{display:none}}
</style>
