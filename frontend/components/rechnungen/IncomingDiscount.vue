<template>
  <div class="form-field">
    <div class="caption">
      <label :for="prefix + 'due_date'">Fällig am{{ required ? ' *' : ' (optional)' }}</label>
      <button ref="trigger" class="toggle" type="button" :aria-expanded="open" :aria-controls="panelId" @click="toggle">
        <template v-if="!open && multiple">{{ modelValue.length }} Skontostufen</template>
        <template v-else-if="!open && first?.value">{{ invoiceQuantity(first.value.percent) }} % bis {{ invoiceDate(first.deadline) }}</template>
        <template v-else><AppIcon v-if="!open" name="plus" />Skonto</template>
        <AppIcon v-if="open || first?.value" name="chevron" />
      </button>
    </div>
    <input
      :id="prefix + 'due_date'" v-model="due" type="date" :required="required"
      :aria-invalid="!!errors.due_date" :aria-describedby="errors.due_date ? panelId + '-due-error' : undefined">
    <span v-if="errors.due_date" :id="panelId + '-due-error'" class="field-error">{{ errors.due_date }}</span>
  </div>
  <section v-show="open" :id="panelId" class="discount" aria-label="Skonto laut PDF">
    <div v-for="(row, index) in rows" :key="index" class="tier" role="group" :aria-label="'Skontostufe ' + (index + 1)">
      <div class="controls">
        <div class="form-field">
          <label :for="row.id">Skonto<template v-if="multiple"> · Stufe {{ index + 1 }}</template></label>
          <div class="combined">
            <input
              :id="row.id" :value="row.draft.percent" inputmode="decimal" maxlength="6"
              autocomplete="off" placeholder="z. B. 2" :aria-describedby="row.problem ? row.id + '-error' : undefined"
              @input="change(index, { percent: ($event.target as HTMLInputElement).value })">
            <span>%</span>
          </div>
        </div>
        <div class="form-field">
          <label :for="row.termId">{{ row.byDate ? 'Skonto bis' : 'Skontofrist ab Rechnungsdatum' }}</label>
          <div class="combined">
            <input
              :id="row.termId" :key="row.draft.mode" :type="row.byDate ? 'date' : 'text'" :min="row.byDate ? form.invoice_date : undefined"
              :value="row.draft.term" :inputmode="row.byDate ? undefined : 'numeric'" maxlength="4" autocomplete="off" placeholder="z. B. 10"
              :aria-describedby="row.problem ? row.id + '-error' : undefined" @input="change(index, { term: ($event.target as HTMLInputElement).value })">
            <select :value="row.draft.mode" aria-label="Skontofrist eingeben als" @change="switchMode(index, $event)">
              <option value="days">Tage</option><option value="date">Datum</option>
            </select>
          </div>
        </div>
        <button type="button" class="remove" :aria-label="multiple ? 'Stufe ' + (index + 1) + ' entfernen' : row.removeLabel" :title="row.removeLabel" @click="remove(index)">
          <AppIcon :name="row.empty ? 'close' : 'trash'" /><span>{{ row.removeLabel }}</span>
        </button>
      </div>
      <p v-if="row.problem" :id="row.id + '-error'" role="alert" class="field-error">{{ row.problem }}</p>
      <p v-else-if="row.summary.value" class="summary" aria-live="polite">
        <span><AppIcon name="calendar" /> Zahlbetrag bis {{ invoiceDate(row.summary.deadline) }}</span>
        <span class="saving">−{{ invoiceMoney(row.summary.deduction, form.currency) }} Skonto</span>
        <strong>{{ invoiceMoney(row.summary.payable, form.currency) }}</strong>
      </p>
    </div>
    <p v-if="errors.manual_discount && !schedule.error" role="alert" class="field-error">{{ errors.manual_discount }}</p>
    <button v-if="schedule.value && modelValue.length < 400" type="button" class="add" @click="add">
      <AppIcon name="plus" />Weitere Stufe
    </button>
  </section>
</template>

<script setup lang="ts">
import { discountDraft, discountTerm, discountSchedule, type DiscountDraft } from '~/utils/manualDiscount';
import { invoiceDate, invoiceMoney, invoiceQuantity } from '~/utils/invoiceDisplay';

