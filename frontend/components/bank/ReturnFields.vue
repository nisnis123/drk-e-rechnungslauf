<script setup lang="ts">
import { cents, euros, link, returnTotals, samePayment, type ReturnDraft, type ReturnPayment, type Movement, type BankRow } from '~/services/bankImport';
import { invoiceDate } from '~/utils/invoiceDisplay';
import { documentError } from '~/services/outgoingDocument';

export interface FeeBudget { [key:string]:unknown; id:number; name:string; start:string; end:string; provisional?:boolean }
const props = defineProps<{ options:ReturnPayment[]; row?:Movement; rows?:BankRow[]; day:string; budgets:FeeBudget[]; outgoing:boolean }>();
const data = defineModel<ReturnDraft>({required:true});
const api = useApi();
const search = ref(''), searching = ref(false), error = ref('');
const found = ref<ReturnPayment[]>([]);
const totals = computed(()=>returnTotals(data.value,props.rows,props.day,props.row?.position));
const choices = computed(()=>[...new Map([...props.options,...found.value,...data.value.payments]
  .map(p=>[p.id+'/'+p.payment_id,p])).values()]);
const feeBudgets = computed(()=>props.budgets.filter(b=>!b.provisional && b.start<=props.day && b.end>=props.day));
watch(()=>props.day,()=>{ if (!feeBudgets.value.some(b=>b.id===data.value.budgetId)) data.value.budgetId=null; });
function toggle(p:ReturnPayment) {
  const payments = data.value.payments;
  const index = payments.findIndex(item=>samePayment(item,p));
  if (index===-1) payments.push(p);
  else payments.splice(index,1);
}
async function find() {
  if (searching.value || search.value.trim().length<2) return;
  searching.value=true; error.value='';
  try {
    const result = await api.get<ReturnPayment[]>('/api/v1/bank-import/return-payments',{q:search.value.trim(),outgoing:props.outgoing});
    found.value=result.filter(p=>p.day<=props.day);
    if (!found.value.length) error.value='Keine passende Zahlung bis zu diesem Buchungstag gefunden.';
  } catch (e) { error.value=documentError(e); }
  finally { searching.value=false; }
}
</script>

<template>
  <div class="return-form">
    <strong>Ursprüngliche Zahlung</strong>
    <div v-for="p in choices" :key="p.id+p.payment_id" class="payment">
      <label class="option">
        <input type="checkbox" :checked="data.payments.some(item=>samePayment(item,p))" @change="toggle(p)">
        <span>{{ p.number }} · {{ invoiceDate(p.day) }}<small>{{ p.party }}<template v-if="p.payment_id.startsWith('row:')"> · Auszug Pos. {{ Number(p.payment_id.slice(4))+1 }}</template></small></span>
        <strong>{{ euros(cents(p.amount)) }}</strong>
      </label>
      <NuxtLink v-if="row" :to="link(p)" target="_blank">Rechnung öffnen</NuxtLink>
      <small>Rechnungsbetrag {{ euros(cents(p.original)) }}</small>
    </div>
    <div v-if="row" class="search">
      <label class="form-field">Zahlung suchen<input v-model="search" placeholder="Rechnungsnummer oder Name" maxlength="120" @keydown.enter.prevent="find"></label>
      <button type="button" class="secondary-button" aria-label="Ursprüngliche Zahlung suchen" :disabled="searching || search.trim().length<2" @click="find"><AppIcon name="search" /></button>
    </div>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <div v-if="data.payments.length" class="summary" aria-live="polite">
      <div>Rückgabe <strong>{{ euros(totals.amount) }}</strong></div>
      <div v-if="totals.discount && data.undoDiscount">Skonto zurücknehmen <strong>{{ euros(totals.discount) }}</strong></div>
      <div class="balance">Anschließend wieder offen <strong>{{ euros(totals.outstanding) }}</strong></div>
    </div>
    <label v-if="row" class="option"><input v-model="data.reopen" type="checkbox">Vorgang wieder öffnen</label>
    <label v-if="totals.discount" class="option"><input v-model="data.undoDiscount" type="checkbox">Gewährtes Skonto zurücknehmen</label>
    <label class="form-field">Bankgebühr in EUR<input v-model="data.fee" inputmode="decimal" :readonly="!!row?.return_fee"></label>
    <template v-if="cents(data.fee)>0">
      <label class="option"><input v-model="data.bookFee" type="checkbox">Gebühr separat einem Budget zuordnen</label>
      <template v-if="data.bookFee">
        <AutocompleteChoice v-model="data.budgetId" label="Gebührenbudget" kind="budget" :options="feeBudgets" placeholder="Budget suchen …">
          <template #option="{item}">{{ item.name }} · B{{ item.id }}</template>
        </AutocompleteChoice>
        <label class="form-field">Buchungsgrundlage der Gebühr<input v-model="data.authorization" maxlength="1000" placeholder="z. B. Gebührenvereinbarung der Bank"></label>
      </template>
      <small v-else>Die Gebühr wird dokumentiert. Es entsteht keine Budgetbuchung.</small>
      <small v-if="outgoing && data.payments.length > 1">Die Gebühr gehört zur ersten ausgewählten Rechnung ({{ data.payments[0]?.number }}).</small>
    </template>
    <small v-if="outgoing">Anschließend entscheiden die Kasse oder die Budgetverantwortlichen über Gebühren und weiteres Vorgehen. Mahnungen pausieren bis zur Entscheidung.</small>
    <small v-else>Vorhandene Freigaben bleiben erhalten. Bitte vor einer erneuten Überweisung die Bankverbindung prüfen.</small>
  </div>
</template>

<style scoped>
.return-form,.payment,.summary{display:grid;gap:12px;min-width:0}
.payment,.summary{border:1px solid var(--line);border-radius:10px;padding:13px;gap:7px}
.payment a{color:var(--accent-text);font-weight:600;font-size:13px}
.option,.search,.summary div{display:flex;align-items:center;gap:10px}
.option{cursor:pointer;line-height:1.45}
.option input{width:17px;height:17px;accent-color:var(--accent);flex:none}
.option strong{margin-left:auto;white-space:nowrap}
.search{align-items:flex-end}.search label{flex:1;min-width:0}.search svg{width:17px;height:17px}
.summary{background:var(--surface-subtle);font-variant-numeric:tabular-nums}
.summary div{justify-content:space-between}.summary strong{white-space:nowrap}
.balance{border-top:1px solid var(--line);padding-top:9px;font-weight:650}
small{display:block;color:var(--muted);font-size:12px;line-height:1.5}
</style>
