<script setup lang="ts">
import type { BudgetApproval } from '~/utils/budgetDistribution';
import type { InvoiceCorrections } from '~/types/invoiceCorrection';
import { invoiceMoney } from '~/utils/invoiceDisplay';
const props = defineProps<{ approvals: BudgetApproval[]; currency: string; adjustments?: InvoiceCorrections['budget_adjustments'] }>();
const adjustmentsByBudget = computed(() => Object.fromEntries((props.adjustments || []).map(row => [row.budget_id, row])));
</script>
<template>
  <section class="allocation-summary" aria-label="Budgetverteilung und Teilfreigaben">
    <h3>Budgetverteilung</h3>
    <p class="subtle">Die Freigabe gilt für alle zuständigen Budgets. Die Freigabeschwellen richten sich nach dem gesamten Rechnungsbetrag.</p>
    <ul><li v-for="row in approvals" :key="row.budget_id"><div><strong>{{ row.budget_name }}</strong><span class="subtle">B{{ row.budget_id }}</span></div><span class="allocation-amount">{{ invoiceMoney(adjustmentsByBudget[row.budget_id]?.gross ?? row.amount, currency) }}<small v-if="adjustmentsByBudget[row.budget_id]" class="subtle">−{{ invoiceMoney(adjustmentsByBudget[row.budget_id]?.reduction, currency) }} Korrektur</small></span><span :class="row.approved_by ? 'approved' : 'pending'">{{ row.approved_by ? 'Budget freigegeben' : 'Budgetfreigabe offen' }}</span><span v-if="row.lead_approved_by" class="approved">Leitung freigegeben</span></li></ul>
  </section>
</template>
<style scoped>
.allocation-amount small{display:block}
.allocation-summary{margin-top:20px;padding-top:16px;border-top:1px solid var(--line)}.allocation-summary h3{font-size:15px;margin:0 0 8px}.allocation-summary ul{list-style:none;padding:0;margin:12px 0}.allocation-summary li{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:12px 0;border-bottom:1px solid var(--line);font-size:12px}.allocation-summary li>div{display:grid;gap:4px;flex:1;min-width:130px}.allocation-amount{font-variant-numeric:tabular-nums}.approved{color:var(--success-text)}.pending{color:var(--muted)}
</style>
