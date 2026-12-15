<script setup lang="ts">
import BudgetPaymentBars from './BudgetPaymentBars.vue';
import BudgetChartLegend from './BudgetChartLegend.vue';
import { chartMoney, type BudgetGroup } from '~/utils/budgetCharts';
defineProps<{ groups: BudgetGroup[]; name: string }>();
defineEmits<{ select: [id: number] }>();
</script>

<template>
  <section class="hierarchy-chart" aria-labelledby="hierarchy-title">
    <header><p class="eyebrow">{{ name }}</p><h2 id="hierarchy-title">Bereiche vergleichen</h2><p>Je direkter Untereinheit werden alle Budgets ihres Teilbaums zusammengefasst. Jeder Balken zeigt den Fortschritt gegenüber dem eigenen Einnahmenziel oder Ausgabenbudget im gewählten Zeitraum.</p></header>
    <BudgetChartLegend marker />
    <p v-if="!groups.length" class="empty">Für diese Organisationseinheit und diesen Zeitraum sind keine Budgets vorhanden.</p>
    <article v-for="group in groups" :key="`${group.id}-${group.direct}`" class="area-row" :class="{ direct: group.direct }">
      <div class="area-heading">
        <div><h3><template v-if="group.direct">{{ group.name }} <span>(direkt zugeordnete Budgets)</span></template><button v-else type="button" :aria-label="`${group.name}: Untereinheiten anzeigen`" @click="$emit('select', group.id)">{{ group.name }} <span aria-hidden="true">→</span></button></h3><p>{{ group.count }} {{ group.count === 1 ? 'Budget' : 'Budgets' }}{{ group.direct ? '' : ' · einschließlich aller Untereinheiten' }}</p></div>
        <div class="area-saldo" :class="{ negative: group.paidIncome < group.paidExpense }"><span>Zahlungssaldo</span><strong>{{ chartMoney(group.paidIncome - group.paidExpense) }}</strong></div>
      </div>
      <BudgetPaymentBars :paid-income="group.paidIncome" :open-income="group.openIncome" :paid-expense="group.paidExpense" :open-expense="group.openExpense" :income-target="group.incomeTarget" :budget="group.budget" />
      <p class="remaining" :class="{ negative: group.remaining < 0 }">{{ chartMoney(Math.abs(group.remaining)) }} {{ group.remaining < 0 ? 'Ausgabenbudget überzogen' : 'Ausgabenbudget verfügbar' }} <span>· nach bezahlten und reservierten Ausgaben</span></p>
    </article>
    <p class="chart-note">Bezahlte Beträge enthalten Rechnungen und weitere Buchungen abzüglich Stornos. Offene Rechnungen sind schraffiert und zählen nicht zum Zahlungssaldo. 100 % entsprechen dem jeweiligen Plan. Übersteigen bezahlte und offene Beträge den Plan, markiert die senkrechte Linie die ursprüngliche Plangrenze. Fehlt bei einem zusammengefassten Budget das Einnahmenziel, wird kein prozentualer Einnahmenfortschritt berechnet. Der verfügbare Betrag berücksichtigt die Budgetreservierungen.</p>
  </section>
</template>

<style scoped>
.hierarchy-chart{display:grid;gap:22px;min-width:0}header h2{font-size:22px;font-weight:650;color:var(--heading)}header p{font-size:13px;color:var(--muted);line-height:1.6;margin-top:5px}header .eyebrow{font-size:12px;margin:0 0 4px}.area-row{padding:22px;border:1px solid var(--line);border-radius:12px;display:grid;gap:22px}.area-row.direct{border-style:dashed}.area-heading{display:flex;gap:16px;justify-content:space-between;align-items:start}.area-heading h3{font-size:16px;font-weight:650;color:var(--heading)}.area-heading h3 span{font-weight:400}.area-heading h3 button{text-align:left;text-decoration:underline;text-underline-offset:4px;border-radius:3px}.area-heading h3 button:hover{color:var(--info-text)}.area-heading p{font-size:12px;color:var(--muted);margin-top:4px}.area-saldo{text-align:right;flex-shrink:0}.area-saldo span{font-size:12px;color:var(--muted);display:block}.area-saldo strong{font-size:19px;color:var(--success-text);font-variant-numeric:tabular-nums}.area-saldo.negative strong,.remaining.negative{color:var(--danger-text)}.remaining{font-size:12px}.remaining span,.chart-note,.empty{color:var(--muted)}.chart-note{font-size:12px;line-height:1.6}.empty{padding:24px 0}
@media(max-width:640px){.area-row{padding:16px;gap:18px}.area-heading{flex-direction:column;gap:12px}.area-saldo{text-align:left}.area-saldo span{display:inline;margin-right:8px}.area-saldo strong{font-size:16px}.remaining span{display:block;margin-top:4px}}
</style>
