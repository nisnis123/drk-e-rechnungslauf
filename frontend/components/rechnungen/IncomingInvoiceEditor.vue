<template>
  <div class="workspace-page incoming-editor">
    <RechnungenIntakeHeader
      ref="intakeHeader" v-model="duplicates.decision" :state="headerState"
      :current="form" :editing="!!invoiceId" :progress="busy ? progress : ''"
      @focus="focusField" @discard="discardDraft" @retry="duplicates.refresh"
      @rules="perform('Erfassungsregeln werden geladen.', () => loadRequirements(invoiceId))" />
    <div class="intake-layout">
    <section class="surface-card card document-column">
      <h2 class="section-title">1. Belegoriginal</h2>
      <label
        v-if="!invoiceId" v-show="!file" class="original-drop" :class="{ dragging }"
        @dragover.prevent="dragOver" @dragleave="dragging = false" @drop.prevent="dropFile">
        <input
          ref="fileInput" type="file" accept=".pdf,.xml,application/pdf,application/xml,text/xml"
          aria-label="Datei auswählen" aria-describedby="original-format" :disabled="busy || !draft.ready.value" @change="selectFile">
        <span class="upload-icon"><AppIcon name="upload" /></span>
        <strong>{{ dragging ? 'Datei hier ablegen' : 'Rechnung hierher ziehen' }}</strong>
        <span id="original-format">PDF oder XML · bis 10 MiB</span>
        <span class="secondary-button">Datei auswählen</span>
      </label>
      <RechnungenOriginalPreview
        v-if="preview && originalUrl" :url="originalUrl" :filename="preview.filename" :pdf="hasPdf"
        :structured="preview.structured" :can-replace="!invoiceId" :can-read-text="canReadText" :busy="busy"
        @replace="fileInput?.click()" @recognize="readText" />
      <div v-else-if="file" class="original">
        <strong>{{ file.name }}</strong>
        <button type="button" class="secondary-button" :disabled="busy" @click="fileInput?.click()">Datei wechseln</button>
        <button type="button" class="secondary-button" :disabled="busy" @click="checkFile()">Original erneut prüfen</button>
      </div>
      <RechnungenInvoicePositionTable v-if="xmlOnly" class="spacing" :metadata="metadata || {}" show-totals />
    </section>
    <div v-if="preview">
      <fieldset class="surface-card card kind-card" :disabled="busy">
        <RechnungenIncomingDocumentKind
          :model-value="kind" :fixed="kindRules.fixed" :allow-reference="kindRules.allowReference" :allow-standalone="kindRules.allowStandalone"
          :locked="!!invoiceId" @update:model-value="changeKind" />
      </fieldset>
      <RechnungenIncomingCancellationIntake v-if="kind === 'correction' && file && !invoiceId" :key="file.name + ':' + file.lastModified" :file="file" :budget-id="budgetId" />
    <form v-else-if="kind !== 'correction'" novalidate @submit.prevent="save">
      <fieldset :disabled="busy">
        <section class="surface-card card">
          <div class="fields-heading"><h2 class="section-title">2. Angaben mit dem Original abgleichen</h2><span>* Pflichtfeld</span></div>
          <template v-if="canReadText">
            <p v-if="aiNotice" class="notice" role="status">{{ aiNotice }}</p>
            <div v-if="ibanCheck?.status === 'invalid'" ref="bankAlert" tabindex="-1" class="error-box" role="alert"><strong>KI-IBAN nicht übernommen: {{ ibanCheck.candidate }}</strong><ul><li v-for="issue in ibanCheck.issues" :key="issue.code">{{ issue.message }}</li></ul></div>
            <p v-else-if="ibanCheck?.status === 'valid'" class="notice">KI-IBAN: Prüfsumme gültig und im Dokumenttext gefunden. Bitte weiterhin mit bekannten Lieferantendaten abgleichen.</p>
            <section v-if="aiSuggestions && !preview?.structured" class="ai-suggestions"><h3>KI-Vorschläge (experimentell)</h3><dl class="metadata"><template v-for="(value, key) in aiSuggestions" :key="key"><dt>{{ aiLabels[key] || key }}</dt><dd>{{ value }}</dd></template></dl><button class="secondary-button" type="button" :disabled="busy" @click="acceptSuggestions">Nur leere Felder ergänzen</button><p class="subtle">Vor dem Speichern jeden Vorschlag mit dem Original vergleichen. Bereits erfasste Werte bleiben erhalten.</p></section>
            <details v-if="ocrText"><summary>Erkannten Text anzeigen</summary><pre class="ocr-text">{{ ocrText }}</pre></details>
          </template>
          <div class="field-grid">
            <template v-for="field in inputFields" :key="field.key">
              <RechnungenIncomingDiscount
                v-if="field.key === 'due_date' && canEnterDiscount" v-model="discount" v-model:due="form.due_date"
                prefix="incoming-" :form="form" :errors="fieldErrors" :required="required(field.key)"
                @update:model-value="reviewed = false; delete fieldErrors.manual_discount"
                @update:due="reviewed = false; delete fieldErrors.due_date" />
              <label v-else class="form-field" :for="'incoming-' + field.key">{{ field.key === 'payment_amount' && canEnterDiscount && discount.some(tier => tier.percent) ? 'Zahlbetrag vor Skonto' : intakeLabel(field.key, field.label, supplierCredit) }}{{ required(field.key) || (supplierCredit && field.key === 'supplier_name') ? ' *' : ' (optional)' }}
                <input :id="'incoming-' + field.key" v-model="form[field.key]" :type="field.type || 'text'" :inputmode="field.decimal ? 'decimal' : undefined" :required="required(field.key)" :maxlength="field.max || 100" :aria-invalid="!!fieldErrors[field.key]" :aria-describedby="fieldErrors[field.key] ? 'error-' + field.key : undefined" autocomplete="off" @input="payable.input(field.key); reviewed = false" @blur="checkField(field.key)">
                <span v-if="fieldErrors[field.key]" :id="'error-' + field.key" class="field-error">{{ fieldErrors[field.key] }}</span>
              </label>
            </template>
          </div>
          <label class="form-field spacing">USt-IdNr. des Ausstellers (optional)
            <input id="incoming-vat_id" v-model="issuerVat" maxlength="50" @input="reviewed = false; delete fieldErrors.vat_id">
            <small v-if="supplierCredit">Für Verrechnungen müssen USt-IdNr. oder vollständige Anschrift der Gegenpartei übereinstimmen.</small>
          </label>
          <RechnungenIncomingCorrections :corrections="corrections" />
          <RechnungenIncomingPaymentChoice v-if="canUseDebit" v-model="paymentMethod" :hint="preview.direct_debit_hint" @update:model-value="reviewed = false" />
          <p v-else-if="kind === 'invoice'" class="subtle" role="status">Bei Skonto erhält die Kasse nach Freigabe den Auftrag zur Überweisung.</p>
          <p class="subtle">Kontoverbindung mit bekannten Lieferantendaten abgleichen. Eine technische Konformitätsprüfung bestätigt weder den Absender noch die Berechtigung einer Forderung.</p>
          <RechnungenInvoiceDocumentPreview v-if="metadata && Object.keys(metadata).length" :metadata="metadata" :report="preview.pruefbericht" :hide-positions="xmlOnly" />
          <details v-if="preview.structured && metadata">
            <summary>Weitere ausgelesene Angaben</summary>
            <dl class="metadata"><template v-for="(value, key) in metadata" :key="key"><template v-if="value !== null && metadataLabels[key]">
              <dt>{{ metadataLabels[key] }}</dt><dd>{{ value }}</dd>
            </template></template></dl>
            <p v-if="Array.isArray(metadata.posten)">{{ metadata.posten.length }} Positionen bleiben vollständig im XML-Original und in den gespeicherten Quelldaten erhalten.</p>
          </details>
        </section>
        <section class="surface-card card">
          <h2 class="section-title">3. Zuordnung und Prüfung</h2>
          <div id="incoming-budget_id" tabindex="-1">
            <BudgetChoice v-model="budgetId" :income="supplierCredit" required @update:model-value="reviewed = false; delete fieldErrors.budget_id" />
            <p v-if="fieldErrors.budget_id" class="field-error">{{ fieldErrors.budget_id }}</p>
            <p v-if="!invoiceId && preview.rule_budget_id && budgetId === preview.rule_budget_id" class="subtle" role="status">Durch eine Zuordnungsregel vorausgewählt. Sie können das Budget ändern.</p>
            <p v-else-if="!budgetId && preview.rule_conflict" class="subtle" role="status">Die Regeln verweisen auf unterschiedliche Budgets. Bitte wählen Sie das Budget manuell aus.</p>
          </div>
          <BudgetImpactPreview v-if="!multipleBudgets && !supplierCredit" :budget-id="budgetId" :amount="form.amount" :invoice-id="invoiceId" :currency="form.currency" />
          <label class="check spacing"><input v-model="multipleBudgets" type="checkbox" @change="reviewed = false; delete fieldErrors.budget_distribution"> Mehrere Budgets</label>
          <div v-if="multipleBudgets" id="incoming-budget_distribution" tabindex="-1">
            <RechnungenIncomingBudgetDistribution v-model="budgetDistribution" :standard-budget="budgetId" :total="form.amount" :currency="form.currency" :metadata="metadata" :structured="!!preview?.structured" @update:model-value="delete fieldErrors.budget_distribution" />
            <p v-if="fieldErrors.budget_distribution" class="field-error">{{ fieldErrors.budget_distribution }}</p>
          </div>
          <label class="form-field spacing">Beschreibung *<input id="incoming-description" v-model="form.description" required maxlength="500" :aria-invalid="!!fieldErrors.description" aria-describedby="error-description" @input="delete fieldErrors.description"><span v-if="fieldErrors.description" id="error-description" class="field-error">{{ fieldErrors.description }}</span></label>
          <label class="form-field spacing">Interne Notiz{{ required('notes') ? ' *' : ' (optional)' }}<textarea id="incoming-notes" v-model="notes" :required="required('notes')" maxlength="5000" rows="3" :aria-invalid="!!fieldErrors.notes" aria-describedby="error-notes" @input="delete fieldErrors.notes" /><span v-if="fieldErrors.notes" id="error-notes" class="field-error">{{ fieldErrors.notes }}</span></label>
          <label v-if="!preview.structured" class="form-field spacing">Grundlage der manuellen Prüfung *
            <textarea id="incoming-review_reason" v-model="reviewReason" :aria-invalid="!!fieldErrors.review_reason" aria-describedby="error-review_reason" required minlength="10" maxlength="2000" rows="3" placeholder="Welche Angaben wurden am Original geprüft? Bei Prüfungsfehlern auch die Klärung beschreiben." @input="delete fieldErrors.review_reason" />
          </label>
          <p v-if="fieldErrors.review_reason" id="error-review_reason" class="field-error">{{ fieldErrors.review_reason }}</p>
          <label class="check spacing"><input id="incoming-reviewed" v-model="reviewed" :aria-invalid="!!fieldErrors.reviewed" aria-describedby="error-reviewed" type="checkbox" required @change="delete fieldErrors.reviewed"> Ich habe Angaben und Kontoverbindung mit dem Original abgeglichen und auf eine doppelte Erfassung geprüft.</label>
          <p v-if="fieldErrors.reviewed" id="error-reviewed" class="field-error">{{ fieldErrors.reviewed }}</p>
          <p class="subtle">Die technische Prüfung wird beim Speichern erneut ausgeführt. Original, Prüfbericht, Buchungsdaten und Budgetänderung werden gemeinsam gespeichert.</p>
          <div class="save-actions">
            <RechnungenIntakeAlerts :state="headerState" before-save @activate="intakeHeader?.activate($event)" />
            <button class="primary-button" :aria-busy="duplicates.pending" :disabled="busy || duplicates.blocked || !requirements || (!invoiceId && !file)">
              {{ invoiceId ? 'Änderungen gemeinsam speichern' : supplierCredit ? 'Gutschrift und Original speichern' : 'Rechnung und Original speichern' }}
            </button>
          </div>
        </section>
      </fieldset>
    </form>
    </div>
    </div>
    <p v-if="legacyWithoutOriginal" class="notice">Dieser Altbeleg enthält noch kein PDF-/XML-Original.
      <NuxtLink :to="'/rechnungen/RechnungseingangEditieren?id=' + invoiceId + '&legacy=1'">Bisherige Bearbeitung öffnen</NuxtLink>
    </p>
  </div>
