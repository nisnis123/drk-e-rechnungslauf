<script setup lang="ts">
import { computed } from 'vue';
import { budgetPaymentProgress, chartMoney } from '~/utils/budgetCharts';
const props = defineProps<{ paidIncome: number; openIncome: number; paidExpense: number; openExpense: number; incomeTarget: number | null; budget: number }>();
const rows = computed(() => [
  { key: 'income', label: 'Einnahmen', planLabel: 'Einnahmenziel', planned: props.incomeTarget, paid: props.paidIncome, open: props.openIncome },
  { key: 'expense', label: 'Ausgaben', planLabel: 'Ausgabenbudget', planned: props.budget, paid: props.paidExpense, open: props.openExpense },
].map(row => ({ ...row, progress: budgetPaymentProgress(row.planned, row.paid, row.open) })));
</script>

<template>
  <div class="payment-bars">
    <div v-for="row in rows" :key="row.key" class="payment-row" :class="row.key">
      <div class="row-label">{{ row.label }}<small>{{ row.planLabel }}: {{ row.planned === null ? 'Nicht festgelegt' : chartMoney(row.planned) }}</small></div>
      <div class="bar-track" role="img" :aria-label="`${row.label}: ${chartMoney(row.paid)} bezahlt, ${chartMoney(row.open)} offen; ${row.planLabel}: ${row.planned === null ? 'nicht festgelegt' : chartMoney(row.planned)}`">
        <!-- Clip the segments without clipping the protruding plan marker. -->
        <span class="bar-segments">
          <span v-if="row.progress.paidPercent > 0" class="bar-paid" :style="{ width: `${row.progress.paidPercent}%` }" />
          <span v-if="row.progress.openPercent > 0" class="bar-open" :style="{ width: `${row.progress.openPercent}%` }" />
        </span>
        <span v-if="row.progress.markerPercent !== null" class="budget-marker" :style="{ left: `${row.progress.markerPercent}%` }" aria-hidden="true" />
      </div>
      <div class="row-value"><strong>{{ chartMoney(row.paid) }} <span>bezahlt</span></strong><small>+ {{ chartMoney(row.open) }} offen</small></div>
    </div>
  </div>
</template>

<style scoped>
.payment-bars{display:grid;gap:20px}.payment-row{--bar-color:var(--success-text);display:grid;grid-template-columns:190px minmax(0,1fr) 190px;gap:16px;align-items:center}.expense{--bar-color:var(--danger-text)}.row-label{font-size:14px;font-weight:600}.row-label small{display:block;margin-top:3px;font-size:12px;font-weight:400;color:var(--muted);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.bar-track{position:relative;display:flex;height:22px;border-radius:5px;background:var(--surface-subtle);box-shadow:inset 0 0 0 1px var(--line)}.bar-paid{background:var(--bar-color)}.bar-open{box-sizing:border-box;min-width:0;background:repeating-linear-gradient(135deg,transparent 0px,transparent 4px,var(--bar-color) 4px,var(--bar-color) 6px);border:1px solid var(--bar-color)}.bar-paid,.bar-open{height:100%;flex-shrink:0}.bar-paid{border-radius:0}.budget-marker{position:absolute;top:-5px;bottom:-5px;width:2px;background:var(--heading);transform:translateX(-1px)}.row-value{overflow-wrap:anywhere;text-align:right;font-variant-numeric:tabular-nums}.row-value strong{font-size:14px;display:block}.row-value strong span,.row-value small{font-size:12px;font-weight:400;color:var(--muted)}.row-value small{display:block;margin-top:3px}
@media(max-width:640px){.payment-row{grid-template-columns:auto minmax(0,1fr);gap:9px}.bar-track{grid-row:2;grid-column:1/-1}.row-value{grid-row:1;grid-column:2}.payment-bars{gap:24px}.row-value strong{font-size:13px}}
.bar-segments{position:absolute;inset:0;display:flex;overflow:hidden;border-radius:inherit}.bar-segments>:first-child{border-top-left-radius:5px;border-bottom-left-radius:5px}.bar-segments>:last-child{border-top-right-radius:5px;border-bottom-right-radius:5px}
</style>