const props = defineProps<{
  prefix: string; required: boolean; errors: Record<string, string>; modelValue: DiscountDraft[];
  form: { amount: string; payment_amount: string; invoice_date: string; currency: string };
}>();
const due = defineModel<string>('due', { required: true });
const emit = defineEmits<{ 'update:modelValue': [DiscountDraft[]] }>();
const panelId = props.prefix + 'skonto';
const trigger = ref<HTMLButtonElement>();
const multiple = computed(() => props.modelValue.length > 1);
const schedule = computed(() => discountSchedule(props.modelValue, props.form));
const first = computed(() => schedule.value.entries[0]);
const triedClosing = ref(false);
const open = ref(!!schedule.value.error);
const rows = computed(() => props.modelValue.map((draft, index) => {
  const suffix = index ? '-' + (index + 1) : '';
  const summary = schedule.value.entries[index]!;
  const empty = !draft.percent && !draft.term;
  return { draft, summary, empty, removeLabel: empty ? 'Abbrechen' : 'Entfernen',
    id: props.prefix + 'manual_discount' + suffix, termId: panelId + '-term' + suffix,
    byDate: draft.mode === 'date', problem: triedClosing.value || props.errors.manual_discount ||
      (draft.percent && draft.term) ? summary.error : '' };
}));
watch(() => props.errors.manual_discount || schedule.value.error, issue => { if (issue) open.value = true; });
function change(index: number, patch: Partial<DiscountDraft>) {
  emit('update:modelValue', props.modelValue.map((draft, i) => i === index ? { ...draft, ...patch } : draft));
}
function switchMode(index: number, event: Event) {
  const mode = (event.target as HTMLSelectElement).value as DiscountDraft['mode'];
  const term = discountTerm(props.modelValue[index]!, props.form.invoice_date);
  change(index, { mode, term: term ? (mode === 'days' ? String(term.days) : term.deadline) : '' });
}
async function focusTier(index: number) {
  await nextTick();
  const row = rows.value[index];
  if (row) document.getElementById(row.draft.percent && !row.draft.term ? row.termId : row.id)?.focus();
}
function toggle() {
  triedClosing.value = open.value;
  if (!schedule.value.error && !props.errors.manual_discount) open.value = !open.value;
  if (open.value) focusTier(Math.max(0, schedule.value.invalid));
}
function add() {
  triedClosing.value = false;
  const index = props.modelValue.length;
  emit('update:modelValue', [...props.modelValue, discountDraft()]);
  focusTier(index);
}
function remove(index: number) {
  const remaining = props.modelValue.filter((_, i) => i !== index);
  triedClosing.value = false;
  emit('update:modelValue', remaining.length ? remaining : [discountDraft()]);
  if (remaining.length) focusTier(Math.min(index, remaining.length - 1));
  else {
    open.value = false;
    trigger.value?.focus({ preventScroll: true });
  }
}
</script>

<style scoped>
.caption, button, .summary, .summary span, .combined { display:flex; align-items:center; gap:5px; }
.caption { justify-content:space-between; flex-wrap:wrap; row-gap:12px; }
button { font:inherit; border:0; background:none; padding:0; min-height:36px; }
button:hover { text-decoration:underline; }
button svg, .summary svg { width:16px; height:16px; flex:none; }
.toggle { color:var(--accent-text); margin-block:-9px; }
.toggle[aria-expanded=true] svg { transform:rotate(180deg); }
.add { margin:8px 0 -6px; color:var(--accent-text); font-size:12px; font-weight:600; }
.tier + .tier { border-top:1px solid var(--info-line); margin-top:14px; padding-top:14px; }
.discount { grid-column:1 / -1; container-type:inline-size; min-width:0; padding:15px 16px; border:1px solid var(--info-line); border-radius:10px; background:var(--info-bg); }
.controls { display:grid; grid-template-columns:minmax(90px, .75fr) minmax(232px, 1.25fr) auto; gap:16px; align-items:end; }
.combined { gap:0; background:var(--surface); border:1px solid var(--field-border); border-radius:8px; }
.combined input, .combined select { min-height:42px; border:0; flex:1; width:0; font-size:13px; }
.combined:has(input:focus-visible) { outline:2px solid var(--accent-text); outline-offset:-1px; }
.combined:has(input:focus-visible) input { outline:none; }
.combined select:focus-visible { background-color:var(--info-bg); }
.combined select:not([multiple]):not([size]) { flex:none; width:90px; border-radius:0 8px 8px 0; border-left:1px solid var(--line); padding-left:10px; padding-right:28px; }
.combined span { color:var(--muted); font-weight:500; font-size:14px; padding:0 12px 0 9px; }
.remove { font-size:12px; color:var(--muted); min-height:44px; justify-self:end; }
.summary, .field-error { margin:12px 0 0; font-size:13px; line-height:1.55; }
.summary { flex-wrap:wrap; gap:6px 14px; }
.summary svg { color:var(--muted); }
.saving { margin-left:auto; color:var(--success-text); }
.summary strong { font-size:15px; font-variant-numeric:tabular-nums; }
.field-error { color:var(--danger-text); }
@container (max-width:480px) {
  .controls { grid-template-columns:minmax(90px,1fr) minmax(216px,2fr) 36px; gap:10px; }
  .remove { width:36px; justify-content:center; }
  .remove span { display:none; }
  .summary span:first-child { width:100%; }
  .saving { margin-left:0; margin-right:auto; }
}
@container (max-width:365px) {
  .controls { grid-template-columns:1fr; }
  .remove { width:auto; min-height:34px; }
  .remove span { display:inline; }
}
@media(pointer:coarse) {
  .toggle { min-height:44px; margin-block:-12px; }
  .combined input, .combined select { font-size:16px; }
}
</style>
