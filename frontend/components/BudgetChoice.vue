<script setup lang="ts">
import type { BudgetMonitoring } from '~/types/budgetMonitoring';
const props = withDefaults(defineProps<{ modelValue: number | null; label?: string; required?: boolean; income?: boolean }>(), { label: 'Budget', required: false, income: false });
const emit = defineEmits<{ 'update:modelValue': [value: number | null] }>();
const api = useApi();
const monitoring = ref<BudgetMonitoring | null>(null);
let sequence = 0;
watch([() => props.modelValue, () => props.income], async ([value, income]) => {
  const run = ++sequence; monitoring.value = null;
  if (!value || income) return;
  try { const budget = await api.get<{ monitoring: BudgetMonitoring }>('/api/v1/budgets/' + value); if (run === sequence) monitoring.value = budget.monitoring; }
  catch { /* The enclosing form reports access and validation failures. */ }
}, { immediate: true });
</script>
<template><div class="budget-choice"><AutocompleteChoice :model-value="modelValue" :label="label" :required="required" endpoint="/api/v1/budgets/" resolve-url="/api/v1/budgets" :query="{ page_size: 25, is_archived: false, is_active: true }" placeholder="Budgetnamen eingeben …" @update:model-value="emit('update:modelValue', $event)"><template #option="{ item }"><span>{{ item.name }}</span><BudgetMonitoringBadge v-if="!income && item.monitoring" :value="item.monitoring as BudgetMonitoring" /></template></AutocompleteChoice><BudgetMonitoringBadge v-if="monitoring" :value="monitoring" /><p v-if="monitoring?.state === 'provisional'">Vorläufiger Haushalt · jede Eingangsrechnung braucht eine Vorstandsfreigabe.</p><p v-else-if="monitoring?.locked">Budget gesperrt · zusätzliche Vorstandfreigabe erforderlich.</p></div></template>
<style scoped>.budget-choice{display:grid;gap:8px}.budget-choice p{font-size:12px;color:var(--danger-text);margin:0}.budget-choice :deep(.suggestions .budget-status){margin-top:5px}</style>
