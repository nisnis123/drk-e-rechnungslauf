<script setup lang="ts">
import { documentError, defaultInvoiceIntroduction, newDocumentLine, type InvoiceTemplate, type TemplateData, type OutgoingSettings } from '~/services/outgoingDocument';
import type { Choice } from '~/components/AutocompleteChoice.vue';
import { MIN_PAYMENT_DAYS, paymentDaysError } from '~/utils/outgoingAmounts';
definePageMeta({ middleware: ['auth'] });
const { can } = useAccess();
const defaults = ref<OutgoingSettings>(), selected = ref<number | null>(null), editing = ref<InvoiceTemplate | null>(null);
const name = ref(''), budgetId = ref<number | null>(null), scope = ref('budget'), data = ref<TemplateData>();
const busy = ref(false), error = ref(''), notice = ref(''), deleting = ref(false), listKey = ref(0);
const paymentDaysInput = ref<HTMLInputElement | null>(null);
const paymentError = computed(() => paymentDaysError(data.value?.payment_days));
watchEffect(() => paymentDaysInput.value?.setCustomValidity(paymentError.value));
function fresh() { editing.value = null; selected.value = null; name.value = ''; budgetId.value = null; scope.value = can('issuer.manage') ? 'global' : 'budget'; data.value = { betreff: '', einleitung: defaultInvoiceIntroduction, waehrung: 'EUR', payment_days: defaults.value?.payment_days || 30, zahlungsbedingung_text: defaults.value?.payment_terms || '', posten: [newDocumentLine(1, defaults.value)] }; }
function pick(item: Choice) { const t = item as unknown as InvoiceTemplate; editing.value = t; name.value = t.name; budgetId.value = t.budget_id; scope.value = t.budget_id ? 'budget' : 'global'; data.value = structuredClone(toRaw(t.data)); deleting.value = false; }
async function save() {
  if (paymentError.value) { error.value = paymentError.value; paymentDaysInput.value?.reportValidity(); return; }
  busy.value = true; error.value = ''; notice.value = '';
  try { const t = await $fetch<InvoiceTemplate>(`/api/v1/outgoing/templates${editing.value ? '/' + editing.value.id : ''}`, { method: editing.value ? 'PUT' : 'POST', body: { name: name.value, budget_id: scope.value === 'budget' ? budgetId.value : null, revision: editing.value?.revision, data: data.value } }); editing.value = t; listKey.value++; notice.value = 'Vorlage gespeichert. Bereits erstellte Rechnungen bleiben unverändert.'; }
  catch (e) { error.value = documentError(e); } finally { busy.value = false; }
}
async function remove() {
  if (!editing.value) return; busy.value = true; error.value = '';
  try { await $fetch(`/api/v1/outgoing/templates/${editing.value.id}`, { method: 'DELETE', query: { revision: editing.value.revision } }); fresh(); listKey.value++; deleting.value = false; notice.value = 'Vorlage gelöscht. Bestehende Rechnungen bleiben erhalten.'; }
  catch (e) { error.value = documentError(e); } finally { busy.value = false; }
}
onMounted(async () => { try { defaults.value = (await $fetch<{ settings: OutgoingSettings }>('/api/v1/outgoing/settings', { query: { for_editor: true } })).settings; fresh(); } catch (e) { error.value = documentError(e); } });
</script>
<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Ausgangsrechnungen</p><h1 class="page-title">Rechnungsvorlagen</h1></div>
      <template #description><p class="page-description">Wiederkehrende Leistungen mit Einleitung, Positionen und Zahlungsbedingungen vorbereiten.</p></template>
      <template #actions><button v-if="can('templates.manage')" class="secondary-button" @click="fresh">Neue Vorlage</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <section class="surface-card card"><AutocompleteChoice :key="listKey" v-model="selected" label="Vorlage suchen und öffnen" endpoint="/api/v1/outgoing/templates" resolve-url="/api/v1/outgoing/templates" @select="pick" /></section>
    <form v-if="data && (editing || can('templates.manage'))" class="surface-card card" @submit.prevent="save"><fieldset :disabled="busy || (editing ? !editing.can_manage : !can('templates.manage'))">
      <h2 class="section-title">{{ editing ? 'Vorlage bearbeiten' : 'Neue Vorlage' }}</h2>
      <p v-if="editing && !editing.can_manage" class="subtle">Diese Vorlage kann von der Vereinsverwaltung oder den zuständigen Budgetverantwortlichen bearbeitet werden.</p>
      <div class="field-grid"><label class="form-field">Name<input v-model="name" required maxlength="100"></label><label class="form-field">Geltungsbereich<select v-model="scope"><option :disabled="!can('issuer.manage')" value="global">Gesamter Verein</option><option value="budget">Ein Budget</option></select></label>
        <template v-if="scope === 'budget'">
          <div v-if="editing?.budget_id && editing.budget_id === budgetId && !editing.budget_bookable" class="form-field">
            <strong>Budget B{{ budgetId }} · Nicht mehr buchbar</strong>
            <span class="subtle">Bei neuen Rechnungen wird dieses Budget nicht übernommen.</span>
            <button v-if="editing.can_manage" type="button" class="secondary-button" @click="budgetId = null">Budget wechseln</button>
          </div>
          <AutocompleteChoice
            v-else :key="editing?.id" v-model="budgetId" kind="budget" placeholder="Budgetname oder B-Nummer …" label="Budget" required
            endpoint="/api/v1/outgoing/template-budgets" resolve-url="/api/v1/outgoing/template-budgets" />
        </template>
        <label class="form-field">Betreff<input v-model="data.betreff" maxlength="500"></label><label class="form-field">Währung<input v-model="data.waehrung" required pattern="[A-Z]{3}" maxlength="3"></label>
      </div>
      <label class="form-field">Anrede und Einleitung (optional)
        <textarea v-model="data.einleitung" rows="6" maxlength="5000" :placeholder="defaultInvoiceIntroduction" />
        <span class="subtle">Wird in neue Rechnungen übernommen und erscheint vor den Positionen im PDF sowie in der E-Rechnung. Eine persönliche Anrede können Sie anschließend in der einzelnen Rechnung anpassen.</span>
      </label>
      <RechnungenDocumentLines v-model="data.posten" :defaults="defaults" :currency="data.waehrung" />
      <label class="form-field">Zahlungsziel in Tagen
        <input ref="paymentDaysInput" v-model.number="data.payment_days" type="number" :min="MIN_PAYMENT_DAYS" max="365" step="1" required :aria-invalid="!!paymentError" :aria-describedby="paymentError ? 'payment-hint payment-error' : 'payment-hint'">
        <span id="payment-hint" class="subtle">Mindestens {{ MIN_PAYMENT_DAYS }} Tage nach Rechnungsdatum. Bitte die Zahlungsbedingungen passend dazu formulieren.</span>
        <span v-if="paymentError" id="payment-error" class="field-error" role="alert">{{ paymentError }}</span>
      </label><label class="form-field">Zahlungsbedingungen<textarea v-model="data.zahlungsbedingung_text" required maxlength="500" rows="3" /></label>
      <div class="actions"><button class="primary-button">Vorlage speichern</button><button v-if="editing" type="button" class="secondary-button" @click="deleting = true">Vorlage löschen</button></div>
      <div v-if="deleting" class="error-box"><p>Diese Vorlage löschen? Bereits erstellte Rechnungen bleiben erhalten.</p><button type="button" class="secondary-button" @click="deleting = false">Abbrechen</button> <button type="button" class="primary-button" @click="remove">Löschen bestätigen</button></div>
    </fieldset></form>
  </div>
</template>
<style scoped>
.field-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}@media(max-width:700px){.field-grid{grid-template-columns:minmax(0,1fr)}}
.card{padding:24px;margin-bottom:22px}.card fieldset{border:0;padding:0;display:grid;gap:20px;min-width:0}.actions{display:flex;gap:12px;flex-wrap:wrap}.notice{padding:16px;background:var(--surface-subtle);border-radius:8px}.error-box{white-space:pre-line}
</style>
