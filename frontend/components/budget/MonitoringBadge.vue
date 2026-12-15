<script setup lang="ts">
import { budgetMeasure, budgetStatusText, type BudgetMonitoring } from '~/types/budgetMonitoring';
defineProps<{ value: BudgetMonitoring }>();
</script>
<template>
  <span class="budget-status" :data-state="value.state">
    <AppIcon v-if="value.locked" name="lock" /><span v-else class="status-dot" aria-hidden="true" />
    {{ budgetStatusText(value) }}<template v-if="!['archived', 'exempt', 'disabled'].includes(value.state)"> · {{ budgetMeasure(value) }}</template>
  </span>
</template>
<style scoped>
.budget-status{display:inline-flex;gap:6px;align-items:center;border-radius:6px;padding:5px 8px;background:var(--surface-subtle);color:var(--muted);font-size:12px;font-weight:600;line-height:1.5;max-width:100%}.budget-status svg{height:14px;width:14px;flex-shrink:0}.status-dot{width:7px;height:7px;background:currentColor;border-radius:50%;flex-shrink:0}.budget-status[data-state=green]{color:var(--success-text);background:var(--success-bg)}.budget-status[data-state=yellow]{color:var(--warning-text);background:var(--warning-bg)}.budget-status[data-state=orange]{color:var(--budget-orange-text);background:var(--budget-orange-bg)}.budget-status[data-state=red]{color:var(--danger-text);background:var(--danger-bg)}.budget-status[data-state=purple]{color:var(--budget-purple-text);background:var(--budget-purple-bg)}
</style>
