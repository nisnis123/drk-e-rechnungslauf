<template>
  <form class="settlement-form" @submit.prevent="submit">
    <fieldset v-if="!reviewing" :disabled="busy">
      <legend v-if="reviewPayment">Zahlungsdaten · 1 von 2</legend>
      <div v-if="supplierCredit" class="payment-switch" :class="{ partial: method === 'offset' }">
        <label><input v-model="method" class="sr-only" type="radio" value="payment"><span>Zahlungseingang</span></label>
        <label><input v-model="method" class="sr-only" type="radio" value="offset"><span>Verrechnung</span></label>
      </div>
      <legend v-if="!payment">Art des Ausgleichs</legend>
      <div v-if="!payment" class="choices">
        <label><input v-model="method" type="radio" value="refund"> Rückzahlung</label>
        <label><input v-model="method" type="radio" value="offset"> Verrechnung</label>
      </div>
      <fieldset v-if="reviewPayment && !supplierCredit">
        <legend>Eingegangene Zahlung</legend>
        <div class="payment-switch" :class="{ partial: paymentChoice === 'partial' }">
          <label><input v-model="paymentChoice" class="sr-only" type="radio" name="payment-choice" value="full"><span>Vollständige Zahlung</span></label>
          <label><input v-model="paymentChoice" class="sr-only" type="radio" name="payment-choice" value="partial"><span>Teilzahlung</span></label>
        </div>
        <p class="payment-balance subtle">Noch offen: {{ invoiceMoney(maximum, currency) }}</p>
      </fieldset>
      <div class="fields">
        <label class="form-field">Betrag ({{ currency }})<input v-model="amount" required inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,2})?"></label>
        <label class="form-field">{{ method === 'offset' ? 'Datum der Verrechnung' : 'Buchungsdatum' }}
          <input
            v-model="date" type="date" required :max="todayBerlin" :min="(Number(todayBerlin.slice(0,4)) - (closingPayment ? 1 : 0)) + '-01-01'"
            :aria-invalid="!!dateError" :aria-describedby="dateError ? dateErrorId : undefined">
          <small v-if="dateError" :id="dateErrorId" class="field-error" role="alert">{{ dateError }}</small>
        </label>
      </div>
      <small v-if="supplierCredit && amountNumber > Number(maximum)" class="error-box" role="alert">Der Betrag darf den offenen Rest von {{ invoiceMoney(maximum, currency) }} nicht überschreiten.</small>
      <template v-if="method === 'offset'">
        <label class="form-field">Rechnung zur Verrechnung
          <select v-model="targetId" required :disabled="loadingCandidates">
            <option value="">{{ loadingCandidates ? 'Rechnungen werden geladen …' : 'Bitte wählen' }}</option>
            <option v-for="candidate in candidates" :key="candidate.id" :value="candidate.id">{{ candidate.number }} · {{ invoiceMoney(candidate.outstanding, currency) }} offen</option>
          </select>
        </label>
        <p v-if="!loadingCandidates && !candidates.length && !error" class="notice">Für diese Partei ist keine Rechnung zur Verrechnung verfügbar.</p>
        <p v-if="target && Number(amount.replace(',', '.')) > Number(target.outstanding)" class="notice">Für diese Rechnung sind maximal {{ invoiceMoney(target.outstanding, currency) }} verrechenbar.</p>
      </template>
      <label class="form-field">{{ method === 'offset' ? 'Nachweis der Verrechnung' : reviewPayment ? 'Notizen / Interne Referenz' : 'Bankreferenz oder Zahlungsnachweis' }}
        <input v-model.trim="evidence" :required="!reviewPayment || method === 'offset'" :minlength="reviewPayment && method !== 'offset' ? undefined : 10" maxlength="1000">
      </label>
      <template v-if="supplierCredit">
        <label class="reduction"><input v-model="reduceExpense" type="checkbox" :disabled="bookingLocked"> Als Ausgabenminderung buchen</label>
        <small v-if="bookingLocked" class="subtle">Die erste Teilbuchung legt die Buchungsart für den Restbetrag fest.</small>
        <div class="credit-impact" aria-live="polite">
          <span>{{ budgetLabel || 'Zugeordnetes Budget' }}</span>
          <strong>{{ reduceExpense ? 'Ausgabenminderung −' : 'Einnahme +' }}{{ invoiceMoney(validAmount ? amountNumber : 0, currency) }}</strong>
          <span v-if="validAmount">Danach noch offen {{ invoiceMoney(Number(maximum) - amountNumber, currency) }}</span>
        </div>
      </template>
    </fieldset>
    <div v-else class="payment-review">
      <strong>{{ supplierCredit ? 'Buchung' : 'Zahlung' }} prüfen · 2 von 2</strong>
      <dl>
        <div v-if="supplierCredit"><dt>Buchungsart</dt><dd>{{ reduceExpense ? 'Ausgabenminderung' : 'Einnahme' }}</dd></div>
        <div v-if="method === 'offset'"><dt>Verrechnung mit</dt><dd>{{ target?.number }}</dd></div>
        <div><dt>{{ method === 'offset' ? 'Verrechneter Betrag' : 'Eingegangener Betrag' }}</dt><dd>{{ invoiceMoney(amountNumber, currency) }}</dd></div>
        <div><dt>Buchungsdatum</dt><dd>{{ invoiceDate(date) }}</dd></div>
        <div><dt>Danach noch offen</dt><dd>{{ invoiceMoney(Math.max(0, Number(maximum) - amountNumber), currency) }}</dd></div>
        <div v-if="overpayment"><dt>Guthaben aus Überzahlung</dt><dd>{{ invoiceMoney(overpayment, currency) }}</dd></div>
      </dl>
      <p v-if="evidence" class="subtle">{{ evidence }}</p>
      <fieldset v-if="overpayment" class="overpayment-check" :disabled="busy">
        <legend>Überzahlung bestätigen</legend>
        <p>Ist für diese Rechnung wirklich mehr Geld eingegangen als noch offen war?</p>
        <label><input v-model="overpaymentConfirmed" type="checkbox" required> Ja, der höhere Betrag ist eingegangen.</label>
      </fieldset>
    </div>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <div class="actions">
      <button v-if="closable" type="button" class="secondary-button" :disabled="busy" @click="emit('close')">Abbrechen</button>
      <button v-if="reviewing" type="button" class="secondary-button" :disabled="busy" @click="editPayment">Zahlungsdaten ändern</button>
      <button class="primary-button" :disabled="busy || loadingCandidates || !validAmount || !!dateError || missingConfirmation || (method === 'offset' && !target)">
        {{ busy ? 'Wird erfasst …' : supplierCredit ? (reviewing ? (reduceExpense ? 'Ausgaben mindern' : 'Einnahme buchen') : 'Buchung prüfen') : method === 'offset' ? 'Verrechnung bestätigen' : reviewing ? 'Zahlung dokumentieren' : reviewPayment ? 'Zahlung prüfen' : payment ? 'Zahlung erfassen' : 'Rückzahlung bestätigen' }}
      </button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { invoiceDate, invoiceMoney } from '~/utils/invoiceDisplay';
