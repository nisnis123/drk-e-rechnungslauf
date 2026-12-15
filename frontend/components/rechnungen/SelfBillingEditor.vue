<script setup lang="ts">
import { documentBlob, documentError, newDocumentLine, type GeneratedDocument } from '~/services/outgoingDocument';
import type { Choice } from '~/components/AutocompleteChoice.vue';
import type { SelfBillingOptions } from '~/types/selfBilling';
import type { DocumentValidationReport } from '~/types/documentValidation';
import { documentBudgetAllocation } from '~/utils/budgetDistribution';
import { ibanError } from '~/utils/incomingValidation';
import { documentLineIssues } from '~/utils/documentFieldValidation';
import { invoiceApiIssues, useInvoiceFormValidation, type InvoiceFieldIssue } from '~/composables/useInvoiceFormValidation';

const props = defineProps<{ options: SelfBillingOptions }>();
const api = useApi();
const endpoint = '/api/v1/self-billing';
const taxDefaults = props.options.tax_defaults ?? undefined;
const lines = ref([newDocumentLine(1, taxDefaults)]);
const multipleBudgets = ref(false);
const sectionBudgets = ref<Record<string, number | null>>({});
const supplierContact = ref<number | null>(null);
const supplierPreference = ref<{ name: string; email: string; extra: boolean; format?: string | null }>();
const form = reactive({
  budget_id: null as number | null, format: 'zugferd' as 'zugferd' | 'xrechnung', buyer_reference: '',
  subject: '', service_start: '', service_end: '', due_date: props.options.due_date || '',
  notes: '',
  supplier: {
    lieferant_name: '', lieferant_adresszusatz: '', lieferant_adresse: '', lieferant_plz: '', lieferant_ort: '', lieferant_land: 'DE',
    lieferant_email: '', lieferant_kontakt_name: '', lieferant_telefon: '', ust_idnr: '', steuernummer: '', iban: '', kontoname: '',
  },
});
type Preview = GeneratedDocument & { number: string; amount: string; pdf_sha256: string; xml_sha256: string };
const preview = ref<Preview>();
const failedReport = ref<DocumentValidationReport>();
const pdf = shallowRef<Blob>();
const pdfUrl = ref('');
const busy = ref<'preview' | 'save'>();
const error = ref('');
const previewOpen = ref(false);
const formElement = ref<HTMLFormElement | null>(null);
const previewTrigger = ref<HTMLButtonElement>();
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
const validation = useInvoiceFormValidation(formElement, () => {
  const issues = documentLineIssues(lines.value);
  const invalidBank = ibanError(form.supplier.iban);
  if (invalidBank) issues.push({ field: 'iban', message: invalidBank });
  if (!form.supplier.steuernummer && !form.supplier.ust_idnr) {
    issues.push({ field: 'steuernummer', message: 'Bitte eine Steuernummer oder USt-ID angeben.' });
  }
  return issues;
});
let reservation: string | undefined;
let disposed = false;

function useSupplier(item: Choice) {
  const contact = item.data as Record<string, string | null>;
  for (const field of ['name', 'adresszusatz', 'adresse', 'plz', 'ort', 'land', 'email'] as const) {
    form.supplier[`lieferant_${field}`] = contact[`kunde_${field}`] || '';
  }
  const preference = item.delivery_preference as import('~/utils/invoiceDispatch').DeliveryPreference | null;
  if (preference?.format) form.format = preference.format;
  else if (supplierPreference.value?.format === form.format) form.format = 'zugferd';
  supplierPreference.value = { name: form.supplier.lieferant_name, email: form.supplier.lieferant_email,
    extra: preference?.include_additional_file ?? false, format: preference?.format };
  form.supplier.ust_idnr = contact.kunde_ust_idnr || '';
  // These payment and tax details must refer to the newly selected party.
  form.supplier.steuernummer = '';
  form.supplier.iban = '';
  form.supplier.kontoname = '';
  form.supplier.lieferant_kontakt_name = '';
  form.supplier.lieferant_telefon = '';
}

