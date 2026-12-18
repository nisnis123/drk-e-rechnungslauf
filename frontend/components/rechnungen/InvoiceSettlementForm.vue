<template>
  <form class="settlement-form" @submit.prevent="submit">
    <div v-if="outgoing" class="progress-steps" :aria-label="remainderOnly ? remainderLabel : 'Zahlung erfassen'">
      <span :aria-current="!reviewing ? 'step' : undefined"><b>1</b>{{ remainderOnly ? (timely ? 'Skonto' : 'Begründung') : 'Zahlungsdaten' }}</span>
      <span :aria-current="reviewing ? 'step' : undefined"><b>2</b>Prüfen &amp; bestätigen</span>
    </div>
    <fieldset v-if="!reviewing" :disabled="busy">
      <legend v-if="reviewPayment && supplierCredit">Zahlungsdaten · 1 von 2</legend>
      <div v-if="supplierCredit" class="payment-switch" :class="{ partial: method === 'offset' }">
        <label><input v-model="method" class="sr-only" type="radio" value="payment"><span>Zahlungseingang</span></label>
        <label><input v-model="method" class="sr-only" type="radio" value="offset"><span>Verrechnung</span></label>
      </div>
      <legend v-if="!payment">Art des Ausgleichs</legend>
      <div v-if="!payment" class="choices">
        <label><input v-model="method" type="radio" value="refund"> Rückzahlung</label>
        <label><input v-model="method" type="radio" value="offset"> Verrechnung</label>
      </div>
      <template v-if="remainderOnly">
        <div class="open-balance remainder-balance">
          <div><span>Bereits eingegangen</span><strong>{{ invoiceMoney(alreadyPaid, currency) }}</strong></div>
          <div><span>{{ requesting ? 'Beantragter Verzicht' : timely ? 'Skonto' : 'Zu erlassen' }}</span><strong>{{ invoiceMoney(maximum, currency) }}</strong></div>
        </div>
        <p class="prior-payment">Letzte Zahlung am {{ invoiceDate(lastPayment) }}. Es wird keine weitere Zahlung gebucht.</p>
      </template>
      <div v-else-if="outgoing" class="open-balance">
        <div><span>Offener Betrag</span><strong>{{ invoiceMoney(maximum, currency) }}</strong></div>
        <button v-if="remainderLabel" class="secondary-button" type="button" @click="emit('remainder')">{{ remainderLabel }}</button>
        <button v-else-if="difference !== 0" class="text-button" type="button" @click="fillAmount(maximum)">Vollbetrag</button>
      </div>
      <p v-if="waiverPending" class="notice">Eine weitere Zahlung hebt den offenen Verzichtsantrag auf. Die Kasse kann den neuen Rest anschließend prüfen.</p>
      <div v-if="!remainderOnly" class="fields">
        <label class="form-field">{{ outgoing ? 'Eingegangen' : 'Betrag' }} ({{ currency }})<input v-model="amount" required inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,2})?" @input="resetSelection"></label>
        <label class="form-field">{{ method === 'offset' ? 'Datum der Verrechnung' : 'Buchungsdatum' }}
          <input
            v-model="date" type="date" required :max="todayBerlin" :min="(Number(todayBerlin.slice(0,4)) - (closingPayment || receiptDiscount || receiptWaiver ? 1 : 0)) + '-01-01'"
            :aria-invalid="!!dateError" :aria-describedby="dateError ? dateErrorId : undefined"
            @input="resetSelection">
          <small v-if="dateError" :id="dateErrorId" class="field-error" role="alert">{{ dateError }}</small>
        </label>
      </div>
      <div v-if="receiptDiscount && (!remainderOnly || priorDiscount)" class="discount-line">
        <span><strong>{{ invoiceQuantity(receiptDiscount.percent) }} % Skonto</strong> bis {{ invoiceDate(receiptDiscount.deadline) }}
          <small v-if="late" class="expired">Frist abgelaufen</small>
        </span>
        <button v-if="!priorDiscount && !matchesDiscount" type="button" class="text-button" @click="fillAmount(receiptDiscount.amount)">
          {{ invoiceMoney(receiptDiscount.amount, currency) }} übernehmen
        </button>
        <span v-else>Abzug {{ invoiceMoney(receiptDiscount.deduction, currency) }}</span>
      </div>
      <section v-if="outgoing && validAmount && difference > 0" class="residual">
        <div v-if="!remainderOnly" class="residual-heading" aria-live="polite">
          <strong>Restbetrag</strong><strong>{{ invoiceMoney(difference / 100, currency) }}</strong>
        </div>
        <div v-if="canReduce && !remainderOnly" class="residual-options" role="radiogroup" aria-label="Umgang mit dem Restbetrag">
          <label :class="{ selected: !useReduction }"><input v-model="useReduction" type="radio" :value="false">Offen lassen</label>
          <label :class="{ selected: useReduction }"><input v-model="useReduction" type="radio" :value="true">{{ reductionLabel }}</label>
        </div>
        <p v-if="eligibleDiscount">Der Zahlungseingang erfüllt die Skontobedingungen.</p>
        <p v-else-if="timely">Bitte das Buchungsdatum für den Skontoabzug prüfen.</p>
        <p v-else-if="receiptWaiver">
          Kassengrenze {{ invoiceMoney(receiptWaiver.limit, currency) }} · {{ needsApproval ? 'Die Leitung muss den Verzicht freigeben.' : 'Die Kasse darf den Restbetrag erlassen.' }}
        </p>
        <p v-else>Der Restbetrag bleibt offen.</p>
        <small v-if="remainderOnly && dateError" class="field-error" role="alert">{{ dateError }}</small>
      </section>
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
      <label class="form-field">{{ goodwill ? 'Begründung für den Verzicht' : method === 'offset' ? 'Nachweis der Verrechnung' : reviewPayment ? 'Notizen / Interne Referenz' : 'Bankreferenz oder Zahlungsnachweis' }}
        <textarea v-if="goodwill" v-model.trim="reason" rows="2" required minlength="10" maxlength="1000" placeholder="Warum soll der Restbetrag erlassen werden?" />
        <small v-if="goodwill" class="subtle">Mindestens 10 Zeichen{{ requesting ? ' · Für die Leitung sichtbar' : '' }}</small>
        <input v-else v-model.trim="evidence" :required="!reviewPayment || method === 'offset'" :minlength="reviewPayment && method !== 'offset' ? undefined : 10" maxlength="1000">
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
      <strong v-if="supplierCredit">Buchung prüfen · 2 von 2</strong>
      <dl>
        <div v-if="outgoing"><dt>Vorher offen</dt><dd>{{ invoiceMoney(maximum, currency) }}</dd></div>
        <div v-if="supplierCredit"><dt>Buchungsart</dt><dd>{{ reduceExpense ? 'Ausgabenminderung' : 'Einnahme' }}</dd></div>
        <div v-if="method === 'offset'"><dt>Verrechnung mit</dt><dd>{{ target?.number }}</dd></div>
        <div v-if="!remainderOnly"><dt>{{ method === 'offset' ? 'Verrechneter Betrag' : 'Eingegangener Betrag' }}</dt><dd>{{ invoiceMoney(amountToBook, currency) }}</dd></div>
        <div v-else><dt>Bereits eingegangen</dt><dd>{{ invoiceMoney(alreadyPaid, currency) }}</dd></div>
        <div><dt>{{ remainderOnly ? 'Letzter Zahlungseingang' : 'Buchungsdatum' }}</dt><dd>{{ invoiceDate(bookingDay) }}</dd></div>
        <div v-if="useReduction"><dt>{{ requesting ? 'Beantragter Verzicht' : goodwill ? 'Zu erlassender Restbetrag' : 'Gewährtes Skonto' }}</dt><dd>{{ invoiceMoney(difference / 100, currency) }}</dd></div>
        <div v-if="overpayment"><dt>Guthaben aus Überzahlung</dt><dd>{{ invoiceMoney(overpayment, currency) }}</dd></div>
        <div class="total"><dt>{{ requesting ? 'Bis zur Freigabe offen' : 'Danach noch offen' }}</dt><dd>{{ invoiceMoney(remaining, currency) }}</dd></div>
      </dl>
      <p v-if="note" class="review-note"><strong>{{ goodwill ? 'Begründung' : 'Notiz' }}</strong>{{ note }}</p>
      <p v-if="outgoing && !remaining && !overpayment" class="outcome">{{ remainderOnly ? 'Die Rechnung wird ohne weitere Zahlung ausgeglichen.' : 'Die Rechnung wird ausgeglichen.' }} Es folgen keine Mahnungen.</p>
      <p v-if="requesting" class="outcome pending">Die Leitung entscheidet über den Restbetrag. Bis dahin pausieren die Mahnungen.</p>
      <label v-if="goodwill" class="reduction confirmation">
        <input v-model="goodwillConfirmed" type="checkbox" required :disabled="busy">
        {{ requesting ? 'Ich beantrage den Verzicht auf' : 'Ich bestätige den Verzicht auf' }} {{ invoiceMoney(difference / 100, currency) }}.
      </label>
      <fieldset v-if="overpayment" class="overpayment-check" :disabled="busy">
        <legend>Überzahlung bestätigen</legend>
        <p>Ist für diese Rechnung wirklich mehr Geld eingegangen als noch offen war?</p>
        <label><input v-model="overpaymentConfirmed" type="checkbox" required> Ja, der höhere Betrag ist eingegangen.</label>
      </fieldset>
    </div>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <div class="actions">
      <button v-if="closable || (remainderOnly && !reviewing)" type="button" class="secondary-button" :disabled="busy" @click="emit('close')">Abbrechen</button>
      <button v-if="reviewing" type="button" class="secondary-button" :disabled="busy" @click="editPayment">Zurück</button>
      <button class="primary-button" :disabled="busy || loadingCandidates || !validAmount || !!dateError || missingConfirmation || (method === 'offset' && !target)">
        {{ submitLabel }}
      </button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { invoiceDate, invoiceMoney, invoiceQuantity } from '~/utils/invoiceDisplay';