</template>
<script setup lang="ts">
import { uuidFromQuery } from '~/utils/invoiceIds';
import { duplicateInput } from '~/utils/invoiceDuplicates';
import { incomingKind, intakeLabel, intakeDescription, type IncomingKind } from '~/types/incomingCancellation';
import type { DocumentValidationReport } from '~/types/documentValidation';
import type { IntakeHeaderHandle, IntakeStatus } from '~/utils/intakeMessages';
import { ibanError } from '~/utils/incomingValidation';
import { incomingCorrections } from '~/utils/incomingCorrections';
import { discountDrafts, discountSchedule, hasPaymentDiscount } from '~/utils/manualDiscount';
import type { Invoice } from '~/services/invoiceService';
import { distributionDraft, distributionPayload, distributionError, type DistributionDraft } from '~/utils/budgetDistribution';
interface Preview {
  plain_pdf?: boolean;
  pdf_hints?: Record<string, string>;
  filename: string; structured: boolean; direct_debit_hint?: string | null; document_type?: string; format?: string;
  metadata?: Record<string, unknown>; suggested: Record<string, unknown>; pruefbericht: DocumentValidationReport;
  rule_budget_id?: number; rule_conflict?: boolean;
}
const { requirements, fieldErrors, loadRequirements, required, validate, apiError, linkPayable } = useIncomingRequirements(() => ({
  kind: kind.value === 'credit' ? 'credit' : 'invoice', method: canUseDebit.value ? paymentMethod.value : 'transfer',
}));
const dragging = ref(false);
const intakeHeader = ref<IntakeHeaderHandle>();
const bankAlert = ref<HTMLElement>();
function focusField(field: string) {
  const target = field === 'file' ? fileInput.value : window.document.getElementById('incoming-' + field);
  target?.focus({ preventScroll: true });
  target?.scrollIntoView({ block: 'center' });
}
async function showErrors() { await nextTick(); intakeHeader.value?.showErrors(); }
const route = useRoute();
const invoiceId = computed(() => uuidFromQuery(route.query.id));
const fileInput = ref<HTMLInputElement>();
const file = shallowRef<File | null>(null);
const preview = ref<Preview | null>(null);
const pdfForRecognition = computed(() => requirements.value && preview.value && file.value?.name.toLowerCase().endsWith('.pdf') ? file.value : null);
const canReadText = ref(false);
const availabilityCheck = ref(0);
watch([pdfForRecognition, availabilityCheck], async ([pdf], _, onCleanup) => {
  canReadText.value = false;
  if (!pdf) return;
  const controller = new AbortController();
  onCleanup(() => controller.abort());
  try {
    const status = await $fetch<{ available: boolean }>('/api/v1/ocr/availability', { signal: controller.signal, retry: 0, timeout: 5000 });
    if (!controller.signal.aborted) canReadText.value = status.available === true;
  } catch {
    // The optional service must never block manual entry or original verification.
  }
}, { flush: 'sync' });
function refreshAvailability() { if (pdfForRecognition.value && !busy.value) availabilityCheck.value++; }
const originalUrl = ref('');
const metadata = ref<Record<string, unknown> | null>(null);
const baseValues = ref<Record<string, unknown>>({});
const form = reactive({ invoice_number: '', supplier_name: '', amount: '', currency: 'EUR', invoice_date: '', due_date: '', iban: '', payment_amount: '', description: '' });
const payable = linkPayable(form);
const paymentMethod = ref<'transfer' | 'direct_debit'>('transfer');
const corrections = computed(() => incomingCorrections(preview.value?.suggested || {}, form));
const inputFields: { key: Exclude<keyof typeof form, 'description'>; label: string; type?: string; decimal?: boolean; max?: number }[] = [
  { key: 'invoice_number', label: 'Rechnungsnummer' }, { key: 'supplier_name', label: 'Lieferant', max: 255 },
  { key: 'amount', label: 'Bruttobetrag', decimal: true }, { key: 'currency', label: 'Währung', max: 3 },
  { key: 'invoice_date', label: 'Rechnungsdatum', type: 'date' }, { key: 'due_date', label: 'Fällig am', type: 'date' },
  { key: 'payment_amount', label: 'Zahlbetrag', decimal: true }, { key: 'iban', label: 'IBAN', max: 100 },
];
const hasPdf = ref(false);
const xmlOnly = computed(() => !!originalUrl.value && !hasPdf.value && kind.value !== 'correction' &&
  !!preview.value?.filename?.toLowerCase().endsWith('.xml') && preview.value.pruefbericht?.scope !== 'hybrid_pdf');
