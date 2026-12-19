<script setup lang="ts">
import type { BudgetNoticeItem } from '~/types/budgetMonitoring';
import type { Budget } from './types';
const boardName = useBoardName();
const props = defineProps<{ items: BudgetNoticeItem[] }>();
const budgets = computed<Budget[]>(() => props.items.map(item => ({
  id:item.id, budgetId:String(item.id), beschreibung:item.name, organisationseinheit:item.org_unit_name || '', archived:false,
  monitoring:item.monitoring, total_amount:Number(item.total_amount || 0), remaining_amount:Number(item.remaining_amount || 0),
  used_amount:Number(item.used_amount ?? item.monitoring.used_amount), outgoing_target:item.outgoing_target == null ? undefined : Number(item.outgoing_target),
  incoming_amount:Number(item.paid_income_total || 0), outstanding_income_amount:Number(item.open_income_total || 0),
})));
</script>
<template>
  <section v-if="items.length" class="surface-card monitoring-notices" aria-label="Budgethinweise">
    <div class="notice-heading"><AppIcon name="wallet" /><div><h2>Budgethinweise</h2><p>Warnungen und Sperren in Ihrem Zuständigkeitsbereich. Gesperrte Budgets benötigen eine zusätzliche Freigabe durch {{ boardName }} im Rechnungsprozess.</p></div></div>
    <BudgetOverviewRows :budgets="budgets" expanded-status />
  </section>
</template>
<style scoped>
.monitoring-notices{padding:20px 24px;min-width:0}.notice-heading{display:flex;gap:12px;align-items:start;margin-bottom:14px}.notice-heading>svg{width:23px;height:23px;color:var(--muted);flex-shrink:0}.notice-heading h2{font-size:21px;margin:0}.notice-heading p{font-size:12px;line-height:1.7;color:var(--muted);margin:7px 0 0}@media(max-width:650px){.monitoring-notices{padding:18px 16px}}
</style>
