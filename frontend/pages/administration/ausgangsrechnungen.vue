<script setup lang="ts">
import { documentError, type OutgoingSettings } from '~/services/outgoingDocument';
import { MIN_PAYMENT_DAYS, paymentDaysError } from '~/utils/outgoingAmounts';
definePageMeta({ middleware: ['auth'] });
const config = ref<{ revision: number; settings: OutgoingSettings }>();
const error = ref(''), notice = ref(''), busy = ref(false);
const paymentDaysInput = ref<HTMLInputElement | null>(null);
const paymentError = computed(() => paymentDaysError(config.value?.settings.payment_days));
watchEffect(() => paymentDaysInput.value?.setCustomValidity(paymentError.value));
const numbers = ref<{ number: string; budget_id: number; invoice_id: string | null; created_at: string }[]>([]);
async function load() {
  busy.value = true; error.value = '';
  try { config.value = await $fetch<{ revision: number; settings: OutgoingSettings }>('/api/v1/outgoing/settings'); numbers.value = (await $fetch<{ items: typeof numbers.value }>('/api/v1/outgoing/numbers')).items; }
  catch (e) { error.value = documentError(e); } finally { busy.value = false; }
}
async function save() {
  if (paymentError.value) { error.value = paymentError.value; paymentDaysInput.value?.reportValidity(); return; }
  busy.value = true; error.value = ''; notice.value = '';
  try { config.value = await $fetch<{ revision: number; settings: OutgoingSettings }>('/api/v1/outgoing/settings', { method: 'PUT', body: config.value }); notice.value = 'Vorgaben für neue Rechnungen und Rechnungsvorlagen gespeichert.'; }
  catch (e) { error.value = documentError(e); } finally { busy.value = false; }
}
function taxChanged() { if (!config.value) return; const s = config.value.settings; if (s.tax_category !== 'S') s.tax_rate = '0'; s.exemption_reason = ['S', 'Z'].includes(s.tax_category) ? null : ''; }
onMounted(load);
</script>
<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Vereinsweite Vorgaben</p><h1 class="page-title">Ausgangsrechnungen</h1></div>
      <template #description><p class="page-description">Nummernkreis, Steuerbehandlung und Zahlungsziel für neue Rechnungen.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="load">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <form v-if="config" class="surface-card settings" @submit.prevent="save"><fieldset :disabled="busy">
      <h2 class="section-title">Automatische Rechnungsnummer</h2>
      <label class="form-field">Format<input v-model="config.settings.number_format" required maxlength="65"></label>
      <p class="subtle">Platzhalter: {year} = Jahr, {budget} = eindeutige Budget-ID (z. B. B12), {month} = Monat, {seq} = fortlaufende Nummer mit mindestens vier Ziffern. {seq} ist verpflichtend. Der vereinsweite Zähler wird nicht zurückgesetzt. Beispiel: 2026-B12-10-0001.</p>
      <h2 class="section-title">Steuer und Zahlung</h2><div class="field-grid">
        <label class="form-field">Standard-Steuerkategorie<select v-model="config.settings.tax_category" @change="taxChanged"><option value="E">Steuerbefreit</option><option value="Z">Nullsteuersatz</option><option value="S">Steuerpflichtig</option><option value="AE">Reverse Charge</option><option value="K">Innergemeinschaftlich</option><option value="G">Ausfuhr</option><option value="O">Nicht steuerbar</option></select></label>
        <label v-if="config.settings.tax_category !== 'E'" class="form-field">Umsatzsteuer in %<input v-model="config.settings.tax_rate" type="number" min="0" max="100" step="0.01" required :readonly="config.settings.tax_category !== 'S'"></label>
        <RechnungenTaxReasonSelect v-if="!['S', 'Z'].includes(config.settings.tax_category)" v-model="config.settings.exemption_reason" :category="config.settings.tax_category" />
        <label class="form-field">Zahlungsziel in Tagen
          <input ref="paymentDaysInput" v-model.number="config.settings.payment_days" type="number" :min="MIN_PAYMENT_DAYS" max="365" step="1" required :aria-invalid="!!paymentError" :aria-describedby="paymentError ? 'payment-hint payment-error' : 'payment-hint'">
          <span id="payment-hint" class="subtle">Mindestens {{ MIN_PAYMENT_DAYS }} Tage ab Versand. Der Standardtext für neue Rechnungen wird aus der jeweiligen Frist erzeugt.</span>
          <span v-if="paymentError" id="payment-error" class="field-error" role="alert">{{ paymentError }}</span>
        </label>
      </div>
      <label class="form-field">Zahlungstext für neue Rechnungsvorlagen<textarea v-model="config.settings.payment_terms" required maxlength="500" rows="3" /></label>
      <button class="primary-button">{{ busy ? 'Wird gespeichert …' : 'Vorgaben speichern' }}</button>
    </fieldset></form>
    <section class="surface-card settings"><h2 class="section-title">Nummernregister · letzte 50 Reservierungen</h2><p class="subtle">Eine reservierte Nummer wird nie wiederverwendet. „Unbenutzt“ kennzeichnet eine Vorschau, zu der noch keine Rechnung gespeichert wurde.</p><ul class="number-list"><li v-for="n in numbers" :key="n.number"><strong>{{ n.number }}</strong><span>{{ n.invoice_id ? 'Rechnung #' + n.invoice_id : 'Unbenutzt' }}</span><time>{{ new Date(n.created_at).toLocaleString('de-DE') }}</time></li></ul><p v-if="!numbers.length">Noch keine Nummern reserviert.</p></section>
  </div>
</template>
<style scoped>
.field-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}@media(max-width:700px){.field-grid{grid-template-columns:minmax(0,1fr)}}
.settings{padding:24px;margin-bottom:22px;display:grid;gap:16px}.settings fieldset{border:0;padding:0;display:grid;gap:18px;min-width:0}.settings button{justify-self:start}.number-list{list-style:none;padding:0}.number-list li{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;border-top:1px solid var(--line);padding:12px 0}.notice{padding:16px;background:var(--surface-subtle);border-radius:8px}.error-box{white-space:pre-line}
</style>
