<script setup lang="ts">
import { computed } from 'vue';
import BudgetPlanPanel from './BudgetPlanPanel.vue';
import { chartMoney, type BudgetDetailFigures } from '~/utils/budgetCharts';

const props = defineProps<{ figures: BudgetDetailFigures; name: string }>();
const saldo = computed(() => props.figures.paidIncome - props.figures.paidExpense);
const plannedSaldo = computed(() => props.figures.incomeTarget === null ? null : props.figures.incomeTarget - props.figures.budget);
const used = computed(() => props.figures.budget - props.figures.remaining);
</script>

<template>
  <section class="surface-card cashflow-chart" aria-labelledby="cashflow-title">
    <header><div><p class="eyebrow">{{ name }}</p><h2 id="cashflow-title">Zahlungen &amp; Budget</h2><p class="chart-subtitle">Geplante, bezahlte und noch offene Beträge im Vergleich</p></div><span class="currency-label">Beträge in EUR</span></header>
    <div class="plan-columns">
      <BudgetPlanPanel kind="income" :planned="figures.incomeTarget" :paid="figures.paidIncome" :open="figures.openIncome" />
      <BudgetPlanPanel kind="expense" :planned="figures.budget" :paid="figures.paidExpense" :open="figures.openExpense" />
    </div>
    <p class="target-legend"><span aria-hidden="true" />Planziel (100 %) · Bei Überschreitung ist der Balken voll; der Strich markiert weiterhin das ursprüngliche Ziel.</p>
    <div class="balance-summary">
      <div><span>Geplanter Saldo</span><strong>{{ plannedSaldo === null ? 'Nicht festgelegt' : chartMoney(plannedSaldo) }}</strong><small>Geplante Einnahmen minus geplante Ausgaben</small></div>
      <div class="saldo" :class="{ negative: saldo < 0 }"><span>Tatsächlicher Zahlungssaldo</span><strong>{{ chartMoney(saldo) }}</strong><small>Bezahlte Einnahmen minus bezahlte Ausgaben</small></div>
      <div :class="{ negative: figures.remaining < 0 }"><span>{{ figures.remaining < 0 ? 'Warnung: Ausgabenbudget überzogen' : 'Verfügbares Ausgabenbudget' }}</span><strong>{{ chartMoney(Math.abs(figures.remaining)) }}</strong><small>{{ chartMoney(used) }} belegt · bezahlt und reserviert</small></div>
    </div>
    <p class="chart-note">Volle Flächen zeigen bezahlte Beträge, schraffierte Flächen offene Rechnungen. Prozentwerte und Zahlungssaldo berücksichtigen nur tatsächliche Zahlungen. Der Zahlungssaldo ist kein Kontostand. Einnahmen erhöhen das genehmigte Ausgabenbudget nicht automatisch.</p>
  </section>
</template>

<style scoped>
.cashflow-chart{display:grid;gap:24px;padding:28px;min-width:0}header{display:flex;justify-content:space-between;gap:16px;align-items:start}h2{font-size:22px;font-weight:650;color:var(--heading)}.eyebrow,.currency-label{font-size:12px;color:var(--muted)}.eyebrow{margin-bottom:4px}.currency-label{white-space:nowrap}.chart-subtitle{font-size:13px;color:var(--muted);margin-top:6px}.plan-columns{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.target-legend{display:flex;align-items:start;gap:9px;color:var(--muted);font-size:12px;line-height:1.5}.target-legend>span{display:block;flex-shrink:0;width:2px;height:15px;background:var(--heading);margin-top:2px}.balance-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px;border-top:1px solid var(--line);padding-top:24px}.balance-summary>div{display:grid;align-content:start;gap:7px}.balance-summary span{font-size:12px;color:var(--muted)}.balance-summary strong{font-size:22px;letter-spacing:-.025em;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.balance-summary small{font-size:11px;line-height:1.5;color:var(--muted)}.saldo strong{color:var(--success-text)}.negative strong,.negative.saldo strong,.negative>span{color:var(--danger-text)}.chart-note{font-size:12px;line-height:1.6;color:var(--muted)}
@media(max-width:800px){.plan-columns{grid-template-columns:1fr}.balance-summary{grid-template-columns:1fr;gap:20px}}
@media(max-width:480px){.cashflow-chart{padding:18px;gap:22px}header{flex-direction:column;gap:8px}.balance-summary strong{font-size:21px}}
</style>