import { berlinDay, paymentDateError } from '~/utils/paymentDates';
const props = defineProps<{ invoiceId: string; version: number; maximum: string; currency: string; payment?: boolean; closable?: boolean; reviewPayment?: boolean; supplierCredit?: boolean; expenseReduction?: boolean; bookingLocked?: boolean; budgetLabel?: string; documentDate?: string; budgetStartDate?: string }>();
const reduceExpense = ref(!!props.expenseReduction);
const emit = defineEmits<{ close: []; saved: []; busy: [value: boolean] }>();
const method = ref(props.payment ? 'payment' : 'refund');
const amount = ref(props.reviewPayment ? props.maximum.replace('.', ',') : props.payment ? '' : props.maximum);
const evidence = ref('');
const dateErrorId = useId();
const todayBerlin = berlinDay();
const date = ref(props.payment ? todayBerlin : '');
const busy = ref(false), error = ref(''), loadingCandidates = ref(false);
const reviewing = ref(false);
const overpaymentConfirmed = ref(false);
watch(busy, value => emit('busy', value), { flush: 'sync' });
const targetId = ref('');
interface OffsetCandidate { id: string; version: number; number: string; outstanding: string }
const candidates = ref<OffsetCandidate[]>([]);
const target = computed(() => candidates.value.find(item => item.id === targetId.value));
const amountToBook = computed(() => amount.value.replace(',', '.'));
const amountNumber = computed(() => Number(amountToBook.value));
const paymentChoice = computed<'full' | 'partial'>({
  get: () => amountNumber.value < Number(props.maximum) ? 'partial' : 'full',
  set: choice => { amount.value = choice === 'full' ? props.maximum.replace('.', ',') : ''; },
});
const closingPayment = computed(() => method.value === 'payment' && paymentChoice.value === 'full');
const dateError = computed(() => props.payment ? paymentDateError(date.value, todayBerlin, props, closingPayment.value) : '');
const overpayment = computed(() => props.reviewPayment && !props.supplierCredit ? Math.max(0, amountNumber.value - Number(props.maximum)) : 0);
const missingConfirmation = computed(() => reviewing.value && overpayment.value > 0 && !overpaymentConfirmed.value);
const validAmount = computed(() => /^[0-9]+(?:\.[0-9]{1,2})?$/.test(amountToBook.value) && amountNumber.value > 0
  && ((props.reviewPayment && !props.supplierCredit) || amountNumber.value <= Number(props.maximum))
  && (!target.value || amountNumber.value <= Number(target.value.outstanding)));