const ibanCheck = ref<{ status: string; candidate: string | null; issues: { code: string; message: string }[] } | null>(null);
function checkField(field: string) {
  if (field === 'payment_amount') payable.sync();
  if (field !== 'iban') return;
  const issue = ibanError(form.iban);
  if (issue) fieldErrors.value.iban = issue;
  else delete fieldErrors.value.iban;
}
const budgetId = ref<number | null>(null);
const multipleBudgets = ref(false), budgetDistribution = ref<DistributionDraft[]>([]);
const notes = ref(''); const reviewReason = ref(''); const reviewed = ref(false); const version = ref(1);
const busy = ref(false); const error = ref(''); const progress = ref(''); const ocrText = ref(''); const legacyWithoutOriginal = ref(false); const sessionExpired = ref(false);
const aiNotice = ref(''); const aiSuggestions = ref<Record<string, string> | null>(null);
const kind = ref<IncomingKind>('invoice');
const issuerVat = ref('');
const duplicates = useDuplicateCheck(() => preview.value && kind.value !== 'correction'
  ? duplicateInput({ ...baseValues.value, ...form, vat_id: issuerVat.value }, preview.value, { invoice_id: invoiceId.value || undefined }) : null);
const kindRules = computed(() => incomingKind(preview.value));
const supplierCredit = computed(() => kind.value === 'credit');
const canEnterDiscount = computed(() => kind.value === 'invoice' && !!preview.value?.plain_pdf);
const discount = ref(discountDrafts());
const canUseDebit = computed(() => kind.value === 'invoice' && !hasPaymentDiscount(metadata.value,
  canEnterDiscount.value ? discount.value : [], canEnterDiscount.value ? null : baseValues.value.discount_percentage));
