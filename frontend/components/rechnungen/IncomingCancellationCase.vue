<template>
  <article class="storno-case">
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="loading" role="status">Stornovorgang wird geladen …</p>
    <template v-if="entry">
      <div class="heading"><h3>{{ entry.kind === 'partial' ? 'Teilgutschrift' : entry.state === 'review' ? 'Korrekturbeleg' : 'Lieferantenstorno' }}<template v-if="entry.invoice_number"> {{ entry.invoice_number }}</template></h3><span>{{ stateLabel }}</span></div>
      <p v-if="entry.amount"><strong>{{ invoiceMoney(entry.amount, entry.currency || '') }}</strong></p>
      <p class="reason">{{ entry.reason }}</p>
      <p v-if="entry.original_invoice_id"><NuxtLink :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + entry.original_invoice_id">Originalrechnung {{ entry.original_invoice_number || '#' + entry.original_invoice_id }} öffnen</NuxtLink></p>
      <p class="actions"><a v-if="entry.has_pdf" class="secondary-button" :href="base + '/document/pdf'">Original-PDF herunterladen</a><a v-if="entry.has_xml" class="secondary-button" :href="base + '/document/xml'">Original-XML herunterladen</a><button class="secondary-button" type="button" :disabled="busy" @click="load">Aktualisieren</button></p>
      <p v-if="entry.duplicate_of_id">Weiteres Original zu Stornovorgang #{{ entry.duplicate_of_id }}. Eine zweite Buchung wird nicht vorgenommen.</p>
      <details v-if="entry.metadata.posten?.length"><summary>Positionen und Prüfbericht</summary><RechnungenInvoiceDocumentPreview :metadata="entry.metadata" :report="entry.validation_report" /><EInvoiceValidationReport :report="entry.validation_report" compact /></details>
      <form v-if="entry.can_assign" @submit.prevent="assign">
        <h4>Originalrechnung zuordnen</h4>
        <div class="search"><label class="form-field">Rechnungsnummer oder Lieferant<input v-model="search" maxlength="100"></label><button class="secondary-button" type="button" :disabled="busy" @click="findCandidates">Suchen</button></div>
        <label class="form-field">Originalrechnung<select v-model="selectedId" required><option :value="null">Bitte wählen</option><option v-for="item in candidates" :key="item.id" :value="item.id">{{ item.invoice_number }} · {{ item.supplier_name }} · {{ invoiceMoney(item.amount, item.currency) }}</option></select></label>
        <label class="form-field">Art der Korrektur<select v-model="kind"><option value="partial">Teilgutschrift</option><option value="storno">Stornorechnung (vollständig)</option></select></label>
        <template v-if="!structured"><label class="form-field">Korrekturbetrag laut Original<input v-model="manualAmount" inputmode="decimal" required pattern="[0-9]+([,.][0-9]{1,2}0*)?"></label><label class="form-field">Währung<input v-model="manualCurrency" required maxlength="3" pattern="[A-Z]{3}"></label></template>
        <label v-if="!structured && kind === 'partial'" class="form-field">Belegnummer der Teilgutschrift<input v-model.trim="manualNumber" required maxlength="100"></label>
        <fieldset v-if="kind === 'partial' && candidate && candidate.allocations.length > 1">
          <legend>Korrekturbetrag nach betroffenen Budgets</legend>
          <label v-for="allocation in candidate.allocations" :key="allocation.id" class="form-field">{{ allocation.name }} · {{ invoiceMoney(allocation.amount, candidate.currency) }} im Original
            <input v-model="allocations[allocation.id]" inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,2}0*)?">
          </label>
        </fieldset>
        <p v-if="projected !== null && candidate" class="notice">{{ projected < 0 ? 'Ausgleich durch die Kasse' : 'Verbleibender Zahlbetrag' }} <strong>{{ invoiceMoney(Math.abs(projected), candidate.currency) }}</strong></p>
        <label class="form-field">Grundlage der Prüfung<textarea v-model="reason" required minlength="10" maxlength="2000" rows="3" /></label>
        <label class="check"><input v-model="reviewed" type="checkbox" required> Ich habe den Korrekturbeleg und die Zuordnung zur Originalrechnung geprüft.</label>
        <button class="primary-button" :disabled="busy || !reviewed || !selectedId">{{ kind === 'partial' ? 'Teilgutschrift übernehmen' : 'Vollstorno zuordnen' }}</button>
      </form>
      <form v-if="entry.can_confirm" @submit.prevent="confirm">
        <h4>Rückzahlung durch Kasse prüfen</h4>
        <template v-if="entry.original_paid">
          <p>Bitte den vollständigen Rückzahlungseingang von <strong>{{ invoiceMoney(entry.amount, entry.currency || '') }}</strong> im Konto prüfen. Bis zur Bestätigung bleibt die Budgetgutschrift ausstehend.</p>
          <label class="form-field">Buchungsdatum der Rückzahlung<input v-model="bookingDate" type="date" required></label>
        </template>
        <p v-else>Für das Original ist keine Zahlung dokumentiert. Die Kasse kann bestätigen, dass keine Rückzahlung erforderlich ist. Eine noch offene Budgetbindung wird dann freigegeben.</p>
        <label class="form-field">Prüfnachweis / Buchungsreferenz<textarea v-model="reason" required minlength="10" maxlength="2000" rows="3" /></label>
        <label class="check"><input v-model="confirmed" type="checkbox" required> {{ entry.original_paid ? 'Ich habe den vollständigen Rückzahlungseingang geprüft.' : 'Ich habe geprüft, dass das Original nicht bezahlt wurde und keine Rückzahlung erforderlich ist.' }}</label>
        <button class="primary-button" :disabled="busy || !confirmed">{{ entry.original_paid ? 'Rückzahlung bestätigen und Budget gutschreiben' : 'Prüfung ohne Rückzahlung abschließen' }}</button>
      </form>
      <p v-else-if="entry.state === 'refund_pending'" class="notice">Der Ausgleich ist bei der Kasse offen. <NuxtLink to="/rechnungen/stornos?view=cash">Offene Ausgleiche ansehen</NuxtLink></p>
      <p v-if="entry.state === 'refunded'" class="notice">Die Kasse hat den Rückzahlungseingang am {{ invoiceDate(entry.booking_date) }} bestätigt. Der Betrag wurde dem ursprünglichen Budget gutgeschrieben.</p>
    </template>
  </article>
