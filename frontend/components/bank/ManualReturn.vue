<script setup lang="ts">
import { methods, newReturn, returnError, returnOrder, type ReturnPayment } from '~/services/bankImport';
import { berlinDay } from '~/utils/paymentDates';
import { documentError } from '~/services/outgoingDocument';
import type { FeeBudget } from './ReturnFields.vue';

const props = defineProps<{ invoiceId:string; invoiceNumber:string; outgoing:boolean; method?:string; payments:ReturnPayment[] }>();
const emit = defineEmits<{ close:[]; saved:[] }>();
const api = useApi();
const today=berlinDay();
const day=ref(today), method=ref(props.method || 'other'), evidence=ref(''), error=ref(''), busy=ref(false);
const draft=ref(newReturn(props.payments));
const budgets=ref<FeeBudget[]>([]);
const invalid=computed(()=>returnError(draft.value,day.value) || (day.value>today ? 'Datum liegt in der Zukunft.' :
  evidence.value.trim().length<10 ? 'Nachweis mit mindestens 10 Zeichen eingeben.' : ''));
onMounted(async()=>{
  try { budgets.value=await api.get<FeeBudget[]>('/api/v1/bank-import/return-budgets'); }
  catch(e) { error.value=documentError(e); }
});
async function submit() {
  if (busy.value || invalid.value) return;
  busy.value=true; error.value='';
  try {
    await api.post('/api/v1/bank-import/return/'+props.invoiceId,
      {...returnOrder(draft.value),day:day.value,method:method.value,evidence:evidence.value.trim()});
    emit('saved');
  } catch(e) { error.value=documentError(e); }
  finally { busy.value=false; }
}
</script>

<template>
  <RechnungenInvoiceWorkflowDialog title="Wegen Rückbuchung wieder öffnen" :invoice-number="invoiceNumber" :busy="busy" @close="emit('close')">
    <fieldset :disabled="busy">
      <label class="form-field">Buchungstag der Rückgabe<input v-model="day" type="date" :max="today"></label>
      <label class="form-field">Ursprüngliche Zahlungsart<select v-model="method"><option v-for="(label,key) in methods" :key="key" :value="key">{{ label }}</option></select></label>
      <BankReturnFields v-model="draft" :day="day" :outgoing="outgoing" :options="payments" :budgets="budgets" />
      <label class="form-field">Nachweis der Rückgabe<textarea v-model="evidence" rows="2" maxlength="1000" placeholder="Auszug, Position und Rückgabegrund" /></label>
      <p v-if="error" role="alert" class="error-box">{{ error }}</p>
      <p v-if="invalid" class="subtle" role="status">{{ invalid }}</p>
      <footer>
        <button type="button" class="secondary-button" @click="emit('close')">Abbrechen</button>
        <button type="button" class="primary-button" :disabled="!!invalid || busy" @click="submit">Rückbuchung erfassen und wieder öffnen</button>
      </footer>
    </fieldset>
  </RechnungenInvoiceWorkflowDialog>
</template>
<style scoped>
fieldset{display:grid;gap:14px;min-width:0}footer{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
</style>
