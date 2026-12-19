<script setup lang="ts">
import { budgetEuro, type BudgetMonitoring } from '~/types/budgetMonitoring';
const boardName = useBoardName();
const props = defineProps<{ budgetId: number | null; amount: string | number; invoiceId?: string | null; currency?: string }>();
const api = useApi(), value = ref<BudgetMonitoring | null>(null), error = ref('');
let sequence = 0, timer: ReturnType<typeof setTimeout>;
watch(() => [props.budgetId, props.amount, props.invoiceId, props.currency], () => {
  clearTimeout(timer); const run = ++sequence; value.value = null; error.value = '';
  if (!props.budgetId || !Number.isFinite(Number(props.amount)) || Number(props.amount) < 0 || (props.currency && props.currency !== 'EUR')) return;
  timer = setTimeout(async () => {
    try {
      const result = await api.post<BudgetMonitoring>('/api/v1/budgets/monitoring/impact', { budget_id: props.budgetId, amount: props.amount, invoice_id: props.invoiceId || null });
      if (sequence === run) value.value = result;
    } catch { if (sequence === run) error.value = 'Budgetvorschau nicht verfügbar. Die verbindliche Prüfung erfolgt beim Speichern und Freigeben.'; }
  }, 250);
}, { immediate: true });
onBeforeUnmount(() => { clearTimeout(timer); sequence++; });
</script>
<template>
  <div v-if="value || error" class="impact-preview" :class="{ locked: value?.locked }" aria-live="polite">
    <p v-if="error">{{ error }}</p>
    <template v-if="value"><BudgetMonitoringBadge :value="value" /><p>{{ budgetEuro(value.used_amount) }} Belastung nach Erfassung<template v-if="value.zero_plan"> · absolute Sperrgrenze {{ budgetEuro(value.limit_eur) }}</template>.</p><p v-if="value.locked"><strong>Freigabe durch {{ boardName }} erforderlich.</strong> Die Rechnung kann erfasst werden. Bei Eintritt der Sperre werden Budgetverantwortung und {{ boardName }} informiert.</p><p v-if="!value.enabled">Von der Ampelüberwachung ausgenommen. Die üblichen Freigaben gelten weiterhin.</p></template>
  </div>
</template>
<style scoped>
.impact-preview{margin:14px 0;padding:15px 17px;background:var(--surface-subtle);border-radius:9px;font-size:12px;line-height:1.7}.locked{border-left:3px solid var(--danger-text)}p{margin:8px 0 0}
</style>
