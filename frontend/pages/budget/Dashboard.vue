<template>
  <div class="workspace-page">
    <WorkspacePageHeader compact-topic>
      <div><p class="page-eyebrow">Finanzen im Verein</p><h1 class="page-title">Budgetübersicht</h1></div>
      <template #description><p class="page-description">Zahlungen, offene Rechnungen und verfügbare Budgets nach Organisationseinheit.</p></template>
    </WorkspacePageHeader>
    <div class="surface-card p-4 sm:p-6 text-sm">
      <BudgetFilterBar
        :budgets="allBudgetsForFilterBar" :units="unitOptions"
        :selected-year="selectedYear" :selected-unit="selectedUnit" @change="onFilterChange" />
      <p v-if="error" role="alert" class="mb-4">{{ error }} <button type="button" class="secondary-button" @click="load">Erneut laden</button></p>
      <p v-if="loading" role="status" class="mb-4">Budgetübersicht wird geladen …</p>
      <template v-else-if="!error">
        <div class="mb-6">
          <BudgetSummaryCards :total-budget="summary.budget" :total-available="summary.remaining" :total-used="summary.budget - summary.remaining" :total-incoming="summary.paidIncome" :total-outstanding="summary.openIncome" :overdue-count="overdueCount" />
        </div>
        <p v-if="foreignInvoiceCount" class="mb-5 text-mittelgrau">{{ foreignInvoiceCount }} Rechnung(en) in Fremdwährung sind mangels EUR-Umrechnung nicht in den Zahlungssummen und offenen Beträgen enthalten.</p>
        <div class="mb-8">
          <BudgetHierarchyChart :groups="hierarchy.groups" :name="hierarchy.name" @select="onFilterChange({ year: selectedYear, unit: String($event) })" />
        </div>
        <h2 class="mb-3 font-semibold">Einzelne Budgets · {{ hierarchy.name }}</h2>
        <DashboardBudgetOverviewTable :budgets="hierarchy.budgets" />
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, computed, watch } from 'vue';
import BudgetFilterBar from '~/components/budget/BudgetFilterBar.vue';
import BudgetSummaryCards from '~/components/budget/BudgetSummaryCards.vue';
import BudgetHierarchyChart from '~/components/budget/BudgetHierarchyChart.vue';
import DashboardBudgetOverviewTable from '~/components/budget/DashboardBudgetOverviewTable.vue';
import type { Budget } from '~/components/budget/types';
import useDashboardService from '~/services/dashboardService';
import { useOrgUnitService, type OrgUnitTree } from '~/services/orgUnitService';
import { budgetOrgOptions, groupBudgetHierarchy, sumBudgetFigures } from '~/utils/budgetCharts';

const allBudgetsForFilterBar = ref<Budget[]>([]);
const budgets = ref<Budget[]>([]);
const tree = ref<OrgUnitTree[]>([]);
const route = useRoute();
const router = useRouter();
const currentYear = String(new Date().getFullYear());
const selectedYear = computed(() => {
  const year = route.query.year;
  if (year === 'all') return '';
  return typeof year === 'string' && /^(20\d{2}|2100)$/.test(year) ? year : currentYear;
});
const loading = ref(true);
const error = ref('');
let requestSequence = 0;
let metadataLoaded = false;
const { getDashboardBudgets } = useDashboardService();
const { getOrgUnitsTree } = useOrgUnitService();
const unitOptions = computed(() => budgetOrgOptions(tree.value));
const selectedUnit = computed(() => {
  const unit = route.query.unit;
  return typeof unit === 'string' && unitOptions.value.some(option => String(option.id) === unit) ? unit : '';
});
const hierarchy = computed(() => groupBudgetHierarchy(budgets.value, tree.value, selectedUnit.value ? Number(selectedUnit.value) : undefined));
const summary = computed(() => sumBudgetFigures(hierarchy.value.budgets));
const overdueCount = computed(() => hierarchy.value.budgets.filter(budget => (budget.remaining_amount || 0) < 0).length);
const foreignInvoiceCount = computed(() => hierarchy.value.budgets.reduce((sum, budget) => sum + (budget.unconverted_invoice_count || 0), 0));

function onFilterChange(filter: { year: string; unit: string }) {
  const query = { ...route.query };
  if (filter.unit) query.unit = filter.unit;
  else delete query.unit;
  if (filter.unit || filter.year !== currentYear) query.year = filter.year || 'all';
  else delete query.year;
  return router.replace({ query, hash: route.hash });
}
async function load() {
  const sequence = ++requestSequence;
  loading.value = true; error.value = '';
  try {
    // The server applies finance permissions and year overlap before aggregation.
    // One authorized budget set drives chart, summary and drill-down table.
    const [yearBudgets, metadata] = await Promise.all([
      getDashboardBudgets({ year: selectedYear.value ? Number(selectedYear.value) : undefined }),
      metadataLoaded ? null : Promise.all([getDashboardBudgets(), getOrgUnitsTree(true)]),
    ]);
    if (sequence !== requestSequence) return;
    budgets.value = yearBudgets;
    if (metadata) { allBudgetsForFilterBar.value = metadata[0]; tree.value = metadata[1]; metadataLoaded = true; }
  } catch {
    if (sequence !== requestSequence) return;
    budgets.value = [];
    error.value = 'Die Budgetübersicht konnte nicht geladen werden. Bitte versuchen Sie es erneut.';
  } finally { if (sequence === requestSequence) loading.value = false; }
}
watch(selectedYear, load);
onMounted(load);
onBeforeUnmount(() => { requestSequence++; });
</script>
