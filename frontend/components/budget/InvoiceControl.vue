<script setup lang="ts">
import { budgetEuro, type InvoiceBudgetControl } from '~/types/budgetMonitoring';
const boardName = useBoardName();
const props = defineProps<{ invoiceId: string; control: InvoiceBudgetControl; duplicateBlocked?: boolean }>();
const emit = defineEmits<{ updated: [] }>();
const api = useApi(), error = ref(''), reason = ref(''), busy = ref(false);
const canApprove = computed(() => props.control.ready && props.control.rows.some(row => row.required && row.can_approve));
async function decide(approve: boolean) {
  if ((approve && props.duplicateBlocked) || !canApprove.value || busy.value || reason.value.trim().length < 3) return;
  busy.value = true; error.value = '';
  try {
    await api.post('/api/v1/invoices/' + props.invoiceId + '/budget-control/' + (approve ? 'approve' : 'reject'), { expected_invoice_version: props.control.invoice_version, reason: reason.value.trim() });
    reason.value = ''; emit('updated');
  } catch (e) { error.value = (e as { message?: string }).message || 'Die Entscheidung konnte nicht gespeichert werden. Bitte die Rechnung neu laden.'; }
  finally { busy.value = false; }
}
</script>
<template>
  <div class="budget-process-decision" aria-label="Zusatzentscheidung bei Budgetsperre">
    <p class="exception-heading"><AppIcon name="lock" /><strong>{{ control.rows.some(row => row.provisional) ? 'Freigabe durch '+boardName+' bei vorläufiger Haushaltsführung' : 'Budget wegen Überschreitung gesperrt.' }}</strong></p>
    <div v-for="row in control.rows" :key="row.budget_id" class="decision-budget">
      <strong>{{ row.budget_name }} · {{ budgetEuro(row.amount) }}</strong><BudgetMonitoringBadge :value="row.monitoring" />
      <p><template v-if="row.provisional">Bei vorläufigem Haushalt erfasst. </template>{{ row.required ? 'Freigabe durch '+boardName+' für diesen Budgetanteil offen.' : 'Freigabe durch '+boardName+' für diesen Budgetanteil dokumentiert.' }}</p>
    </div>
    <p v-if="control.rows.some(row => row.own_board)" class="decision-note">Bei Budgets von {{ boardName }} darf eine dort verantwortliche Person die Ausnahmefreigabe übernehmen. Für die Zahlung gelten weiterhin die Vier-Augen-Regeln.</p>
    <template v-if="canApprove">
      <label class="form-field">Begründung der Entscheidung (Pflichtfeld)<textarea v-model="reason" rows="3" minlength="3" maxlength="1000" required :disabled="busy" /></label>
      <div class="decision-actions"><button type="button" class="primary-button" :disabled="busy || duplicateBlocked || reason.trim().length < 3" @click="decide(true)">Einzelausgabe genehmigen</button><button type="button" class="secondary-button" :disabled="busy || reason.trim().length < 3" @click="decide(false)">Ausgabe ablehnen</button></div>
      <p class="decision-note">Die Entscheidung gilt für diesen Beleg und die zuständigen Budgetanteile. Eine Einzelfreigabe hebt die Budgetsperre nicht auf.</p>
    </template>
    <p v-else class="decision-note">Die zusätzliche Entscheidung ist für {{ boardName }} offen. Die Kasse kann erst anschließend die Zahlung bestätigen.</p>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
.budget-process-decision{display:grid;gap:14px;margin-top:16px;padding-top:16px;border-top:1px solid var(--danger-line);min-width:0}.exception-heading{display:flex;gap:8px;align-items:flex-start;color:var(--danger-text);font-size:13px;line-height:1.65}.exception-heading svg{width:17px;height:17px;flex-shrink:0;margin-top:2px}.decision-budget{display:flex;flex-wrap:wrap;gap:7px 12px;align-items:center;font-size:12px}.decision-budget p{flex-basis:100%;margin:0;color:var(--muted)}.decision-note{font-size:12px;line-height:1.7;color:var(--muted);margin:0}.decision-actions{display:flex;flex-wrap:wrap;gap:10px}.decision-actions>*{flex:1 1 180px}
</style>