const base = computed(() => `/api/v1/invoice-corrections/invoice/${props.invoiceId}`);
function message(error: unknown) {
  const detail = (error as { data?: { detail?: unknown } }).data?.detail;
  return typeof detail === 'string' ? detail : 'Die Buchung konnte nicht erfasst werden. Bitte Angaben und Rechnungsstand prüfen.';
}
watch(method, async value => {
  error.value = '';
  targetId.value = '';
  if (value !== 'offset') return;
  loadingCandidates.value = true;
  try { candidates.value = (await $fetch<{ items: OffsetCandidate[] }>(base.value + '/offset-candidates')).items; }
  catch (errorValue) { error.value = message(errorValue); }
  finally { loadingCandidates.value = false; }
});
function editPayment() {
  overpaymentConfirmed.value = false;
  reviewing.value = false;
  error.value = '';
}
async function submit() {
  if (busy.value || dateError.value || !validAmount.value || missingConfirmation.value || (method.value === 'offset' && !target.value)) return;
  if (props.reviewPayment && !reviewing.value) { reviewing.value = true; error.value = ''; return; }
  busy.value = true;
  error.value = '';
  try {
    await $fetch(base.value + '/settle', { method: 'POST', retry: 0, body: {
      expected_invoice_version: props.version, kind: method.value, amount: amountToBook.value,
      booking_date: date.value, evidence: evidence.value,
      ...(props.supplierCredit ? { expense_reduction: reduceExpense.value } : {}),
      ...(overpayment.value > 0 ? { confirm_overpayment: overpaymentConfirmed.value } : {}),
      ...(target.value && method.value === 'offset' ? { offset_invoice_id: target.value.id, offset_invoice_version: target.value.version } : {}),
    } });
    emit('saved');
  } catch (errorValue) { error.value = message(errorValue); }
  finally { busy.value = false; }
}
</script>

<style scoped>
.settlement-form .reduction { display:flex;align-items:center;gap:9px;font-weight:600; }
.reduction input { width:18px;height:18px;accent-color:var(--accent-text); }
.credit-impact { display:grid;gap:5px;background:var(--success-bg);color:var(--success-text);padding:13px;border-radius:10px;font-size:13px;overflow-wrap:anywhere; }
.credit-impact strong { font-size:16px; }

.payment-review{display:grid;gap:8px;background:var(--surface-subtle);border-radius:10px;padding:14px;overflow-wrap:anywhere}.payment-review dl{display:grid;gap:5px;margin:0}.payment-review dl div{display:flex;justify-content:space-between;gap:12px}.payment-review dd{font-variant-numeric:tabular-nums}
.settlement-form, fieldset { display:grid; gap:14px; min-width:0; }
.settlement-form { margin-top:14px; }
legend { font-weight:650; margin-bottom:8px; }
.choices,.actions { display:flex; flex-wrap:wrap; gap:10px 16px; }
.choices label { display:flex; align-items:center; gap:6px; min-height:32px; }
.fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr)); gap:12px; }
.payment-switch { position:relative; isolation:isolate; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); padding:3px; border:1px solid var(--line); border-radius:12px; background:var(--surface-subtle); }
.payment-switch::before { content:''; z-index:-1; position:absolute; inset:3px auto 3px 3px; width:calc(50% - 3px); border-radius:9px; background:var(--surface); box-shadow:0 1px 4px #0003; transition:transform 150ms ease; }
.payment-switch.partial::before { transform:translateX(100%); }
.payment-switch label span { display:grid; place-items:center; min-height:40px; padding:6px; border-radius:9px; color:var(--muted); text-align:center; cursor:pointer; }
.payment-switch input:checked + span { color:var(--text); font-weight:650; }
.payment-switch input:focus-visible + span { outline:2px solid var(--accent-text); outline-offset:-2px; }
@media (prefers-reduced-motion: reduce) { .payment-switch::before { transition:none; } }
.payment-balance { margin:0; }
.overpayment-check { gap:8px; padding:10px 12px; border:1px solid var(--warning-line); border-radius:8px; background:var(--warning-bg); color:var(--warning-text); }
.overpayment-check legend { margin-bottom:0; padding-inline:4px; }
.overpayment-check p { margin:0; }
.overpayment-check label { display:flex; align-items:flex-start; gap:8px; }
.overpayment-check input { flex-shrink:0; }
.form-field { display:grid; gap:6px; min-width:0; }
.form-field input,.form-field select { min-width:0; width:100%; }
.actions { justify-content:flex-end; }
</style>
