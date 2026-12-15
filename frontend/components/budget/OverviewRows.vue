<script setup lang="ts">
import { computed, ref } from 'vue';
import type { Budget } from './types';
import { budgetEuro } from '~/types/budgetMonitoring';
import { expensePlan, remainingBudget, sortBudgetRows, incomeAchievement, type BudgetSortKey, type SortDirection } from '~/utils/budgetTable';
const props = withDefaults(defineProps<{ budgets: Budget[]; expandedStatus?: boolean }>(), { expandedStatus: false });
const sortKey = ref<BudgetSortKey>('status'), direction = ref<SortDirection>('asc');
const rows = computed(() => sortBudgetRows(props.budgets, sortKey.value, direction.value));
const columns: { key: BudgetSortKey; label: string; numeric?: boolean }[] = [
  { key:'status',label:'Status' }, { key:'unit',label:'Organisationseinheit' }, { key:'description',label:'Beschreibung' },
  { key:'planned',label:'Budget',numeric:true }, { key:'used',label:'Verwendet',numeric:true }, { key:'remaining',label:'Verfügbar',numeric:true },
  { key:'incomeTarget',label:'Geplante Einnahmen',numeric:true }, { key:'income',label:'Einnahmen (ausstehend)',numeric:true },
];
function sort(key: BudgetSortKey) { direction.value = sortKey.value === key && direction.value === 'asc' ? 'desc' : 'asc'; sortKey.value = key; }
function mobileSort(event: Event) { sort((event.target as HTMLSelectElement).value as BudgetSortKey); }
const achievement = (budget: Budget) => incomeAchievement(Number(budget.incoming_amount || 0), budget.outgoing_target);
function incomeDescription(budget: Budget) {
  const percent = budget.outgoing_target != null && budget.outgoing_target > 0 ? new Intl.NumberFormat('de-DE',{maximumFractionDigits:1}).format(Number(budget.incoming_amount || 0) / budget.outgoing_target * 100) + ' % des Einnahmenziels bezahlt.' : 'Kein positives Einnahmenziel festgelegt.';
  return percent + ' In Klammern: noch ausstehende Einnahmen.';
}
defineExpose({ rows });
</script>
<template>
  <div class="budget-rows" :class="{ 'expanded-status': expandedStatus }">
    <div class="mobile-sort"><label>Sortieren nach<select :value="sortKey" @change="mobileSort"><option v-for="column in columns" :key="column.key" :value="column.key">{{ column.label }}</option></select></label><button type="button" class="secondary-button" :aria-label="direction === 'asc' ? 'Absteigend sortieren' : 'Aufsteigend sortieren'" @click="direction = direction === 'asc' ? 'desc' : 'asc'">{{ direction === 'asc' ? '↑' : '↓' }}</button></div>
    <div class="desktop-table">
      <table><caption class="sr-only">Budgets, Belastung und Einnahmen. Spaltenüberschriften ändern die Sortierung.</caption>
        <thead><tr><th v-for="column in columns" :key="column.key" scope="col" :class="[{ numeric: column.numeric }, column.key + '-column']" :aria-sort="sortKey === column.key ? direction === 'asc' ? 'ascending' : 'descending' : 'none'">
          <button type="button" @click="sort(column.key)">{{ column.label }}<span class="sort-direction" aria-hidden="true">{{ sortKey === column.key ? direction === 'asc' ? '↑' : '↓' : '↕' }}</span></button>
        </th></tr></thead>
        <tbody><tr v-for="budget in rows" :key="budget.id" :data-budget-id="budget.id">
          <td class="status-column"><template v-if="budget.monitoring"><BudgetMonitoringBadge v-if="expandedStatus" :value="budget.monitoring" /><BudgetStatusDot v-else :value="budget.monitoring" /></template><span v-else>–</span></td>
          <td class="unit-column">{{ budget.organisationseinheit }}</td>
          <td class="description-column"><NuxtLink :to="'/budget/buchungen?budget=' + budget.id">{{ budget.beschreibung }}</NuxtLink></td>
          <td class="numeric">{{ budgetEuro(expensePlan(budget)) }}</td>
          <td class="numeric">{{ budgetEuro(budget.used_amount || 0) }}</td>
          <td class="numeric" :class="{ overspent: remainingBudget(budget) < 0, exempt: budget.monitoring?.state === 'purple' }">{{ budgetEuro(remainingBudget(budget)) }}</td>
          <td class="numeric">{{ budget.outgoing_target == null ? 'Nicht festgelegt' : budgetEuro(budget.outgoing_target) }}</td>
          <td class="numeric income-value" :title="incomeDescription(budget)"><span class="income-paid" :data-achievement="achievement(budget)"><AppIcon v-if="achievement(budget) === 'met'" name="check" />{{ budgetEuro(budget.incoming_amount || 0) }}</span><span class="open-income">({{ budgetEuro(budget.outstanding_income_amount || 0) }})</span><small v-if="budget.unconverted_income_count">+ {{ budget.unconverted_income_count }} in Fremdwährung</small></td>
        </tr><tr v-if="!rows.length"><td :colspan="columns.length" class="empty">Keine Budgets gefunden.</td></tr></tbody>
      </table>
    </div>
    <div class="mobile-rows">
      <article v-for="budget in rows" :key="budget.id" class="mobile-budget" :data-budget-id="budget.id">
        <div class="mobile-heading"><BudgetStatusDot v-if="budget.monitoring && !expandedStatus" :value="budget.monitoring" /><div><NuxtLink :to="'/budget/buchungen?budget=' + budget.id">{{ budget.beschreibung }}</NuxtLink><small>{{ budget.organisationseinheit }}</small></div></div>
        <div v-if="budget.monitoring" class="mobile-status"><span>Status:</span><BudgetMonitoringBadge :value="budget.monitoring" /></div>
        <dl>
          <div><dt>Budget</dt><dd>{{ budgetEuro(expensePlan(budget)) }}</dd></div>
          <div><dt>Verwendet</dt><dd>{{ budgetEuro(budget.used_amount || 0) }}</dd></div>
          <div><dt>Verfügbar</dt><dd :class="{ overspent: remainingBudget(budget) < 0, exempt: budget.monitoring?.state === 'purple' }">{{ budgetEuro(remainingBudget(budget)) }}</dd></div>
          <div><dt>Geplante Einnahmen</dt><dd>{{ budget.outgoing_target == null ? 'Nicht festgelegt' : budgetEuro(budget.outgoing_target) }}</dd></div>
          <div class="mobile-income"><dt>Einnahmen (ausstehend)</dt><dd :title="incomeDescription(budget)"><span class="income-paid" :data-achievement="achievement(budget)"><AppIcon v-if="achievement(budget) === 'met'" name="check" />{{ budgetEuro(budget.incoming_amount || 0) }}</span> <span class="open-income">({{ budgetEuro(budget.outstanding_income_amount || 0) }})</span></dd></div>
        </dl>
      </article><p v-if="!rows.length" class="empty">Keine Budgets gefunden.</p>
    </div>
  </div>