import type { ReceiptDiscount, ReceiptWaiver } from '~/types/invoiceCorrection';
import { berlinDay, paymentDateError } from '~/utils/paymentDates';
const props = defineProps<{ invoiceId: string; version: number; maximum: string; currency: string; payment?: boolean; closable?: boolean; reviewPayment?: boolean; supplierCredit?: boolean; expenseReduction?: boolean; bookingLocked?: boolean; budgetLabel?: string; documentDate?: string; budgetStartDate?: string; receiptDiscount?: ReceiptDiscount | null; receiptWaiver?: ReceiptWaiver | null; waiverPending?: boolean;
  remainderOnly?: boolean; remainderLabel?: string; alreadyPaid?: string;
}>();
const reduceExpense = ref(!!props.expenseReduction);
const emit = defineEmits<{ close: []; saved: []; remainder: []; busy: [value: boolean] }>();
const method = ref(props.payment ? 'payment' : 'refund');
const amount = ref(props.reviewPayment ? props.maximum.replace('.', ',') : props.payment ? '' : props.maximum);
const evidence = ref('');
const dateErrorId = useId();
const todayBerlin = berlinDay();
const date = ref(props.payment ? todayBerlin : '');
const outgoing = computed(() => props.reviewPayment && !props.supplierCredit);
const selectedReduction = ref(false);
const useReduction = computed({
  get: () => !!props.remainderOnly || selectedReduction.value,
  set: (value: boolean) => { selectedReduction.value = value; },
});
const goodwillConfirmed = ref(false);
const reason = ref('');
const lastPayment = computed(() => props.receiptWaiver?.last_payment || props.receiptDiscount?.last_payment || '');
const priorDiscount = computed(() => !!props.receiptDiscount && cents(props.receiptDiscount.amount) === 0);
const bookingDay = computed(() => props.remainderOnly ? lastPayment.value : date.value);
const late = computed(() => !!props.receiptDiscount && bookingDay.value > props.receiptDiscount.deadline);

