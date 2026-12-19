<script setup lang="ts">
import type { BudgetMonitoring } from '~/types/budgetMonitoring';
const boardName = useBoardName();
const props = withDefaults(defineProps<{
  modelValue: number | null;
  label?: string;
  required?: boolean;
  disabled?: boolean;
  income?: boolean;
  showRemaining?: boolean;
  targets?: { id: number; name: string; organization: string }[];
}>(), { label: 'Budget', targets: undefined });
const budgetQuery = { page_size: 25, is_archived: false, is_active: true };
const euro = new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' });
const emit = defineEmits<{ 'update:modelValue': [value: number | null] }>();
const api = useApi();
const monitoring = ref<BudgetMonitoring | null>(null);
let sequence = 0;
watch([() => props.modelValue, () => props.income, () => props.targets], async ([value, income]) => {
  const run = ++sequence; monitoring.value = null;
  // Routing directories grant access to names only, never to balances or monitoring.
  if (!value || income || props.targets) return;
  try { const budget = await api.get<{ monitoring: BudgetMonitoring }>('/api/v1/budgets/' + value); if (run === sequence) monitoring.value = budget.monitoring; }
  catch { /* The enclosing form reports access and validation failures. */ }
}, { immediate: true });
</script>
<template>
  <div class="budget-choice">
    <AutocompleteChoice
      :model-value="modelValue" :label="label" :required="required" :disabled="disabled" kind="budget"
      :options="targets" :endpoint="targets ? undefined : '/api/v1/budgets/'"
      :resolve-url="targets ? undefined : '/api/v1/budgets'" :query="targets ? undefined : budgetQuery"
      placeholder="Budgetname, B-Nummer oder Organisation …" @update:model-value="emit('update:modelValue', $event)">
      <template #option="{ item }">
        <span class="budget-option">
          <span>{{ item.name }}</span>
          <small>B{{ item.id }}<template v-if="item.organization || item.org_unit_name"> · {{ item.organization || item.org_unit_name }}</template></small>
          <small v-if="showRemaining && item.remaining_amount != null">Verfügbar {{ euro.format(Number(item.remaining_amount)) }}</small>
        </span>
        <BudgetMonitoringBadge v-if="!income && item.monitoring" :value="item.monitoring as BudgetMonitoring" />
      </template>
    </AutocompleteChoice>
    <BudgetMonitoringBadge v-if="monitoring" :value="monitoring" />
    <p v-if="monitoring?.state === 'provisional'">Vorläufiger Haushalt · jede Eingangsrechnung braucht eine Freigabe durch {{ boardName }}.</p>
    <p v-else-if="monitoring?.locked">Budget gesperrt · zusätzliche Freigabe durch {{ boardName }} erforderlich.</p>
  </div>
</template>
<style scoped>
.budget-choice { min-width:0; display:grid; gap:8px; }
.budget-option { display:grid; gap:3px; line-height:1.35; }
.budget-option small { color:var(--muted); font-size:12px; }
.budget-choice p { font-size:12px; color:var(--danger-text); margin:0; }
.budget-choice :deep(.suggestions .budget-status) { margin-top:5px; }
</style>