function command() {
  const { buyer_reference, notes, supplier, ...required } = form;
  return {
    ...required,
    include_additional_file: !!supplierPreference.value?.extra &&
      supplierPreference.value.name === supplier.lieferant_name && supplierPreference.value.email === supplier.lieferant_email,
    reservation: reservation ??= crypto.randomUUID(),
    revision: props.options.revision,
    buyer_reference: buyer_reference.trim() || null,
    notes: notes.trim() || null,
    supplier: Object.fromEntries(Object.entries(supplier).map(([field, text]) => [field, text.trim() || null])),
    lines: lines.value.map((line, index) => ({ ...line, positionsnummer: String(index + 1) })),
    budget_distribution: multipleBudgets.value ? documentBudgetAllocation(lines.value, sectionBudgets.value, form.budget_id) : null,
  };
}
function clearPreview() {
  previewOpen.value = false;
  preview.value = undefined;
  failedReport.value = undefined;
  if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value);
  pdf.value = undefined;
  pdfUrl.value = '';
}
watch([form, lines, multipleBudgets, sectionBudgets], () => {
  clearPreview();
  if (!busy.value) void validation.refresh();
}, { deep: true });
watch(() => form.budget_id, () => { reservation = undefined; });
onBeforeUnmount(() => { disposed = true; clearPreview(); });
const money = (amount: string) => new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(Number(amount));
async function closePreview() {
  previewOpen.value = false;
  await nextTick();
  previewTrigger.value?.focus();
}

async function generate() {
  if (busy.value) return;
  error.value = '';
  if (preview.value) { previewOpen.value = true; return; }
  if (!validation.validate()) return;
  clearPreview();
  busy.value = 'preview';
  let issues: InvoiceFieldIssue[] = [];
  try {
    const result = await api.post<Preview>(endpoint + '/preview', command());
    if (disposed) return;
    pdf.value = documentBlob(result.pdf_base64, 'application/pdf');
    pdfUrl.value = URL.createObjectURL(pdf.value);
    preview.value = result;
    previewOpen.value = true;
  } catch (issue) {
    issues = invoiceApiIssues(issue);
    if (!issues.length) error.value = issue instanceof Error ? issue.message : documentError(issue);
    failedReport.value = (issue as { data?: { detail?: { pruefbericht?: DocumentValidationReport } } }).data?.detail?.pruefbericht;
    if (error.value.includes('Belegdatum')) reservation = undefined;
  } finally {
    busy.value = undefined;
    if (issues.length && !disposed) {
      await nextTick();
      validation.validate(issues);
    }
  }
}

async function submit() {
  if (!preview.value || busy.value) return;
  const { pdf_sha256, xml_sha256 } = preview.value;
  error.value = '';
  busy.value = 'save';
  let issues: InvoiceFieldIssue[] = [];
  try {
    const saved = await api.post<{ id: string }>(endpoint + '/invoices', { ...command(), pdf_sha256, xml_sha256 });
    await navigateTo('/rechnungen/RechnungseingangEinzelansicht?id=' + saved.id);
  } catch (issue) {
    issues = invoiceApiIssues(issue);
    if (issues.length) clearPreview();
    else error.value = documentError(issue);
    if ((issue as { statusCode?: number }).statusCode === 409) {
      if (error.value.includes('Belegdatum')) reservation = undefined;
      clearPreview();
    }
  } finally {
    busy.value = undefined;
    if (issues.length && !disposed) {
      await nextTick();
      validation.validate(issues);
    }
  }
}
</script>