// API money has at most 14 digits. Compare integer cents at the exact approval boundary.
function cents(value: string) {
  const match = /^(\d{1,12})(?:[,.](\d{1,2}))?$/.exec(value);
  return match ? Number(match[1]) * 100 + Number((match[2] || '').padEnd(2, '0')) : NaN;
}
const difference = computed(() => cents(props.maximum) - (props.remainderOnly ? 0 : cents(amount.value)));
const matchesDiscount = computed(() => !!props.receiptDiscount && difference.value === cents(props.receiptDiscount.deduction));
const timely = computed(() => matchesDiscount.value && !late.value);
// Taking the discount closes the balance, which also affects prior-year date validation.
const eligibleDiscount = computed(() => timely.value && bookingDay.value >= lastPayment.value
  && !paymentDateError(bookingDay.value, todayBerlin, props, true));
const canReduce = computed(() => difference.value > 0 && (timely.value || !!props.receiptWaiver));
const needsApproval = computed(() => !!props.receiptWaiver && !timely.value && difference.value > cents(props.receiptWaiver.limit));
const goodwill = computed(() => useReduction.value && !timely.value);
const requesting = computed(() => goodwill.value && needsApproval.value);
const note = computed(() => goodwill.value ? reason.value.trim() : evidence.value);
const remaining = computed(() => useReduction.value && !requesting.value ? 0 : Math.max(0, difference.value) / 100);
const reductionLabel = computed(() => timely.value ? 'Skonto gewähren' : needsApproval.value ? 'Verzicht beantragen' : 'Restbetrag erlassen');