</template>
<style scoped>
.budget-rows{container:budget-rows/inline-size;min-width:0}.desktop-table{max-width:100%;overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:12px;line-height:1.5}th,td{padding:9px 10px;text-align:left;vertical-align:middle;border-bottom:1px solid var(--line)}thead{background:var(--surface-subtle);color:var(--muted)}th{padding:0 10px;font-weight:600}th button{display:inline-flex;gap:7px;align-items:center;justify-content:inherit;width:100%;min-height:38px;padding:8px 0;border:0;background:transparent;color:inherit;text-align:inherit;font:inherit}.sort-direction{font-size:12px;min-width:10px;flex-shrink:0;opacity:.7}.numeric{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.numeric button{justify-content:flex-end}.status-column{width:48px}.description-column{min-width:150px}.description-column a,.mobile-heading a{color:var(--text);text-decoration:underline;text-underline-offset:3px}.unit-column{min-width:110px}.expanded-status .status-column{width:238px;min-width:238px}.expanded-status .status-column :deep(.budget-status){width:100%;box-sizing:border-box}.overspent{color:var(--danger-text);font-weight:600}.exempt{color:var(--budget-purple-text)}.income-value{min-width:170px}.income-paid{display:inline-flex;align-items:center;gap:4px;font-variant-numeric:tabular-nums}.income-paid svg{width:14px;height:14px;flex-shrink:0}.income-paid[data-achievement=progress]{color:light-dark(#357b4a,#94d7ab);font-weight:600}.income-paid[data-achievement=met]{color:light-dark(#14532d,#c2efd1);font-weight:700}.open-income{color:var(--muted);margin-left:6px}.income-value small{display:block;color:var(--muted);font-size:11px}.empty{text-align:center;color:var(--muted);padding:24px 12px}.mobile-rows,.mobile-sort{display:none}
@container budget-rows (max-width:850px){.desktop-table{display:none}.mobile-sort{display:flex;gap:10px;align-items:flex-end;justify-content:flex-end;padding-bottom:10px}.mobile-sort label{display:flex;align-items:center;gap:8px;font-size:11px;color:var(--muted);min-width:0}.mobile-sort select{width:min(210px,100%);min-width:0;padding:7px 9px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:var(--text);font:inherit;min-height:36px}.mobile-sort button{min-height:36px;padding:6px 11px}.mobile-rows{display:block}.mobile-budget{padding:12px 0;border-top:1px solid var(--line);min-width:0}.mobile-heading{display:flex;gap:9px;align-items:center;font-size:13px;line-height:1.45}.mobile-heading>div{min-width:0;overflow-wrap:anywhere}.mobile-heading small{display:block;font-size:11px;color:var(--muted);margin-top:3px}.mobile-status{display:flex;gap:9px;align-items:center;margin:9px 0;font-size:11px;color:var(--muted)}.mobile-status :deep(.budget-status){font-size:11px;padding:3px 7px}.expanded-status .mobile-status :deep(.budget-status){width:238px;max-width:100%;box-sizing:border-box}.mobile-budget dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 12px;margin:10px 0 0}.mobile-budget dl>div{min-width:0}.mobile-budget dt{font-size:11px;color:var(--muted);line-height:1.4}.mobile-budget dd{font-size:12px;font-weight:500;font-variant-numeric:tabular-nums;margin:3px 0 0;overflow-wrap:anywhere}.mobile-income{grid-column:span 2}.open-income{display:inline-block;margin-left:4px}.income-paid,.open-income{white-space:nowrap}}
th.numeric{white-space:normal}.unit-column{min-width:90px}.description-column{min-width:110px}.income-value{min-width:125px}.expanded-status table{font-size:11px}.expanded-status th,.expanded-status td{padding-left:7px;padding-right:7px}.expanded-status .status-column{width:216px;min-width:216px}.expanded-status .status-column :deep(.budget-status){font-size:11px}
@container budget-rows (max-width:300px){.mobile-budget dl{grid-template-columns:repeat(2,minmax(0,1fr))}.mobile-sort label{flex:1}.mobile-sort select{max-width:175px}.mobile-income{grid-column:1/-1}.expanded-status .mobile-status{align-items:flex-start;flex-direction:column;gap:5px}}
</style>