</template>
<script setup lang="ts">
import { invoiceMoney, invoiceDate } from '~/utils/invoiceDisplay';
import type { IncomingCancellationCase } from '~/types/incomingCancellation';

interface Candidate { id: string; invoice_number: string; supplier_name: string; amount: string; currency: string; version: number;
  outstanding: string; refundable: string; allocations: { id: number; name: string; amount: string }[] }
const props = defineProps<{ caseId: string }>();
const emit = defineEmits<{ changed: [] }>();
const base = computed(() => `/api/v1/incoming-cancellations/${props.caseId}`);
const entry = ref<IncomingCancellationCase | null>(null), loading = ref(true), busy = ref(false), error = ref('');
const candidates = ref<Candidate[]>([]), selectedId = ref<string | null>(null), search = ref(''), reason = ref('');
const kind = ref<'partial' | 'storno'>('partial'), allocations = ref<Record<number, string>>({});
const reviewed = ref(false), confirmed = ref(false), manualAmount = ref(''), manualCurrency = ref('EUR');
const manualNumber = ref('');
const bookingDate = ref('');
const structured = computed(() => entry.value?.validation_report.status === 'gueltig' && !entry.value.validation_report.partial_profile);
const stateLabel = computed(() => ({ review: 'Zuordnung prüfen', applied: 'Übernommen', closed: 'Originalprozess beendet', refund_pending: 'Ausgleich offen', refunded: 'Budget gutgeschrieben', settled: 'Ausgeglichen', no_refund: 'Ohne Rückzahlung abgeschlossen', duplicate: 'Weiteres Original' }[entry.value?.state || ''] || 'Prüfung offen'));
const candidate = computed(() => candidates.value.find(item => item.id === selectedId.value));
const projected = computed(() => {
  const credit = Number((structured.value ? entry.value?.amount || '' : manualAmount.value).replace(',', '.'));
  if (!candidate.value || kind.value !== 'partial' || !(credit > 0) || credit >= Number(candidate.value.amount)) return null;
  return (Math.round(Number(candidate.value.outstanding) * 100) - Math.round(Number(candidate.value.refundable) * 100) - Math.round(credit * 100)) / 100;
});
watch(selectedId, () => {
  allocations.value = {};
  reviewed.value = false;
  if (candidate.value && entry.value?.amount) kind.value = Number(entry.value.amount) === Number(candidate.value.amount) ? 'storno' : 'partial';
});
function message(e: unknown) { const d = (e as { data?: { detail?: unknown } }).data?.detail; return typeof d === 'string' ? d : 'Der Vorgang konnte nicht abgeschlossen werden. Bitte neu laden und die Angaben prüfen.'; }
async function load() {
  loading.value = true; error.value = '';
  try {
    entry.value = await $fetch<IncomingCancellationCase>(base.value);
    confirmed.value = false; reviewed.value = false;
    manualAmount.value = entry.value.amount || ''; manualCurrency.value = entry.value.currency || 'EUR';
    manualNumber.value = entry.value.invoice_number || '';
    if (entry.value.can_assign) await findCandidates();
  } catch (e) { error.value = message(e); }
  finally { loading.value = false; }
}
async function findCandidates() {
  try {
    candidates.value = (await $fetch<{ items: Candidate[] }>(base.value + '/candidates', { query: { search: search.value } })).items;
    if (!search.value && candidates.value.length === 1) selectedId.value = candidates.value[0]!.id;
  }
  catch (e) { error.value = message(e); }
}
async function assign() {
  const candidate = candidates.value.find(c => c.id === selectedId.value);
  if (!entry.value?.can_assign || !candidate || busy.value) return;
  busy.value = true; error.value = '';
  try {
    await $fetch(base.value + '/assign', { method: 'POST', retry: 0, body: {
      version: entry.value.version, original_invoice_id: candidate.id, expected_invoice_version: candidate.version,
      confirmed_full: reviewed.value, review_reason: reason.value, kind: kind.value,
      ...(!structured.value && kind.value === 'partial' ? { correction_number: manualNumber.value } : {}),
      ...(kind.value === 'partial' && candidate.allocations.length > 1 ? { allocations: Object.fromEntries(
        Object.entries(allocations.value).filter(([, value]) => Number(value.replace(',', '.')) > 0).map(([id, value]) => [id, value.replace(',', '.')])) } : {}),
      ...(!structured.value ? { amount: manualAmount.value.replace(',', '.'), currency: manualCurrency.value } : {}),
    } });
    await load(); emit('changed');
  } catch (e) { error.value = message(e); }
  finally { busy.value = false; }
}
async function confirm() {
  const c = entry.value;
  if (!c?.can_confirm || busy.value) return;
  busy.value = true; error.value = '';
  try {
    await $fetch(base.value + '/confirm-refund', { method: 'POST', retry: 0, body: {
      version: c.version, expected_invoice_version: c.original_invoice_version, confirmed: confirmed.value,
      received: c.original_paid, reason: reason.value,
      ...(c.original_paid ? { amount: c.amount, booking_date: bookingDate.value } : {}),
    } });
    await load(); emit('changed');
  } catch (e) { error.value = message(e); }
  finally { busy.value = false; }
}
watch(() => props.caseId, load, { immediate: true });
</script>
<style scoped>
.storno-case{padding:20px;border:1px solid var(--line);border-radius:12px;margin:16px 0;overflow-wrap:anywhere}.heading,.actions,.search{display:flex;flex-wrap:wrap;align-items:center;gap:12px}.heading{justify-content:space-between}.heading h3{font-size:18px}.heading span{font-size:13px;color:var(--muted)}.storno-case p{margin:12px 0;line-height:1.65}.reason{white-space:pre-wrap}form{margin-top:22px;padding-top:20px;border-top:1px solid var(--line)}h4{font-size:16px;margin:0 0 12px}.form-field{display:grid;gap:7px;margin:14px 0}.form-field input,.form-field select,.form-field textarea{width:100%;min-width:0}.check{display:flex;gap:10px;align-items:flex-start;margin:18px 0}.check input{margin-top:5px}.search .form-field{flex:1;min-width:180px}.search button{align-self:end;margin-bottom:14px}summary{cursor:pointer;padding:12px 0}
</style>