function resetSelection() {
  useReduction.value = false;
  goodwillConfirmed.value = false;
  error.value = '';
}
function fillAmount(value: string) {
  resetSelection();
  amount.value = value.replace('.', ',');
  if (outgoing.value && validAmount.value && difference.value > 0 && eligibleDiscount.value) {
    useReduction.value = true;
  }
}
const busy = ref(false), error = ref(''), loadingCandidates = ref(false);
const reviewing = ref(false);
const overpaymentConfirmed = ref(false);
watch(busy, value => emit('busy', value), { flush: 'sync' });
const targetId = ref('');
interface OffsetCandidate { id: string; version: number; number: string; outstanding: string }
const candidates = ref<OffsetCandidate[]>([]);
const target = computed(() => candidates.value.find(item => item.id === targetId.value));
const amountToBook = computed(() => props.remainderOnly ? props.maximum : amount.value.replace(',', '.'));
const amountNumber = computed(() => Number(amountToBook.value));
const closingPayment = computed(() => method.value === 'payment' && (props.remainderOnly || (useReduction.value && !requesting.value) || difference.value <= 0));
const dateError = computed(() => {
  if (useReduction.value && bookingDay.value && bookingDay.value < lastPayment.value) return 'Das Datum liegt vor dem letzten Zahlungseingang.';
  return props.payment ? paymentDateError(bookingDay.value, todayBerlin, props, closingPayment.value) : '';
});
const overpayment = computed(() => outgoing.value ? Math.max(0, -difference.value) / 100 : 0);
const missingConfirmation = computed(() => (goodwill.value && (note.value.length < 10 || (reviewing.value && !goodwillConfirmed.value)))
  || (reviewing.value && overpayment.value > 0 && !overpaymentConfirmed.value));
const validAmount = computed(() => cents(amountToBook.value) > 0 && (!useReduction.value || canReduce.value)
  && (!props.remainderOnly || (!!lastPayment.value && !!props.remainderLabel && !props.waiverPending))
  && (outgoing.value || amountNumber.value <= Number(props.maximum))
  && (!target.value || amountNumber.value <= Number(target.value.outstanding)));