watch([canUseDebit, paymentMethod], ([allowed]) => {
  if (!allowed) paymentMethod.value = 'transfer';
});
function changeKind(next: IncomingKind) {
  const auto = form.description === intakeDescription(form.supplier_name, supplierCredit.value) || form.description === intakeDescription('', supplierCredit.value);
  kind.value = next;
  discount.value = discountDrafts();
  reviewed.value = false;
  fieldErrors.value = {};
  if (auto) form.description = intakeDescription(form.supplier_name, supplierCredit.value);
}
const draft = useInvoiceDraft({
  kind: 'incoming', invoiceId: invoiceId.value, file,
  snapshot: () => ({ kind: kind.value, issuerVat: issuerVat.value, form: { ...form }, paymentMethod: paymentMethod.value, budgetId: budgetId.value, notes: notes.value, reviewReason: reviewReason.value,
    discount: discount.value, manualPayable: payable.overridden.value, multipleBudgets: multipleBudgets.value, budgetDistribution: budgetDistribution.value,
    reviewed: reviewed.value, version: version.value, preview: preview.value, metadata: metadata.value, baseValues: baseValues.value,
    hasPdf: hasPdf.value, ocrText: ocrText.value, aiNotice: aiNotice.value, aiSuggestions: aiSuggestions.value, ibanCheck: ibanCheck.value }),
  restore: state => {
    Object.assign(form, state.form); budgetId.value = state.budgetId; notes.value = state.notes; reviewReason.value = state.reviewReason;
    paymentMethod.value = state.paymentMethod === 'direct_debit' ? 'direct_debit' : 'transfer';
    multipleBudgets.value = state.multipleBudgets ?? false; budgetDistribution.value = state.budgetDistribution || [];
    reviewed.value = state.reviewed; version.value = state.version; preview.value = state.preview; metadata.value = state.metadata;
    kind.value = state.kind || kindRules.value.initial;
    discount.value = Array.isArray(state.discount) ? state.discount : state.discount ? [state.discount] : discountDrafts();
    payable.initialize(state.manualPayable);
    issuerVat.value = state.issuerVat ?? state.baseValues?.vat_id ?? '';
    baseValues.value = state.baseValues; hasPdf.value = state.hasPdf; ocrText.value = state.ocrText;
    aiNotice.value = state.aiNotice; aiSuggestions.value = state.aiSuggestions; ibanCheck.value = state.ibanCheck;
  },
});
const headerState = computed<IntakeStatus>(() => ({
  draft: {
    dirty: draft.dirty.value, restored: draft.restored.value,
    savingFile: draft.savingFile.value, error: draft.error.value,
  },
  version: requirements.value?.version_number,
  missingRules: !requirements.value && !busy.value,
  missingFile: !invoiceId.value && !!preview.value && !file.value,
  validation: preview.value?.pruefbericht,
  pdfSuggestions: !!Object.keys(preview.value?.pdf_hints || {}).length,
  duplicate: preview.value && kind.value !== 'correction' ? duplicates : undefined,
  sessionExpired: sessionExpired.value || duplicates.sessionExpired,
  error: error.value,
  fields: fieldErrors.value,
  bankWarning: ibanCheck.value?.status === 'invalid' ? ibanCheck.value.issues[0]?.message || 'Bitte mit dem Original abgleichen.' : undefined,
  budgetConflict: !budgetId.value && !!preview.value?.rule_conflict && kind.value !== 'correction',
}));
async function discardDraft() {
  if (await draft.discard()) await navigateTo('/rechnungen/Rechnungseingang');
}
const aiLabels: Record<string, string> = { invoice_number: 'Rechnungsnummer', supplier_name: 'Lieferant', amount: 'Bruttobetrag', invoice_date: 'Rechnungsdatum', due_date: 'Fällig am', iban: 'IBAN', description: 'Beschreibung' };
function acceptSuggestions() {
  if (!canReadText.value) return;
  for (const [key, value] of Object.entries(aiSuggestions.value || {})) { const field = key as keyof typeof form; if (!form[field]) form[field] = value; }
  reviewed.value = false; aiNotice.value = 'Leere Felder wurden ergänzt. Bitte die Vorschläge am Original überprüfen.'; aiSuggestions.value = null;
}

