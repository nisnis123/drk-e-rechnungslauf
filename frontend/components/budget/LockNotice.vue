<script setup lang="ts">
import { budgetMeasure, type BudgetMonitoring } from '~/types/budgetMonitoring';
const boardName = useBoardName();
defineProps<{ name: string; value: BudgetMonitoring }>();
</script>
<template>
  <section class="budget-lock-notice" role="alert" aria-label="Budget gesperrt">
    <AppIcon name="lock" /><div><h2>Budget gesperrt</h2><p><strong>{{ name }}</strong> · {{ budgetMeasure(value) }} Belastung</p><p>Die Sperrgrenze wurde erreicht. Weitere Ausgaben benötigen eine ausdrückliche Freigabe durch {{ boardName }} im Rechnungsprozess. Die Sperre bleibt bis zur Anpassung des Budgets oder der Budgetregeln bestehen.</p></div>
  </section>
</template>
<style scoped>
.budget-lock-notice{display:flex;gap:16px;align-items:flex-start;padding:22px 24px;border:2px solid var(--danger-text);border-left-width:6px;border-radius:12px;background:var(--danger-bg);color:var(--danger-text)}.budget-lock-notice>svg{width:27px;height:27px;flex-shrink:0;margin-top:2px}.budget-lock-notice h2{font-size:22px;font-weight:700;color:inherit;margin:0 0 8px}.budget-lock-notice p{font-size:13px;line-height:1.7;margin:6px 0 0}@media(max-width:500px){.budget-lock-notice{padding:18px 14px;gap:12px}.budget-lock-notice h2{font-size:20px}.budget-lock-notice p{font-size:12px}}
</style>