const submitLabel = computed(() => {
  if (busy.value) return 'Wird erfasst …';
  if (props.supplierCredit) return !reviewing.value ? 'Buchung prüfen' : reduceExpense.value ? 'Ausgaben mindern' : 'Einnahme buchen';
  if (method.value === 'offset') return 'Verrechnung bestätigen';
  if (!props.reviewPayment) return props.payment ? 'Zahlung erfassen' : 'Rückzahlung bestätigen';
  if (props.remainderOnly) {
    if (reviewing.value) return props.remainderLabel;
    return requesting.value ? 'Antrag prüfen' : timely.value ? 'Skonto prüfen' : 'Erlass prüfen';
  }
  if (!reviewing.value) return 'Zahlung prüfen';
  if (requesting.value) return 'Verzicht beantragen';
  return useReduction.value ? reductionLabel.value : 'Zahlung dokumentieren';
});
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
  goodwillConfirmed.value = false;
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
      expected_invoice_version: props.version, kind: props.remainderOnly ? 'remainder' : method.value, amount: amountToBook.value,
      booking_date: bookingDay.value, evidence: note.value,
      ...(useReduction.value ? { close_with: requesting.value ? 'request_waiver' : goodwill.value ? 'goodwill' : 'discount' } : {}),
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
.progress-steps,.progress-steps span,.discount-line,.open-balance,.residual-heading { display:flex; align-items:center; gap:9px; }
.progress-steps { font-weight:600; font-size:13px; color:var(--muted); gap:12px; }
.progress-steps::after { content:''; flex:1; height:1px; background:var(--line); }
.progress-steps span:last-child { order:1; }
.progress-steps b { display:grid; place-items:center; flex:none; height:24px; width:24px; border-radius:50%; background:var(--surface-subtle); }
.progress-steps [aria-current] { color:var(--accent-text); }
.progress-steps [aria-current] b { background:var(--accent); color:var(--on-accent); }
.open-balance,.discount-line,.residual-heading { flex-wrap:wrap; justify-content:space-between; }
.open-balance { padding:16px; border-radius:12px; background:var(--surface-subtle); }
.open-balance div { display:grid; gap:3px; color:var(--muted); font-size:13px; }
.open-balance strong { color:var(--heading); font-size:24px; line-height:1.2; }
.remainder-balance div:first-child strong { font-size:18px; font-weight:600; }
.remainder-balance div:last-child { text-align:end; }
.remainder-balance div:last-child strong { color:var(--accent-text); }
.open-balance button,.discount-line button { min-height:34px; font-size:13px; }
.settlement-form .text-button { padding:5px 9px; border-radius:8px; color:var(--accent-text); background:var(--accent-soft); font-weight:600; }
.settlement-form .text-button:hover { text-decoration:underline; }
.discount-line { color:var(--muted); font-size:13px; }
.discount-line strong { color:var(--text); }
.expired { display:inline-block; margin-inline-start:5px; border-radius:6px; padding:3px 7px; color:var(--warning-text); background:var(--warning-bg); font-size:12px; font-weight:600; }
.residual { display:grid; gap:10px; padding:14px; border:1px solid var(--line); border-radius:12px; }
.residual-heading { font-size:15px; font-variant-numeric:tabular-nums; }
.residual-options { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
.residual-options label { display:flex; align-items:center; gap:8px; padding:10px 12px; border:1px solid var(--line); border-radius:9px; min-height:44px; font-size:14px; cursor:pointer; font-weight:600; }
.residual-options input { width:17px; height:17px; accent-color:var(--accent); flex-shrink:0; }
.residual-options .selected { color:var(--accent-text); border-color:var(--accent-line); background:var(--accent-soft); }
.residual p,.prior-payment { margin:0; font-size:13px; line-height:1.5; color:var(--muted); }
.form-field textarea { width:100%; min-height:68px; resize:vertical; }
.form-field small { font-weight:400; }
.payment-review,.payment-review dl,.review-note { display:grid; gap:12px; margin:0; overflow-wrap:anywhere; }
.payment-review dl { padding:16px; border-radius:12px; background:var(--surface-subtle); font-size:14px; }
.payment-review dl div { display:flex; justify-content:space-between; flex-wrap:wrap; gap:4px 12px; }
.payment-review dd { margin:0; font-weight:600; font-variant-numeric:tabular-nums; }
.payment-review .total { border-top:1px solid var(--line); padding-top:12px; font-size:16px; font-weight:650; }
.review-note { font-size:14px; gap:3px; }
.outcome { background:var(--success-bg); color:var(--success-text); border-radius:10px; margin:0; padding:12px; font-size:14px; }
.outcome.pending { background:var(--info-bg); color:var(--info-text); }
.confirmation { font-size:14px; cursor:pointer; }
@media (max-width:500px) {
  .settlement-form fieldset { gap:10px; }
  .settlement-form .open-balance,.residual { padding:11px 12px; }
  .open-balance strong { font-size:21px; }
  .open-balance .secondary-button { padding:6px 9px; }
  .residual { gap:7px; }
  .residual-options label { min-height:40px; padding:8px 10px; }
  .progress-steps { gap:6px; font-size:12px; }
  .progress-steps span { gap:5px; }
  .residual-options,.settlement-form .fields { grid-template-columns:1fr; }
  .settlement-form .fields { gap:8px; }
  .actions button { flex:auto; }
  .settlement-form .actions { gap:8px; }
}
.settlement-form .reduction { display:flex;align-items:center;gap:9px;font-weight:600; }
.reduction input { width:18px;height:18px;accent-color:var(--accent-text); }
.credit-impact { display:grid;gap:5px;background:var(--success-bg);color:var(--success-text);padding:13px;border-radius:10px;font-size:13px;overflow-wrap:anywhere; }
.credit-impact strong { font-size:16px; }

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
.overpayment-check { gap:8px; padding:10px 12px; border:1px solid var(--warning-line); border-radius:8px; background:var(--warning-bg); color:var(--warning-text); }
.overpayment-check legend { margin-bottom:0; padding-inline:4px; }
.overpayment-check p { margin:0; }
.overpayment-check label { display:flex; align-items:flex-start; gap:8px; }
.overpayment-check input { flex-shrink:0; }
.form-field { display:grid; gap:6px; min-width:0; }
.form-field input,.form-field select { min-width:0; width:100%; }
.actions { justify-content:flex-end; }
@media (max-height:740px) {
  .settlement-form:has(.progress-steps) .actions {
    position:sticky; bottom:0; background:var(--surface); padding-top:8px; border-top:1px solid var(--line);
    box-shadow:0 24px 0 var(--surface);
  }
  .settlement-form :is(textarea,input) { scroll-margin-block-end:86px; }
}
</style>