const metadataLabels: Record<string, string> = { gesamtbetrag_netto: 'Nettobetrag', gesamt_umsatzsteuerbetrag: 'Umsatzsteuer',
  kunde_name: 'Empfänger', kundennummer: 'Käuferreferenz', bestellnummer: 'Bestellnummer',
  lieferant_adresse: 'Lieferantenanschrift', lieferant_plz: 'Postleitzahl', lieferant_ort: 'Ort', lieferant_land: 'Land',
  lieferant_email: 'Lieferanten-E-Mail', lieferant_kontakt_name: 'Kontakt', lieferant_telefon: 'Telefon',
  ust_idnr: 'Umsatzsteuer-ID', steuernummer: 'Steuernummer', leistung_beginn: 'Leistungsbeginn', leistung_ende: 'Leistungsende',
  zahlungsbedingung_text: 'Zahlungsbedingungen', skonto_prozent: 'Skonto in Prozent', skonto_tage: 'Skontofrist in Tagen',
  kontoname: 'Kontoinhaber', bic: 'BIC', bankname: 'Bank' };
function clearUrl() { if (originalUrl.value.startsWith('blob:')) URL.revokeObjectURL(originalUrl.value); originalUrl.value = ''; }
function populate(values: Record<string, unknown>) {
  baseValues.value = { ...values };
  for (const key of Object.keys(form) as (keyof typeof form)[]) form[key] = values[key] == null ? (key === 'currency' ? 'EUR' : '') : String(values[key]);
  payable.initialize();
  form.invoice_date = form.invoice_date.slice(0, 10); form.due_date = form.due_date.slice(0, 10);
  if (!form.description) form.description = intakeDescription(form.supplier_name, supplierCredit.value);
}
async function perform(message: string, work: () => Promise<void>) {
  busy.value = true; error.value = ''; progress.value = message; sessionExpired.value = false;
  try { await work(); } catch (e) {
    sessionExpired.value = (e as { status?: number }).status === 401;
    if ((e as { status?: number }).status === 409) duplicates.refresh();
    error.value = apiError(e);
  } finally { busy.value = false; }
  if (error.value) await showErrors();
}
function dragOver(event: DragEvent) {
  const transfer = event.dataTransfer;
  if (!transfer) return;
  dragging.value = !busy.value && draft.ready.value && transfer.types.includes('Files');
  transfer.dropEffect = dragging.value ? 'copy' : 'none';
}
async function dropFile(event: DragEvent) {
  dragging.value = false;
  if (file.value || !event.dataTransfer?.files.length) return;
  await acceptFiles(event.dataTransfer.files);
}
async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files || []);
  input.value = '';
  if (files.length) await acceptFiles(files);
}
async function acceptFiles(files: FileList | File[]) {
  if (busy.value || !draft.ready.value || invoiceId.value) return;
  const selected = files[0];
  if (files.length !== 1 || !selected) {
    error.value = 'Bitte genau eine Rechnung als PDF- oder XML-Datei auswählen.';
    await showErrors();
    return;
  }
  if (!/\.(pdf|xml)$/i.test(selected.name) || selected.size > 10 * 1024 * 1024 || selected.size === 0) {
    error.value = 'Bitte eine PDF- oder XML-Datei zwischen 1 Byte und 10 MiB auswählen.';
    await showErrors();
    return;
  }
  const reattach = draft.restored.value && !file.value && !!preview.value;
  if (!reattach) {
    discount.value = discountDrafts();
    kind.value = 'invoice'; budgetId.value = null;
    multipleBudgets.value = false; budgetDistribution.value = [];
    aiNotice.value = ''; aiSuggestions.value = null; ibanCheck.value = null; preview.value = null; ocrText.value = ''; reviewReason.value = '';
  }
  fieldErrors.value = {}; clearUrl(); reviewed.value = false;
  hasPdf.value = selected.name.toLowerCase().endsWith('.pdf');
  file.value = selected; originalUrl.value = URL.createObjectURL(selected);
  await checkFile(reattach);
}
async function checkFile(preserveInputs = false) {
  const selected = file.value;
  if (!selected) return;
  await perform('Original wird ausgelesen und geprüft. Das kann bis zu zwei Minuten dauern.', async () => {
    const previous = preserveInputs ? { ...form } : null;
    const manualPayable = payable.overridden.value;
    const firstPreview = !preview.value && !invoiceId.value && !preserveInputs;
    const body = new FormData(); body.append('datei', selected);
    preview.value = await $fetch<Preview>('/api/v1/incoming-e-invoices/preview', { method: 'POST', body, timeout: 130000, retry: 0 });
    metadata.value = preview.value.metadata || null;
    const rules = kindRules.value;
    if (!preserveInputs || (rules.fixed && kind.value === 'invoice') ||
        (kind.value === 'correction' && !rules.allowReference) || (kind.value === 'credit' && !rules.allowStandalone)) {
      kind.value = rules.initial;
    }
    if (firstPreview && kind.value !== 'correction' && preview.value.structured && !preview.value.rule_conflict
        && !budgetId.value && !multipleBudgets.value) {
      budgetId.value = preview.value.rule_budget_id ?? null;
    }
    if (!preserveInputs) issuerVat.value = String(preview.value.suggested.vat_id || '');
    populate(preview.value.suggested);
    if (!preserveInputs) paymentMethod.value = preview.value.direct_debit_hint ? 'direct_debit' : 'transfer';
    if (previous) for (const key of Object.keys(form) as (keyof typeof form)[]) {
      form[key] = previous[key];
    }
    if (previous) payable.initialize(manualPayable);
  });
}
async function readText() {
  if (!canReadText.value || !file.value) return;
  await perform('Text wird erkannt. Bitte die erkannten Angaben anschließend am Original prüfen.', async () => {
    const body = new FormData(); body.append('file', file.value!);
    const result = await $fetch<{ text: string; llm_status?: string; structured_data?: Record<string, unknown>; iban_check?: NonNullable<typeof ibanCheck.value> }>('/api/v1/ocr/', { method: 'POST', body, timeout: 270000, retry: 0 });
    if (result.llm_status === 'disabled') {
      canReadText.value = false;
      return;
    }
    if (!canReadText.value) return;
    ibanCheck.value = result.iban_check || null;
    ocrText.value = result.text || 'Kein Text erkannt.';
    aiSuggestions.value = null;
    aiNotice.value = result.llm_status === 'success' ? 'Die experimentelle lokale KI hat Vorschläge erstellt. Vergleichen Sie diese vor der Übernahme mit dem Original. Dies ist keine technische Rechnungsprüfung.' : 'Keine verlässlichen KI-Vorschläge verfügbar. Bitte die Angaben anhand des Originals erfassen.';
    if (result.structured_data && !preview.value?.structured) {
      const data = result.structured_data;
      const values: Record<string, unknown> = { invoice_number: data.rechnungsnummer, supplier_name: Array.isArray(data.absender) ? data.absender[0]?.Name : null, amount: data.gesamtbetrag, invoice_date: data.rechnungsdatum, due_date: data.faelligkeitsdatum, iban: data.iban, description: data.betreff };
      const suggestions = Object.fromEntries(Object.entries(values).filter((entry): entry is [string, string] => typeof entry[1] === 'string' && !!entry[1]));
      aiSuggestions.value = Object.keys(suggestions).length ? suggestions : null;
      if (ibanCheck.value?.status === 'invalid') { await nextTick(); bankAlert.value?.focus(); bankAlert.value?.scrollIntoView({ block: 'nearest' }); }
    }
  });
}
async function save() {
  if (busy.value || duplicates.blocked || !preview.value || kind.value === 'correction') return;
  if (!invoiceId.value && !file.value) {
    error.value = 'Das Original fehlt. Bitte dieselbe Datei erneut auswählen. Ihre Eingaben bleiben erhalten.';
    fileInput.value?.focus();
    return;
  }
  if (supplierCredit.value && !form.supplier_name.trim()) { fieldErrors.value = { supplier_name: 'Bitte den Aussteller angeben.' }; await showErrors(); return; }
  if (multipleBudgets.value) {
    const issue = distributionError(budgetDistribution.value, form.amount, budgetId.value);
    if (issue) { fieldErrors.value = { budget_distribution: issue }; await showErrors(); return; }
  }
  const terms = canEnterDiscount.value ? discountSchedule(discount.value, form) : null;
  const valid = validate({ ...form, notes: notes.value, budget_id: budgetId.value }, reviewed.value, reviewReason.value, preview.value.structured);
  if (terms?.error) fieldErrors.value.manual_discount = terms.error;
  if (!valid || terms?.error) { await showErrors(); return; }
  await perform('Original wird erneut geprüft und gemeinsam mit der Rechnung gespeichert.', async () => {
    const values = { ...baseValues.value, ...form, amount: form.amount.replace(',', '.'),
      payment_amount: form.payment_amount ? form.payment_amount.replace(',', '.') : null,
      currency: form.currency.toUpperCase(), iban: form.iban || null,
      invoice_date: form.invoice_date || null, due_date: form.due_date || null,
      budget_id: budgetId.value, is_outgoing: false, notes: notes.value || null, payment_method: canUseDebit.value ? paymentMethod.value : 'transfer',
      vat_id: issuerVat.value.trim() || null,
      budget_distribution: multipleBudgets.value ? distributionPayload(budgetDistribution.value) : null };
    const data = { invoice: values, manual_discount: terms?.value ?? null, duplicate_decision: duplicates.decision, is_supplier_credit: supplierCredit.value, reviewed: true, review_reason: reviewReason.value || null };
    let saved: Invoice;
    if (invoiceId.value) {
      saved = await $fetch<Invoice>('/api/v1/incoming-e-invoices/invoice/' + invoiceId.value,
        { method: 'PUT', body: data, headers: { 'If-Match': String(version.value) }, timeout: 130000, retry: 0 });
    } else {
      if (!file.value) throw new Error('Original fehlt.');
      const body = new FormData(); body.append('datei', file.value); body.append('data', JSON.stringify(data));
      saved = await $fetch<Invoice>('/api/v1/incoming-e-invoices/invoice', { method: 'POST', body, timeout: 130000, retry: 0 });
    }
    await draft.complete();
    clearUrl();
    await navigateTo('/rechnungen/RechnungseingangEinzelansicht?id=' + saved.id);
  });
}
onMounted(async () => {
  window.addEventListener('focus', refreshAvailability);
  const restored = await draft.restore();
  if (file.value) originalUrl.value = URL.createObjectURL(file.value);
  await perform('Erfassungsregeln werden geladen.', () => loadRequirements(invoiceId.value));
  if (!invoiceId.value) { await draft.start(); return; }
  await perform('Rechnung und Prüfbericht werden geladen.', async () => {
    const [invoice, source] = await Promise.all([
      $fetch<Invoice>('/api/v1/invoices/' + invoiceId.value),
      $fetch<{ metadata: Record<string, unknown> | null; direct_debit_hint?: string | null; review_reason: string | null; has_pdf: boolean; has_xml: boolean; can_review_original: boolean; suggested?: Record<string, unknown> }>('/api/v1/incoming-e-invoices/invoice/' + invoiceId.value + '/source'),
    ]);
    if (!source.can_review_original) { legacyWithoutOriginal.value = true; return; }
    if (invoice.is_outgoing) throw new Error('Keine Eingangsrechnung.');
    kind.value = invoice.is_supplier_credit ? 'credit' : 'invoice';
    if (!restored) {
      issuerVat.value = invoice.vat_id || '';
      const report = invoice.validation_report as DocumentValidationReport | undefined;
      preview.value = { filename: invoice.file_name || invoice.xml_name || (source.has_pdf ? 'Rechnungsoriginal.pdf' : 'Rechnungsoriginal.xml'),
        plain_pdf: source.has_pdf && !source.has_xml,
        structured: report?.status === 'gueltig' && !report.partial_profile,
        document_type: String(source.metadata?.dokumenttyp || ''), suggested: source.suggested || {},
        direct_debit_hint: source.direct_debit_hint,
        pruefbericht: report || { status: 'nicht_unterstuetzt', issues: [] } };
      metadata.value = source.metadata; reviewReason.value = source.review_reason || '';
      version.value = invoice.version; budgetId.value = invoice.budget_id || null; notes.value = invoice.notes || '';
      multipleBudgets.value = !!invoice.budget_distribution?.length; budgetDistribution.value = distributionDraft(invoice.budget_distribution || []);
      populate(invoice as unknown as Record<string, unknown>);
      discount.value = discountDrafts(invoice.manual_discount);
      paymentMethod.value = invoice.payment_method || 'transfer';
    }
    hasPdf.value = source.has_pdf;
    const blob = await $fetch<Blob>('/api/v1/invoices/' + invoiceId.value + (source.has_pdf ? '/file' : '/xml'), { responseType: 'blob' });
    originalUrl.value = URL.createObjectURL(new Blob([blob], { type: source.has_pdf ? 'application/pdf' : 'application/xml' }));
  });
  await draft.start();
});
onBeforeUnmount(() => {
  window.removeEventListener('focus', refreshAvailability);
  clearUrl();
});
</script>
<style scoped>
.card.kind-card { min-width:0; margin-bottom:0; padding-block:16px; }
.incoming-editor { padding-top:20px; }
.save-actions { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; }
.fields-heading { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px; justify-content:space-between; margin-bottom:16px; }
.card .fields-heading h2 { margin:0; }
.fields-heading span { font-size:12px; color:var(--muted); }
.intake-layout .document-column, .intake-layout .kind-card { margin-top:14px; }
.intake-layout :is(input,textarea,select,button,[tabindex]) { scroll-margin-top:90px; }
@media(max-width:1199px) { .intake-layout :is(input,textarea,select,button,[tabindex]) { scroll-margin-top:142px; } }
@media(max-width:767px) { .intake-layout :is(input,textarea,select,button,[tabindex]) { scroll-margin-top:216px; } }

