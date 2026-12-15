<script setup lang="ts">
import type { Budget } from './types';
import { exportBudgetsToCSV, prepareDashboardBudgetsForExport } from './utils';
const props = defineProps<{ budgets: Budget[] }>();
const search = ref(''), table = ref<{ rows: Budget[] } | null>(null);
const filteredBudgets = computed(() => props.budgets.filter(b =>
  (b.organisationseinheit + ' ' + b.beschreibung).toLocaleLowerCase('de').includes(search.value.toLocaleLowerCase('de'))));
function exportToCSV() {
  exportBudgetsToCSV(prepareDashboardBudgetsForExport(table.value?.rows || filteredBudgets.value), {
    headers: ['Status', 'Organisationseinheit', 'Beschreibung', 'Budget (EUR)', 'Verwendet (EUR)', 'Verfügbar (EUR)',
      'Geplante Einnahmen (EUR)', 'Einnahmen bezahlt (EUR)', 'Einnahmen ausstehend (EUR)',
      'Anzahl ausstehender Rechnungen (EUR)', 'Ausgangsrechnungen in Fremdwährung (nicht eingerechnet)'],
    filename: 'dashboard_budgets_export', dateFormat: true,
  });
}
</script>
<template>
  <div>
    <div class="table-tools"><SearchInput v-model="search" placeholder="Organisationseinheit oder Beschreibung suchen" :options="budgets.flatMap(b => [b.organisationseinheit, b.beschreibung])" /><button type="button" class="secondary-button" @click="exportToCSV"><AppIcon name="download" />Exportieren</button></div>
    <BudgetOverviewRows ref="table" :budgets="filteredBudgets" />
    <p class="table-note">Verfügbar = Budget − Verwendet. Einnahmen werden separat ausgewiesen; Beträge in Klammern sind noch ausstehend.</p>
  </div>
</template>
<style scoped>
.table-tools{display:flex;align-items:center;gap:12px;margin-bottom:14px}.table-tools>:first-child{flex:1;min-width:0}.table-tools button{display:flex;align-items:center;gap:7px;font-size:12px}.table-tools svg{width:15px;height:15px}.table-note{font-size:11px;color:var(--muted);margin:12px 0 0;line-height:1.7}@media(max-width:500px){.table-tools{gap:8px}.table-tools button{padding:8px;font-size:11px}}
</style>