<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Ausgangsrechnungen · Sonderfall</p>
        <h1 class="page-title">Gutschrift nach § 14 UStG</h1>
      </div>
      <template #description><p class="page-description">Leistungen abrechnen und zur Auszahlung einreichen.</p></template>
      <template #actions><NuxtLink class="secondary-button" to="/rechnungen/NeueRechnung">Zur Rechnungserstellung</NuxtLink></template>
    </WorkspacePageHeader>
    <p v-if="!options.buyer" class="error-box" role="alert">Für die Gutschrift müssen zuerst die eigenen Daten unter Administration → Rechnungssteller eingerichtet werden.</p>
    <form v-else ref="formElement" class="editor" novalidate @submit.prevent="generate" @input="validation.refresh" @change="validation.refresh">
      <fieldset class="editor-fields" :disabled="!!busy">
        <section class="surface-card fields-card">
          <div class="party-heading">
            <div><h2>Leistungserbringer</h2><p class="subtle">Empfängt die Gutschrift und die Auszahlung.</p></div>
            <div class="buyer"><strong>Aussteller und Leistungsempfänger</strong><span>{{ options.buyer.name }} · {{ options.buyer.adresse }} · {{ options.buyer.plz }} {{ options.buyer.ort }}</span></div>
          </div>
          <AutocompleteChoice v-model="supplierContact" label="Aus dem Adressbuch übernehmen" endpoint="/api/v1/outgoing/recipients" resolve-url="/api/v1/outgoing/recipients" placeholder="Name eingeben …" @select="useSupplier" />
          <div class="form-grid">
            <label class="form-field">Vollständiger Name oder Firma<input v-model.trim="form.supplier.lieferant_name" name="lieferant_name" required maxlength="200"></label>
            <label class="form-field">Abteilung / Adresszusatz<input v-model.trim="form.supplier.lieferant_adresszusatz" name="lieferant_adresszusatz" maxlength="250"></label>
            <label class="form-field wide">Straße und Hausnummer<input v-model.trim="form.supplier.lieferant_adresse" name="lieferant_adresse" required maxlength="250"></label>
            <label class="form-field">Postleitzahl<input v-model.trim="form.supplier.lieferant_plz" name="lieferant_plz" required maxlength="20"></label>
            <label class="form-field">Ort<input v-model.trim="form.supplier.lieferant_ort" name="lieferant_ort" required maxlength="100"></label>
            <label class="form-field">Ländercode<input v-model.trim="form.supplier.lieferant_land" name="lieferant_land" required maxlength="2" pattern="[A-Z]{2}"></label>
            <label class="form-field">Steuernummer<input v-model.trim="form.supplier.steuernummer" name="steuernummer" :required="!form.supplier.ust_idnr" maxlength="50"></label>
            <label class="form-field">USt-ID<input v-model.trim="form.supplier.ust_idnr" name="ust_idnr" maxlength="50"></label>
            <label class="form-field wide">E-Mail des Leistungserbringers<input v-model.trim="form.supplier.lieferant_email" name="lieferant_email" type="email" :required="form.format === 'xrechnung'" maxlength="254"></label>
            <template v-if="form.format === 'xrechnung'">
              <label class="form-field">Ansprechpartner<input v-model.trim="form.supplier.lieferant_kontakt_name" name="lieferant_kontakt_name" required maxlength="100"></label>
              <label class="form-field">Telefon<input v-model.trim="form.supplier.lieferant_telefon" name="lieferant_telefon" required type="tel" maxlength="50"></label>
            </template>
            <label class="form-field wide">IBAN für die Auszahlung<input v-model.trim="form.supplier.iban" name="iban" required maxlength="50"></label>
            <label class="form-field wide">Kontoinhaber<input v-model.trim="form.supplier.kontoname" name="kontoname" required maxlength="200"></label>
          </div>
        </section>
        <section class="surface-card fields-card">
          <h2>Leistung und Auszahlung</h2>
          <div class="form-grid">
            <label class="form-field wide">Betreff<input v-model.trim="form.subject" name="subject" required maxlength="500" placeholder="Z. B. Sanitätsdienst beim Stadtfest"></label>
            <BudgetChoice v-model="form.budget_id" data-invoice-field="budget_id" label="Ausgabenbudget" class="wide" required />
            <label class="check wide"><input v-model="multipleBudgets" type="checkbox"> Mehrere Budgets</label>
            <label class="form-field">Leistungsbeginn<input v-model="form.service_start" name="service_start" type="date" :max="today" required @change="form.service_end ||= form.service_start"></label>
            <label class="form-field">Leistungsende<input v-model="form.service_end" name="service_end" type="date" :min="form.service_start || undefined" :max="today" required></label>
            <label class="form-field">Auszahlung fällig am<input v-model="form.due_date" name="due_date" type="date" :min="today" required></label>
            <label class="form-field">Belegformat<select v-model="form.format" name="format"><option value="zugferd">ZUGFeRD (PDF mit eingebetteter XML)</option><option value="xrechnung">XRechnung (XML mit PDF-Leseansicht)</option></select></label>
            <label v-if="form.format === 'xrechnung'" class="form-field">Käuferreferenz / Leitweg-ID<input v-model.trim="form.buyer_reference" name="buyer_reference" required maxlength="100"></label>
            <label class="form-field wide">Interne Notiz<textarea v-model.trim="form.notes" name="notes" maxlength="2000" rows="2" /></label>
          </div>
          <RechnungenOutgoingInvoiceSections v-model="lines" v-model:budgets="sectionBudgets" :standard-budget="form.budget_id" :multiple-budgets="multipleBudgets" :income-budget="false" currency="EUR" :defaults="taxDefaults" />
        </section>
      </fieldset>
      <p v-if="error && !previewOpen" class="error-box" role="alert">{{ error }}</p>
      <EInvoiceValidationReport v-if="failedReport" :report="failedReport" context="outgoing" />
      <p class="subtle agreement-hint">Die Abrechnung per Gutschrift setzt eine vorherige Vereinbarung mit dem Leistungserbringer voraus.</p>
      <div class="actions">
        <button ref="previewTrigger" class="primary-button" type="submit" :disabled="!!busy">{{ busy === 'preview' ? 'Gutschrift wird geprüft …' : preview ? 'Geprüfte Gutschrift öffnen' : 'Gutschrift prüfen und ansehen' }}</button>
      </div>
      <RechnungenInvoiceFormErrors :validation="validation" />
    </form>
    <RechnungenInvoicePreviewDialog
      v-if="previewOpen && preview && pdf" :title="`Geprüfte Gutschrift ${preview.number}`" :pdf="pdf" :pdf-url="pdfUrl"
      :pdf-name="`Gutschrift_${preview.number.replaceAll('/', '_')}.pdf`" :busy="!!busy" @close="closePreview"
    >
      <template #subtitle><p class="subtle">Auszahlungsbetrag {{ money(preview.amount) }}</p></template>
      <EInvoiceValidationReport :report="preview.pruefbericht" context="outgoing" />
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      <template #actions><button type="button" class="primary-button" :disabled="!!busy" @click="submit">{{ busy === 'save' ? 'Gutschrift wird eingereicht …' : 'Zur Auszahlung einreichen' }}</button></template>
    </RechnungenInvoicePreviewDialog>
  </div>
</template>

<style scoped>
.editor,.editor-fields{display:grid;gap:16px;min-width:0}.editor-fields{margin:0;padding:0;border:0}
.fields-card{min-width:0;display:grid;gap:16px;padding:clamp(16px,3vw,24px)}
.fields-card h2{font-size:18px;margin:0}.fields-card p{margin:4px 0 0}
.party-heading{display:flex;align-items:start;justify-content:space-between;gap:14px;flex-wrap:wrap}
.buyer{display:grid;gap:3px;padding:10px 12px;border-radius:8px;background:var(--surface-subtle);font-size:13px}
.form-grid{display:grid;gap:12px;grid-template-columns:repeat(2,minmax(0,1fr))}.form-field{margin:0}.wide{grid-column:span 2}
.check{display:flex;align-items:baseline;gap:8px}.actions{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}.agreement-hint{margin:0}
.error-box{white-space:pre-line}
@media(max-width:600px){.form-grid{grid-template-columns:minmax(0,1fr)}.wide{grid-column:auto}}
</style>