.intake-layout > * { min-width: 0; }.field-error { color: var(--danger-text); font-size: 13px; line-height: 1.5; }[aria-invalid=true] { border-color: var(--danger-line); box-shadow: 0 0 0 1px #b32134; }.error-box ul { padding-left: 22px; line-height: 1.8; }.error-box a { text-decoration: underline; }
@media(min-width:1200px) { .intake-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 24px; align-items: start; }.document-column { position: sticky; top: 82px; max-height: calc(100vh - 102px); overflow: auto; }.field-grid { grid-template-columns: minmax(0, 1fr); } }.card { padding: clamp(18px, 3vw, 30px); margin: 24px 0; }
.card h2 { margin-bottom: 16px; }.subtle { line-height: 1.65; margin: 14px 0; }.field-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
.spacing { margin-top: 18px; }.original { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 20px 0; }.original strong { overflow-wrap: anywhere; width: 100%; }
.check { display: flex; align-items: start; gap: 12px; line-height: 1.6; }.check input { width: 20px; height: 20px; flex-shrink: 0; margin-top: 3px; }
.notice { padding: 16px; background: var(--surface-subtle); border-radius: 10px; line-height: 1.65; }.notice a { text-decoration: underline; }
input[readonly] { background: var(--surface-subtle); color: var(--muted); }
.original-drop {
  position:relative; display:flex; flex-direction:column; align-items:center; justify-content:center;
  gap:8px; padding:24px 12px; min-height:max(350px,65vh); border:2px dashed var(--field-border);
  border-radius:12px; background:var(--surface-subtle); color:var(--muted); text-align:center; font-size:13px;
}
@media(min-width:1200px) { .original-drop { min-height:max(480px,calc(100vh - 290px)); } }
.original-drop input { position:absolute; inset:0; width:100%; height:100%; opacity:0; cursor:pointer; }
.original-drop > :not(input) { pointer-events:none; }
.original-drop:has(:disabled) { opacity:.65; }
.original-drop:focus-within { outline:3px solid var(--accent-text); outline-offset:3px; }
.original-drop:has(input:enabled):is(:hover,:focus-within,.dragging) { background:var(--accent-soft); border-color:var(--accent-text); }
.original-drop.dragging { border-style:solid; }
.original-drop strong { color:var(--heading); font-size:16px; }
.original-drop .secondary-button { margin-top:12px; color:var(--accent-text); border-color:var(--accent-line); }
.upload-icon { display:grid; place-items:center; width:56px; height:56px; margin-bottom:8px; color:var(--accent-text); background:var(--surface); border-radius:50%; }
.upload-icon svg { width:27px; height:27px; }
details { margin-top: 18px; }summary { min-height: 44px; cursor: pointer; padding: 12px 0; }.ocr-text { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 420px; overflow: auto; font: inherit; padding: 16px; background: var(--surface-subtle); }
.metadata { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: 8px 18px; }.metadata dt, .metadata dd { overflow-wrap: anywhere; }.metadata dt { color: var(--muted); }
fieldset { min-width: 0; }
@media(max-width:640px) { .field-grid, .metadata { grid-template-columns: minmax(0, 1fr); }.primary-button { width: 100%; }.metadata dd { margin-bottom: 12px; } }
</style>
