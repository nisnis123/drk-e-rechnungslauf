<script setup lang="ts">
import { shallowRef } from 'vue';
import type { InvoiceCorrections } from '~/types/invoiceCorrection';
import { uuidFromQuery } from '~/utils/invoiceIds';
import {
  documentBlob,
  documentError,
  defaultInvoiceIntroduction,
  newDocumentLine,
  type DocumentLine,
  type GeneratedDocument,
  type IssuerConfiguration,
  type OutgoingSettings,
  type InvoiceTemplate,
} from "~/services/outgoingDocument";
import type { DocumentValidationReport } from "~/types/documentValidation";
import { discountPaymentTerms, discountTransfer, dueDate, returnFeeNet, isStandardPaymentTerms, MIN_PAYMENT_DAYS, paymentDaysError, standardPaymentTerms } from '~/utils/outgoingAmounts';
import type { Choice } from '~/components/AutocompleteChoice.vue';
import { cents, documentBudgetAllocation, documentGrossAmounts, type DistributionLine } from '~/utils/budgetDistribution';
import { documentLineIssues } from '~/utils/documentFieldValidation';
import { invoiceApiIssues, useInvoiceFormValidation, type InvoiceFieldIssue } from '~/composables/useInvoiceFormValidation';
defineProps<{ showSelfBilling?: boolean }>();
const route = useRoute();
const { can } = useAccess();
const invoiceId = computed(() => uuidFromQuery(route.query.id));
const sourceId = !invoiceId.value && uuidFromQuery(route.query.rueckbuchung);
const replacement = sourceId ? {
  id: sourceId, version: Number(route.query.version), pass_fee: route.query.gebuehr === 'ja',
} : null;
const sourceNumber = ref('');
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const form = reactive<Record<string, string>>({
  rechnungsnummer: "",
  rechnungsdatum: today(),
  faelligkeitsdatum: "",
  waehrung: "EUR",
  kunde_name: "",
  kunde_adresszusatz: "",
  kunde_adresse: "",
  kunde_plz: "",
  kunde_ort: "",
  kunde_land: "DE",
  kunde_email: "",
  kunde_ust_idnr: "",
  kunde_endpoint: "",
  kunde_endpoint_scheme: "",
  kundennummer: "",
  lieferant_id: "",
  bestellnummer: "",
  betreff: "",
  einleitung: defaultInvoiceIntroduction,
  leistung_beginn: "",
  leistung_ende: "",
  lieferdatum: "",
  lieferland: "",
  lieferadresse: "",
  lieferplz: "",
  lieferort: "",
  zahlungsbedingung_text: "",
  skonto_prozent: "0",
  skonto_tage: "",
  vorausgezahlt: "0",
  rundungsbetrag: "0",
});
const lines = ref<DocumentLine[]>([newDocumentLine(1)]);
const deadlineInput = ref<HTMLInputElement | null>(null);
const manualInvoiceDate = ref(false);
const paymentDays = ref(30);
const deadlineError = computed(() => paymentDaysError(paymentDays.value));
const customPaymentTerms = ref(false);
const paymentTermsInput = ref<HTMLTextAreaElement | null>(null);
const decimalText = (value: string | number | undefined) => String(value ?? '').trim().replace(',', '.');
const discountRate = computed(() => decimalText(form.skonto_prozent) || '0');
const discountDays = computed(() => Number(discountRate.value) > 0 ? Number(form.skonto_tage) || null : null);
const automaticPaymentTerms = computed(() => deadlineError.value ? '' : standardPaymentTerms(paymentDays.value, manualInvoiceDate.value));
const automaticDiscount = computed(() => discountPaymentTerms(Number(discountRate.value), discountDays.value ?? 0));
const transferTerms = computed(() => {
  if (!automaticDiscount.value || lines.value.some(line => !String(line.menge ?? '').trim() || !String(line.einzelpreis_netto ?? '').trim())) return '';
  try {
    const gross = documentGrossAmounts(lines.value).reduce((sum, amount) => sum + cents(amount), 0n);
    return discountTransfer(gross, discountRate.value, decimalText(form.vorausgezahlt),
      decimalText(form.rundungsbetrag), form.waehrung || '');
  } catch {
    // Do not show a stale amount while a price or decimal input is incomplete.
    return '';
  }
});
const discountTerms = computed(() => {
  const custom = customPaymentTerms.value ? form.zahlungsbedingung_text || '' : '';
  return [/\bskonto/i.test(custom) ? '' : automaticDiscount.value,
    custom.includes(transferTerms.value) ? '' : transferTerms.value].filter(Boolean).join('\n');
});
const documentTerms = computed(() => {
  const base = customPaymentTerms.value ? form.zahlungsbedingung_text?.trim() : automaticPaymentTerms.value;
  return [base, discountTerms.value].filter(Boolean).join('\n');
});
const paymentTerms = computed({
  get: () => customPaymentTerms.value ? form.zahlungsbedingung_text || '' : documentTerms.value,
  set: value => { form.zahlungsbedingung_text = value; },
});

function restorePaymentTerms(text: string, custom?: boolean) {
  // Saved documents include the generated sentence. Keep it separate while editing.
  const discount = automaticDiscount.value;
  let base = discount ? text.replace(/(?:^|\n)Mit Skonto überweisen Sie [\d.]+,\d{2} (?:€|[A-Z]{3})\.$/, '') : text;
  if (discount && (base === discount || base.endsWith('\n' + discount))) {
    base = base.slice(0, -discount.length).trimEnd();
  }
  customPaymentTerms.value = custom ?? (!!base.trim() && !isStandardPaymentTerms(base.trim()));
  form.zahlungsbedingung_text = customPaymentTerms.value ? base : '';
}

function changePaymentTermsMode(custom: boolean) {
  restorePaymentTerms(custom ? automaticPaymentTerms.value : '', custom);
  nextTick(() => paymentTermsInput.value?.focus());
}

watch([deadlineInput, deadlineError], ([input, message]) => input?.setCustomValidity(message), { immediate: true });
const format = ref<"zugferd" | "xrechnung">("zugferd");
const issuer = ref<IssuerConfiguration | null>(null),
  version = ref<number | null>(null);
const budgetId = ref<number | null>(null);
const multipleBudgets = ref(false), sectionBudgets = ref<Record<string, number | null>>({});
const budgetAllocation = computed<{ lines: DistributionLine[] | null; error: string }>(() => {
  if (!multipleBudgets.value) return { lines: null, error: '' };
  try {
    return { lines: documentBudgetAllocation(lines.value, sectionBudgets.value, budgetId.value), error: '' };
  } catch { return { lines: null, error: 'Bitte Positionen, Preise und Abschnittsbudgets vollständig erfassen.' }; }
});
const defaults = ref<OutgoingSettings>();
const recipientId = ref<number | null>(null), templateId = ref<number | null>(null);
const selectedTemplate = ref<InvoiceTemplate | null>(null);
const recipientSnapshot = ref<Record<string, string | null> | null>(null);
const saveRecipient = ref<boolean | null>(null);
type Preference = import('~/utils/invoiceDispatch').DeliveryPreference;
const deliveryPreference = ref<(Preference & { name: string; email: string }) | null>(null);
const extraForRecipient = computed(() => !!deliveryPreference.value?.include_additional_file &&
  deliveryPreference.value.name === (form.kunde_name || '') && deliveryPreference.value.email === (form.kunde_email || ''));
const recipientChoiceError = ref(false);
const recipientChoice = ref<HTMLFieldSetElement>();
const recipientChanged = computed(() => !recipientSnapshot.value || Object.entries(recipientSnapshot.value).some(([key, value]) => (form[key] || '') !== (value || '')));
watch(() => JSON.stringify(Object.fromEntries(Object.entries(form).filter(([key]) => key.startsWith('kunde') || key === 'lieferant_id'))), () => { if (loaded.value) saveRecipient.value = null; });
const reservationKey = ref('');
watch([budgetId, () => form.rechnungsdatum], () => {
  if (loaded.value && !invoiceId.value) { form.rechnungsnummer = ''; reservationKey.value = ''; }
});
watch([paymentDays, () => form.rechnungsdatum], () => { form.faelligkeitsdatum = dueDate(today(), Number(paymentDays.value)); });
function useRecipient(item: Choice) {
  const data: Record<string, string | null> = { kunde_adresszusatz: null, lieferant_id: null, ...item.data as Record<string, string | null> };
  const previous = deliveryPreference.value;
  const preference = item.delivery_preference as Preference | null;
  deliveryPreference.value = preference ? { ...preference, name: data['kunde_name'] || '', email: data['kunde_email'] || '' } : null;
  if (deliveryPreference.value?.format) format.value = deliveryPreference.value.format;
  else if (previous?.format === format.value) format.value = 'zugferd';
  recipientSnapshot.value = { ...data };
  for (const [key, value] of Object.entries(data)) if (key in form) form[key] = value || '';
  notice.value = 'Empfänger aus dem Adressbuch übernommen. Bitte Anschrift und E-Mail prüfen.';
}
function applyTemplate() {
  const template = selectedTemplate.value;
  if (!template) return;
  if (template.budget_id && template.budget_bookable) budgetId.value = template.budget_id;
  form.betreff = template.data.betreff || ''; form.waehrung = template.data.waehrung;
  form.einleitung = template.data.einleitung || '';
  restorePaymentTerms(template.data.zahlungsbedingung_text || '');
  paymentDays.value = template.data.payment_days;
  form.faelligkeitsdatum = dueDate(form.rechnungsdatum || '', paymentDays.value);
  lines.value = structuredClone(toRaw(template.data.posten));
  sectionBudgets.value = {};
  notice.value = 'Betreff, Einleitung, Positionen und Zahlungsbedingungen aus der Vorlage übernommen.';
  if (template.budget_id && !template.budget_bookable) {
    notice.value += ` Das Vorlagenbudget B${template.budget_id} ist nicht mehr buchbar. `
      + (budgetId.value ? 'Die bisherige Budgetauswahl bleibt erhalten.' : 'Bitte ein aktuelles Budget auswählen.');
  }
}
const notes = ref(""),
  busy = ref(false),
  loading = ref(true),
  loaded = ref(false),
  error = ref(""),
  notice = ref("");
const progress = ref<'number' | 'generate' | 'save' | 'navigate' | null>(null);
const errorElement = ref<HTMLElement | null>(null);
const generated = ref<GeneratedDocument | null>(null),
  report = ref<DocumentValidationReport | null>(null);
const pdf = shallowRef<Blob>();
const previewOpen = ref(false);
const previewTrigger = ref<HTMLButtonElement>();
const formElement = ref<HTMLFormElement | null>(null);
const validation = useInvoiceFormValidation(formElement, () => {
  const issues = documentLineIssues(lines.value);
  if (Number(discountRate.value) > 100) {
    issues.push({ field: 'skonto_prozent', message: 'Bitte einen Skontosatz bis höchstens 100 % angeben.' });
  }
  if (Number(discountRate.value) > 0 && !discountDays.value) {
    issues.push({ field: 'skonto_tage', message: 'Bitte die Skontofrist in Tagen angeben.' });
  }
  if (documentTerms.value.length > 500) {
    issues.push({ field: 'zahlungsbedingung_text', message: 'Bitte die Zahlungsbedingungen auf höchstens 500 Zeichen inklusive Skonto kürzen.' });
  }
  if (format.value === 'xrechnung' && !form.kunde_email?.trim() && !form.kunde_endpoint?.trim()) {
    issues.push({ field: 'kunde_email', message: 'Für XRechnung eine E-Mail oder elektronische Empfängeradresse angeben.' });
  }
  if (form.kunde_endpoint?.trim() && !form.kunde_endpoint_scheme?.trim()) {
    issues.push({ field: 'kunde_endpoint_scheme', message: 'Bitte das Schema der elektronischen Adresse angeben.' });
  }
  if (form.kunde_endpoint_scheme?.trim() && !form.kunde_endpoint?.trim()) {
    issues.push({ field: 'kunde_endpoint', message: 'Bitte die elektronische Adresse für das angegebene Schema angeben.' });
  }
  if (lines.value.some(line => line.steuerkategorie === 'K') && !form.lieferdatum && !form.leistung_beginn) {
    issues.push({ field: 'lieferdatum', message: 'Bitte Lieferdatum oder Leistungszeitraum angeben.' });
  }
  return issues;
});
const pdfUrl = ref(""),
  xmlUrl = ref(""),
  previewSource = ref("");
const draft = useInvoiceDraft({
  kind: 'outgoing', invoiceId: replacement
    ? `return-${replacement.id}-${replacement.version}-${replacement.pass_fee}` : invoiceId.value,
  snapshot: () => ({ sourceNumber: sourceNumber.value, form: { ...form }, lines: lines.value, format: format.value, budgetId: budgetId.value,
    multipleBudgets: multipleBudgets.value, sectionBudgets: sectionBudgets.value,
    notes: notes.value, paymentDays: paymentDays.value, customPaymentTerms: customPaymentTerms.value,
    manualInvoiceDate: manualInvoiceDate.value, recipientId: recipientId.value, templateId: templateId.value,
    selectedTemplate: selectedTemplate.value, recipientSnapshot: recipientSnapshot.value, deliveryPreference: deliveryPreference.value, saveRecipient: saveRecipient.value,
    reservationKey: reservationKey.value, version: version.value, issuer: issuer.value, defaults: defaults.value }),
  restore: state => {
    sourceNumber.value = state.sourceNumber || '';
    Object.assign(form, state.form); lines.value = state.lines; format.value = state.format; budgetId.value = state.budgetId;
    restorePaymentTerms(state.form.zahlungsbedingung_text || '', state.customPaymentTerms);
    multipleBudgets.value = state.multipleBudgets ?? false; sectionBudgets.value = state.sectionBudgets || {};
    form.lieferant_id = state.form.lieferant_id ?? '';
    form.einleitung = state.form.einleitung ?? '';
    notes.value = state.notes; paymentDays.value = state.paymentDays; manualInvoiceDate.value = state.manualInvoiceDate ?? false; recipientId.value = state.recipientId; templateId.value = state.templateId;
    selectedTemplate.value = state.selectedTemplate; recipientSnapshot.value = state.recipientSnapshot; deliveryPreference.value = state.deliveryPreference ?? null; saveRecipient.value = state.saveRecipient;
    reservationKey.value = state.reservationKey; version.value = state.version; issuer.value = state.issuer; defaults.value = state.defaults;
  },
});
async function discardDraft() {
  if (await draft.discard()) await navigateTo('/rechnungen/Rechnungsausgang');
}

const document = computed(() => ({
  ...issuer.value?.profile,
  ...Object.fromEntries(Object.entries(form).map(([key, value]) => [key, String(value ?? '').trim() || null])),
  skonto_prozent: discountRate.value,
  skonto_tage: discountDays.value,
  vorausgezahlt: decimalText(form.vorausgezahlt) || '0',
  rundungsbetrag: decimalText(form.rundungsbetrag) || '0',
  zahlungsbedingung_text: documentTerms.value || null,
  lieferant_id: form.lieferant_id?.trim() || issuer.value?.profile?.lieferant_id || null,
  dokumenttyp: "380",
  zahlungsart: "58",
  posten: lines.value.map((line, i) => ({
    ...line,
    menge: decimalText(line.menge),
    einzelpreis_netto: decimalText(line.einzelpreis_netto),
    rabatt_prozent: decimalText(line.rabatt_prozent),
    rabatt_betrag: decimalText(line.rabatt_betrag || "0"),
    umsatzsteuersatz: decimalText(line.umsatzsteuersatz),
    positionsnummer: String(i + 1),
    steuerbefreiungsgrund: line.steuerbefreiungsgrund?.trim() || null,
  })),
}));
const fingerprint = computed(() =>
  JSON.stringify({
    format: format.value,
    budget_id: budgetId.value,
    budget_distribution: budgetAllocation.value.lines,
    document: document.value,
    issuer_revision: issuer.value?.revision,
    payment_days: paymentDays.value, manual_invoice_date: manualInvoiceDate.value,
  }),
);
const previewCurrent = computed(
  () => !!generated.value && previewSource.value === fingerprint.value,
);
const buyerFields = [
  { key: "kunde_name", label: "Name / Organisation", required: true },
  { key: "kunde_adresszusatz", label: "Abteilung / Adresszusatz", maxlength: 250 },
  { key: "kunde_adresse", label: "Straße und Hausnummer", required: true },
  { key: "kunde_plz", label: "Postleitzahl", required: true },
  { key: "kunde_ort", label: "Ort", required: true },
  { key: "kunde_land", label: "Ländercode", required: true },
  {
    key: "kunde_email",
    label: "E-Mail für den Rechnungsversand",
    required: false,
    type: "email",
  },
];
const buyerExtraFields = [
  { key: "kundennummer", label: "Käuferreferenz / Leitweg-ID" },
  { key: "bestellnummer", label: "Bestellnummer" },
  { key: "lieferant_id", label: "Lieferantenkennung" },
  { key: "kunde_ust_idnr", label: "Umsatzsteuer-ID des Empfängers" },
];
function clearPreview() {
  previewOpen.value = false;
  for (const url of [pdfUrl.value, xmlUrl.value])
    if (url) URL.revokeObjectURL(url);
  pdfUrl.value = "";
  pdf.value = undefined;
  xmlUrl.value = "";
  generated.value = null;
  report.value = null;
  previewSource.value = "";
}
watch(fingerprint, () => {
  clearPreview();
  if (!busy.value) void validation.refresh();
});
let disposed = false;
onBeforeUnmount(() => { disposed = true; clearPreview(); });
async function closePreview() {
  previewOpen.value = false;
  await nextTick();
  previewTrigger.value?.focus();
}
async function perform(work: () => Promise<void>, stage: typeof progress.value = null) {
  if (busy.value) return;
  busy.value = true;
  progress.value = stage;
  error.value = "";
  notice.value = "";
  let issues: InvoiceFieldIssue[] = [];
  try {
    await nextTick();
    await work();
  } catch (e) {
    issues = stage ? invoiceApiIssues(e) : [];
    if (issues.length) clearPreview();
    else error.value = documentError(e);
    const detail = (
      e as { data?: { detail?: { pruefbericht?: DocumentValidationReport } } }
    ).data?.detail;
    if (detail?.pruefbericht) report.value = detail.pruefbericht;
  } finally {
    busy.value = false;
    progress.value = null;
    if (issues.length && !disposed) {
      await nextTick();
      validation.validate(issues);
    }
    else if (error.value) {
      await nextTick();
      errorElement.value?.focus();
    }
  }
}
async function preview() {
  if (busy.value) return;
  error.value = '';
  if (previewCurrent.value) { previewOpen.value = true; return; }
  if (!validation.validate()) return;
  await perform(async () => {
    clearPreview();
    if (!manualInvoiceDate.value) form.rechnungsdatum = today();
    form.faelligkeitsdatum = dueDate(today(), Number(paymentDays.value));
    await nextTick();
    if (deadlineError.value) throw { data: { detail: deadlineError.value } };
    if (!budgetId.value) throw { data: { detail: 'Bitte ein Budget auswählen.' } };
    if (budgetAllocation.value.error) throw { data: { detail: budgetAllocation.value.error } };
    if (!invoiceId.value && !form.rechnungsnummer) {
      reservationKey.value ||= crypto.randomUUID();
      const reservation = await $fetch<{ number: string }>('/api/v1/outgoing/number', { method: 'POST', body: { budget_id: budgetId.value, invoice_date: form.rechnungsdatum, key: reservationKey.value } });
      form.rechnungsnummer = reservation.number;
      await nextTick();
    }
    progress.value = 'generate';
    const source = fingerprint.value;
    const result = await $fetch<GeneratedDocument>(
      "/api/v1/outgoing-e-invoices/generate",
      {
        method: "POST",
        query: { format: format.value, budget_id: budgetId.value, invoice_id: invoiceId.value || undefined },
        body: document.value,
        timeout: 145000,
      },
    );
    if (disposed || source !== fingerprint.value) return;
    generated.value = result;
    report.value = result.pruefbericht;
    pdf.value = documentBlob(result.pdf_base64, "application/pdf");
    pdfUrl.value = URL.createObjectURL(pdf.value);
    xmlUrl.value = URL.createObjectURL(
      documentBlob(result.xml_base64, "application/xml"),
    );
    previewSource.value = source;
    previewOpen.value = true;
  }, !invoiceId.value && !form.rechnungsnummer ? 'number' : 'generate');
}
async function save() {
  if (!previewCurrent.value || !budgetId.value) return;
  if (recipientChanged.value && saveRecipient.value === null) {
    recipientChoiceError.value = true;
    await nextTick();
    recipientChoice.value?.querySelector('input')?.focus();
    return;
  }
  await perform(async () => {
    const result = await $fetch<{ id: string }>(
      invoiceId.value
        ? `/api/v1/outgoing-e-invoices/invoice/${invoiceId.value}`
        : "/api/v1/outgoing-e-invoices/invoice",
      {
        method: invoiceId.value ? "PUT" : "POST",
        headers: version.value ? { "If-Match": String(version.value) } : {},
        body: {
          document: document.value,
          replaces_return: replacement || undefined,
          format: format.value,
          budget_id: budgetId.value,
          budget_distribution: budgetAllocation.value.lines,
          issuer_revision: issuer.value?.revision,
          include_additional_file: extraForRecipient.value,
          save_recipient: recipientChanged.value && saveRecipient.value === true,
          payment_days: Number(paymentDays.value),
          custom_payment_terms: customPaymentTerms.value,
          manual_invoice_date: manualInvoiceDate.value, manual_date_confirmed: manualInvoiceDate.value,
          notes: notes.value || null,
        },
        timeout: 145000,
      },
    );
    await draft.complete();
    progress.value = 'navigate';
    await nextTick();
    await navigateTo(`/rechnungen/RechnungsDetails?id=${result.id}`);
  }, 'save');
}
const money = (value: string) =>
  new Intl.NumberFormat("de-DE", {
    style: "currency",
    currency: form.waehrung || "EUR",
  }).format(Number(value));
onMounted(async () => {
  const restored = await draft.restore();
  if (restored) { loaded.value = true; loading.value = false; }
  await perform(async () => {
    const [issuerConfig, settings] = await Promise.all([
      $fetch<IssuerConfiguration>("/api/v1/issuer"),
      $fetch<{ settings: OutgoingSettings }>('/api/v1/outgoing/settings', { query: { for_editor: true } }),
    ]);
    issuer.value = issuerConfig;
    defaults.value = settings.settings;
    if (!restored) {
      paymentDays.value = settings.settings.payment_days;
      form.faelligkeitsdatum = dueDate(form.rechnungsdatum || '', paymentDays.value);
      lines.value = [newDocumentLine(1, defaults.value)];
    }
    if ((invoiceId.value || replacement) && !restored) {
      const saved = await $fetch<{
        document: Record<string, unknown> | null;
        format: "zugferd" | "xrechnung";
        version: number;
        budget_id: number;
        budget_distribution?: DistributionLine[] | null;
        notes: string | null;
        dispatch_data?: { include_additional_file?: boolean; payment_days: number; date_mode: string; custom_payment_terms?: boolean };
      }>(`/api/v1/outgoing-e-invoices/invoice/${invoiceId.value || replacement?.id}`);
      if (!saved.document)
        throw {
          data: {
            detail:
              "Für diese ältere Rechnung fehlen die vollständigen Erstellungsdaten. Bitte eine neue Rechnung erfassen und den alten Entwurf über die Rechnungsdetails nachvollziehbar verwerfen.",
          },
        };
      for (const key of Object.keys(form)) {
        form[key] =
          saved.document[key] == null ? "" : String(saved.document[key]);
      }
      if (form.lieferant_id === issuerConfig.profile?.lieferant_id) form.lieferant_id = '';
      const issued = String(saved.document.rechnungsdatum || today());
      const due = String(saved.document.faelligkeitsdatum || today());
      paymentDays.value = saved.dispatch_data?.payment_days ?? Math.max(14, Math.round((Date.parse(due) - Date.parse(issued)) / 86400000));
      manualInvoiceDate.value = saved.dispatch_data?.date_mode === 'manual';
      restorePaymentTerms(form.zahlungsbedingung_text || '', saved.dispatch_data?.custom_payment_terms);
      lines.value = saved.document.posten as DocumentLine[];
      format.value = saved.format;
      if (saved.dispatch_data?.include_additional_file) {
        deliveryPreference.value = { format: null, include_additional_file: true,
          name: form.kunde_name || '', email: form.kunde_email || '' };
      }
      if (replacement) {
        const { return_review: review } = await $fetch<InvoiceCorrections>(
          '/api/v1/invoice-corrections/invoice/' + replacement.id);
        if (!review?.pending || !review.allowed.length || !review.can_replace || saved.version !== replacement.version) {
          throw { data: { detail: 'Die Rückbuchung wurde geändert oder ist nicht mehr bearbeitbar. Bitte den Vorgang neu öffnen.' } };
        }
        sourceNumber.value = form.rechnungsnummer || '';
        form.rechnungsnummer = '';
        form.rechnungsdatum = today();
        manualInvoiceDate.value = false;
        form.faelligkeitsdatum = dueDate(today(), paymentDays.value);
        form.einleitung = `Diese Rechnung ersetzt die Rechnung ${sourceNumber.value}.\n\n${form.einleitung || ''}`.trim();
        if (replacement.pass_fee && Number(review.fee)) {
          const line = newDocumentLine(lines.value.length + 1, settings.settings);
          line.beschreibung = 'Bankgebühr zur Rückbuchung';
          line.einzelpreis_netto = returnFeeNet(review.fee!, line.umsatzsteuersatz);
          lines.value.push(line);
        }
        recipientSnapshot.value = Object.fromEntries(Object.entries(form).filter(([key]) => key.startsWith('kunde') || key === 'lieferant_id'));
      } else {
        version.value = saved.version;
      }
      budgetId.value = saved.budget_id;
      multipleBudgets.value = !!saved.budget_distribution?.length;
      sectionBudgets.value = {};
      for (const [index, line] of lines.value.entries()) {
        const allocation = saved.budget_distribution?.find(row => row.position === String(index + 1));
        if (line.abschnitt_id && allocation?.shares[0]) sectionBudgets.value[line.abschnitt_id] = allocation.shares[0].budget_id;
      }
      notes.value = saved.notes || "";
      notice.value =
        "Beim Überarbeiten werden die aktuellen Rechnungsstellerdaten verwendet. Bitte Kontoverbindung und Vorschau erneut prüfen.";
    }
    if (!restored && !invoiceId.value && !replacement && Number(route.query.recipient)) {
      const recipient = await $fetch<Choice>(`/api/v1/outgoing/recipients/${Number(route.query.recipient)}`);
      recipientId.value = recipient.id; useRecipient(recipient);
    }
    await nextTick();
    loaded.value = true;
  });
  await draft.start();
  loading.value = false;
});
</script>
<template>
  <div class="workspace-page outgoing-editor">
    <RechnungenInvoiceCreationProgress v-if="progress" :stage="progress" :format="format" />
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Ausgangsrechnungen</p>
        <h1 class="page-title">
          {{ replacement ? 'Ersatzrechnung erstellen' : invoiceId ? "Rechnung überarbeiten" : "Neue Rechnung" }}
        </h1>
      </div>
      <template #description><p class="page-description">
          Daten erfassen, Dokument prüfen und anschließend zur Freigabe
          speichern.
        </p></template>
      <template #actions>
        <NuxtLink class="secondary-button" to="/rechnungen/Rechnungsausgang">Zur Übersicht</NuxtLink>
        <details v-if="showSelfBilling && !invoiceId" class="creation-menu">
          <summary class="secondary-button" aria-label="Weitere Belegarten" title="Weitere Belegarten"><AppIcon name="more" /></summary>
          <NuxtLink class="secondary-button" to="/rechnungen/NeueRechnung?beleg=gutschrift">Gutschrift nach § 14 UStG erstellen</NuxtLink>
        </details>
      </template>
    </WorkspacePageHeader>
    <RechnungenInvoiceDraftNotice v-if="draft.ready.value" :restored="draft.restored.value" :dirty="draft.dirty.value" :saving-file="draft.savingFile.value" :error="draft.error.value" :disabled="busy" @discard="discardDraft" />
    <p v-if="error && (!loaded || !issuer?.profile)" ref="errorElement" class="error-box" role="alert" tabindex="-1">{{ error }}</p>
    <p v-if="replacement && sourceNumber" class="notice">
      Erst beim Speichern wird {{ sourceNumber }} intern geschlossen. Die neue Rechnung bekommt eine eigene Nummer und durchläuft die reguläre Freigabe und den Versand.
      <template v-if="replacement.pass_fee">Bitte die ergänzte Gebührenposition und ihre Steuerangaben prüfen.</template>
    </p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">Rechnungsdaten werden geladen …</p>
    <section
      v-else-if="loaded && !issuer?.profile"
      class="surface-card section"
    >
      <h2 class="section-title">Rechnungssteller einrichten</h2>
      <p>Für Ausgangsrechnungen fehlen noch die Vereins- und Kontodaten.</p>
      <NuxtLink
        v-if="can('issuer.manage')"
        class="primary-button"
        to="/administration/rechnungssteller"
        >Vereinsdaten einrichten</NuxtLink
      >
      <p v-else>
        Bitte den Kassierer oder die Administration um die Einrichtung bitten.
      </p>
    </section>
    <form v-else-if="loaded && issuer?.profile" ref="formElement" :aria-busy="busy" novalidate @submit.prevent="preview" @input="validation.refresh" @change="validation.refresh">
      <fieldset :disabled="busy" class="form-sections">
        <section class="surface-card section">
          <div class="section-heading">
            <h2 class="section-title">1. Rechnungssteller</h2>
            <NuxtLink
              v-if="can('issuer.manage')"
              to="/administration/rechnungssteller"
              >Vereinsdaten verwalten</NuxtLink
            >
          </div>
          <p>
            <strong>{{ issuer.profile.lieferant_name }}</strong
            ><br >{{ issuer.profile.lieferant_adresse }} ·
            {{ issuer.profile.lieferant_plz }}
            {{ issuer.profile.lieferant_ort }}
          </p>
          <p class="subtle">
            {{ issuer.profile.lieferant_email }} · IBAN
            {{ issuer.profile.iban }}
          </p>
        </section>
        <section class="surface-card section">
          <h2 class="section-title">2. Empfänger</h2>
          <AutocompleteChoice v-model="recipientId" label="Aus dem Adressbuch übernehmen" endpoint="/api/v1/outgoing/recipients" resolve-url="/api/v1/outgoing/recipients" placeholder="Empfängername eingeben …" @select="useRecipient" />
          <p v-if="deliveryPreference && !recipientChanged" class="subtle" role="status">
            Das Adressbuch empfiehlt {{ deliveryPreference.format === 'xrechnung' ? 'XRechnung' : deliveryPreference.format === 'zugferd' ? 'ZUGFeRD' : 'kein bestimmtes Format' }}.
            {{ extraForRecipient ? 'PDF und XML werden getrennt angehängt.' : 'Pro Beleg wird eine Datei angehängt.' }}
          </p>
          <p class="subtle">Neue oder geänderte Empfängerdaten können Sie im abschließenden Prüfschritt ins Adressbuch übernehmen. Bestehende Rechnungen bleiben unverändert.</p>
          <div class="field-grid">
            <label
              v-for="field in buyerFields"
              :key="field.key"
              class="form-field"
              >{{ field.label
              }}<input
                v-model="form[field.key]"
                :name="field.key"
                :type="field.type || 'text'"
                :required="field.required"
                :maxlength="field.maxlength || (field.key === 'kunde_land' ? 2 : 200)"
                :pattern="field.key === 'kunde_land' ? '[A-Z]{2}' : undefined"
                autocomplete="off"
            ></label>
          </div>
          <details :open="format === 'xrechnung'">
            <summary>Zusätzliche Empfängerangaben</summary>
            <div class="field-grid"><label v-for="field in buyerExtraFields" :key="field.key" class="form-field">{{ field.label }}<input v-model="form[field.key]" :name="field.key" :required="(field.key === 'kundennummer' && format === 'xrechnung') || (field.key === 'kunde_ust_idnr' && lines.some(line => ['AE', 'K'].includes(line.steuerkategorie)))" :maxlength="field.key === 'lieferant_id' || field.key === 'kundennummer' || field.key === 'bestellnummer' ? 100 : 50" :placeholder="field.key === 'lieferant_id' ? issuer.profile.lieferant_id || undefined : undefined"></label></div>
            <div class="field-grid">
              <label class="form-field"
                >Elektronische Empfängeradresse<input
                  v-model="form.kunde_endpoint" name="kunde_endpoint"
                  maxlength="200" ></label
              ><label class="form-field"
                >Adressschema<input
                  v-model="form.kunde_endpoint_scheme" name="kunde_endpoint_scheme"
                  maxlength="10"
                  placeholder="z. B. EM oder 0204"
              ></label>
            </div>
            <p class="subtle">
              Ohne abweichende Kennung wird die E-Mail-Adresse verwendet. Eine
              Leitweg-ID gehört zusätzlich in das Feld Käuferreferenz. Bei leerer Lieferantenkennung gilt der Vereinsstandard.
            </p>
          </details>
        </section>
        <section class="surface-card section">
          <h2 class="section-title">3. Rechnung und Zuordnung</h2>
          <div class="field-grid">
            <label class="form-field"
              >Rechnungsnummer<input
                v-model="form.rechnungsnummer" name="rechnungsnummer"
                readonly
                aria-describedby="number-hint"
                placeholder="Wird beim Erzeugen automatisch vergeben" ></label
            ><label class="form-field"
              >Format<select v-model="format" name="format">
                <option value="zugferd">
                  ZUGFeRD / Factur-X · PDF mit XML
                </option>
                <option value="xrechnung">
                  XRechnung · XML mit PDF-Leseansicht
                </option>
              </select></label
            ><div class="form-field">
              <span>Rechnungsdatum</span>
              <p v-if="!manualInvoiceDate" class="subtle">Automatisch am Versandtag</p>
              <label class="multiple-budgets"><input v-model="manualInvoiceDate" type="checkbox"> Manuelles Rechnungsdatum ausdrücklich festlegen</label>
              <input v-if="manualInvoiceDate" v-model="form.rechnungsdatum" name="rechnungsdatum" aria-label="Manuelles Rechnungsdatum" required type="date" :max="today()">
              <span v-if="manualInvoiceDate" class="subtle">Die Abweichung wird mit Ihrer Bestätigung dokumentiert. Die Zahlungsfrist beginnt trotzdem am Versandtag.</span>
            </div><label class="form-field">
              Zahlungsfrist (Tage)<input ref="deadlineInput" v-model.number="paymentDays" name="payment_days" required type="number" :min="MIN_PAYMENT_DAYS" max="365" step="1" aria-describedby="deadline-hint deadline-error">
              <span id="deadline-hint" class="subtle">{{ MIN_PAYMENT_DAYS }} bis 365 Tage ab Versand. Das Fälligkeitsdatum wird bei der endgültigen Erstellung berechnet.</span>
              <span v-if="deadlineError" id="deadline-error" class="field-error" role="alert">{{ deadlineError }}</span></label
            ><label class="form-field"
              >Leistungsbeginn<input
                v-model="form.leistung_beginn" name="leistung_beginn"
                type="date"
                :required="!!form.leistung_ende" ></label
            ><label class="form-field"
              >Leistungsende<input
                v-model="form.leistung_ende" name="leistung_ende"
                type="date"
                :required="!!form.leistung_beginn"
                :min="form.leistung_beginn" ></label>
            <details class="full-width" :open="lines.some(line => line.steuerkategorie === 'K') || !!form.lieferland">
              <summary>Lieferdatum und abweichende Lieferanschrift</summary><div class="field-grid">
                <label class="form-field">Lieferdatum<input v-model="form.lieferdatum" name="lieferdatum" type="date"></label>
                <label class="form-field">Tatsächliches Lieferland<input v-model="form.lieferland" name="lieferland" maxlength="2" pattern="[A-Z]{2}" :required="lines.some(line => line.steuerkategorie === 'K')" placeholder="Ländercode, z. B. DE"></label>
                <label v-if="form.lieferland" class="form-field">Straße<input v-model="form.lieferadresse" name="lieferadresse" required maxlength="250"></label>
                <label v-if="form.lieferland" class="form-field">Postleitzahl<input v-model="form.lieferplz" name="lieferplz" required maxlength="20"></label>
                <label v-if="form.lieferland" class="form-field">Ort<input v-model="form.lieferort" name="lieferort" required maxlength="100"></label>
              </div>
            </details>
            <label class="form-field"
              >Währung<input
                v-model="form.waehrung" name="waehrung"
                required
                maxlength="3"
                pattern="[A-Z]{3}" ></label
            >
            <BudgetChoice v-model="budgetId" data-invoice-field="budget_id" income required />
            <label class="multiple-budgets full-width"><input v-model="multipleBudgets" type="checkbox"> Mehrere Budgets</label>
            <label class="form-field full-width">Betreff<input v-model="form.betreff" name="betreff" maxlength="500"></label>
            <label class="form-field full-width">Anrede und Einleitung (optional)
              <textarea v-model="form.einleitung" name="einleitung" rows="6" maxlength="5000" :placeholder="defaultInvoiceIntroduction" />
              <span class="subtle">Erscheint vor den Positionen im PDF und wird in der E-Rechnung mitübermittelt. Anrede, Absätze und Hinweise zur Zuordnung können Sie frei formulieren.</span>
            </label>
          </div>
          <p id="number-hint" class="subtle">Die Rechnungsnummer wird automatisch vergeben und bleibt unveränderbar. Budgetkennung: {{ budgetId ? 'B' + budgetId : 'Budget noch auswählen' }}. Unbenutzte Nummern bleiben im Nummernregister nachvollziehbar.</p>
          <details>
            <summary>Rechnungsvorlage verwenden</summary>
            <AutocompleteChoice v-model="templateId" label="Vorlage suchen" endpoint="/api/v1/outgoing/templates" resolve-url="/api/v1/outgoing/templates" :query="{ budget_id: budgetId || undefined }" @select="selectedTemplate = $event as unknown as InvoiceTemplate" />
            <p class="subtle">Das Übernehmen ersetzt Positionen, Betreff, Einleitung und Zahlungsbedingungen. Empfänger und Rechnungsnummer bleiben erhalten.</p>
            <button type="button" class="secondary-button" :disabled="!templateId" @click="applyTemplate">Vorlage übernehmen</button>
            <NuxtLink to="/rechnungen/vorlagen">Vorlagen verwalten</NuxtLink>
          </details>
        </section>
        <section class="surface-card section">
          <h2 class="section-title">4. Positionen</h2>
          <RechnungenOutgoingInvoiceSections v-model="lines" v-model:budgets="sectionBudgets" :multiple-budgets="multipleBudgets" :standard-budget="budgetId" :defaults="defaults" :currency="form.waehrung || 'EUR'" />
        </section>
        <section class="surface-card section">
          <h2 class="section-title">5. Zahlung und interne Hinweise</h2>
          <div class="payment-terms">
            <label class="form-field">Zahlungsbedingungen
              <textarea
                id="payment-terms-text"
                ref="paymentTermsInput"
                v-model="paymentTerms" name="zahlungsbedingung_text"
                :readonly="!customPaymentTerms"
                :placeholder="!customPaymentTerms ? 'Bitte oben eine gültige Zahlungsfrist eingeben.' : undefined"
                :rows="discountTerms && !customPaymentTerms ? 4 : 2"
                maxlength="500"
              />
              <span v-if="customPaymentTerms && discountTerms" class="subtle discount-terms">{{ discountTerms }}</span>
            </label>
            <button
              v-if="!customPaymentTerms" type="button" class="secondary-button"
              aria-controls="payment-terms-text" @click="changePaymentTermsMode(true)"
            >Text anpassen</button>
            <button
              v-else type="button" class="secondary-button"
              aria-controls="payment-terms-text" @click="changePaymentTermsMode(false)"
            >Automatischen Text verwenden</button>
          </div>
          <details>
            <summary>Skonto und Vorauszahlungen</summary>
            <div class="field-grid">
              <label class="form-field"
                >Skonto in %<input
                  v-model="form.skonto_prozent" name="skonto_prozent"
                  inputmode="decimal" pattern="[0-9]{1,3}([.,][0-9]{1,2}0*)?" ></label
              ><label class="form-field"
                >Skontofrist in Tagen<input
                  :value="form.skonto_tage" name="skonto_tage"
                  type="number"
                  min="1"
                  max="365"
                  :required="Number(discountRate) > 0"
                  @input="form.skonto_tage = ($event.target as HTMLInputElement).value" ></label
              ><label class="form-field"
                >Bereits gezahlter Betrag<input
                  v-model="form.vorausgezahlt" name="vorausgezahlt"
                  inputmode="decimal" pattern="[0-9]+([.,][0-9]{1,2}0*)?" ></label
              ><label class="form-field"
                >Rundung (max. ±0,99)<input
                  v-model="form.rundungsbetrag" name="rundungsbetrag"
                  inputmode="decimal"
                  pattern="-?0([.,][0-9]{1,2}0*)?"
              ></label>
            </div>
            <p class="subtle">
              Skonto wird als Bedingung angegeben und nicht vorab vom Zahlbetrag
              abgezogen.
            </p>
          </details>
          <label class="form-field"
            >Interne Notiz<textarea
              v-model="notes" name="notes"
              rows="2"
              maxlength="5000"
            /><span class="subtle"
              >Wird nicht in PDF oder XML übernommen.</span
            ></label
          >
        </section>
        <section class="surface-card section">
          <h2 class="section-title">6. Prüfen und speichern</h2>
          <p>
            Die technische Prüfung erzeugt noch keine Buchung und versendet
            keine Nachricht. Beim Speichern werden die geprüften Dokumente
            gemeinsam mit der Rechnung abgelegt. Liegt die Vorschau länger zurück,
            werden die Dokumente dabei erneut erzeugt und geprüft.
          </p>
          <button ref="previewTrigger" class="primary-button" :disabled="busy" type="submit">
            {{ progress === 'number' || progress === 'generate' ? 'Dokumente werden verarbeitet …' : previewCurrent ? 'Geprüfte Rechnung öffnen' : 'Dokumente erzeugen und prüfen' }}
          </button>
          <RechnungenInvoiceFormErrors :validation="validation" />
          <p v-if="error && !previewOpen" ref="errorElement" class="error-box" role="alert" tabindex="-1">{{ error }}</p>
          <EInvoiceValidationReport v-if="report && !previewCurrent" :report="report" context="outgoing" />
        </section>
      </fieldset>
    </form>
    <RechnungenInvoicePreviewDialog
      v-if="previewOpen && previewCurrent && generated && pdf" :title="`Geprüfte Rechnung ${form.rechnungsnummer}`"
      :pdf="pdf" :pdf-url="pdfUrl" :pdf-name="`Rechnung_${form.rechnungsnummer?.replaceAll('/', '_')}.pdf`"
      :xml-url="format === 'xrechnung' ? xmlUrl : undefined" :xml-name="`Rechnung_${form.rechnungsnummer?.replaceAll('/', '_')}.xml`"
      :busy="busy" @close="closePreview"
    >
      <template #subtitle><p class="subtle">Zu zahlen {{ money(generated.totals.payable) }}</p></template>
      <div class="total-grid">
        <div><span>Netto</span><strong>{{ money(generated.totals.net) }}</strong></div>
        <div><span>Umsatzsteuer</span><strong>{{ money(generated.totals.tax) }}</strong></div>
        <div><span>Brutto</span><strong>{{ money(generated.totals.gross) }}</strong></div>
      </div>
      <EInvoiceValidationReport v-if="report" :report="report" context="outgoing" />
      <fieldset
        v-if="recipientChanged" ref="recipientChoice" class="recipient-confirmation" :disabled="busy"
        :aria-describedby="recipientChoiceError && saveRecipient === null ? 'recipient-choice-error' : undefined"
      >
        <legend>Empfänger ins Adressbuch übernehmen?</legend>
        <p class="subtle">{{ form.kunde_name }} für spätere Rechnungen im Budget B{{ budgetId }} speichern. Vorhandene Einträge bleiben erhalten.</p>
        <label><input v-model="saveRecipient" type="radio" :value="true" name="save-recipient" :aria-invalid="recipientChoiceError && saveRecipient === null"> Ja, Empfänger speichern</label>
        <label><input v-model="saveRecipient" type="radio" :value="false" name="save-recipient" :aria-invalid="recipientChoiceError && saveRecipient === null"> Nein, nur für diese Rechnung verwenden</label>
        <p v-if="recipientChoiceError && saveRecipient === null" id="recipient-choice-error" class="error-box" role="alert">Bitte auswählen, ob der Empfänger ins Adressbuch übernommen werden soll.</p>
      </fieldset>
      <p v-if="!manualInvoiceDate" class="subtle">Rechnungsdatum und Fälligkeit werden vor dem Versand endgültig gesetzt.</p>
      <p v-if="error" ref="errorElement" class="error-box" role="alert" tabindex="-1">{{ error }}</p>
      <template #actions>
        <button class="primary-button" type="button" :disabled="busy" @click="save">
          {{ progress === 'save' || progress === 'navigate' ? 'Rechnung wird gespeichert …' : replacement ? 'Original schließen und Ersatzrechnung speichern' : invoiceId ? 'Überarbeitung speichern' : 'Rechnung zur Freigabe speichern' }}
        </button>
      </template>
    </RechnungenInvoicePreviewDialog>
  </div>
</template>
<style scoped>
.creation-menu{position:relative;z-index:5}
.creation-menu summary{cursor:pointer;list-style:none;padding-inline:12px}
.creation-menu summary::-webkit-details-marker{display:none}
.creation-menu summary svg{width:20px;height:20px;stroke-width:3}
.creation-menu>a{position:absolute;right:0;top:calc(100% + 6px);width:max-content;max-width:80vw;text-align:left;background:var(--surface);box-shadow:0 6px 24px #0002}
.multiple-budgets{display:flex;gap:10px;align-items:center;font-size:13px;min-height:44px}
.recipient-confirmation{border:1px solid var(--line);border-radius:12px;padding:18px;display:grid;gap:12px;margin:20px 0}.recipient-confirmation legend{font-weight:700;padding:0 6px}.recipient-confirmation label{display:flex;align-items:center;gap:10px;min-height:36px}
.full-width { grid-column: 1 / -1; }
.form-sections {
  border: 0;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 20px;
  min-width: 0;
}
.section {
  padding: 24px;
  display: grid;
  gap: 16px;
  min-width: 0;
}
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.section > button {
  justify-self: start;
}
.payment-terms {
  display: grid;
  gap: 10px;
}
.discount-terms {
  white-space: pre-line;
}
.payment-terms button {
  justify-self: start;
}
summary {
  padding: 12px 0;
  min-height: 44px;
  cursor: pointer;
  font-weight: 600;
}
.document-actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.total-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}
.total-grid div {
  display: grid;
  gap: 6px;
  padding: 14px;
  background: var(--surface-subtle);
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.error-box {
  white-space: pre-line;
}
.notice {
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  padding: 16px;
  border-radius: 10px;
}
h3 {
  font-weight: 650;
}
.text-button {
  min-height: 44px;
  padding: 8px 12px;
  text-decoration: underline;
}
textarea {
  resize: vertical;
  min-width: 0;
  max-width: 100%;
}
a {
  overflow-wrap: anywhere;
}
@media (max-width: 760px) {
  .total-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 540px) {
  .section {
    padding: 18px;
  }
  .field-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .document-actions > * {
    width: 100%;
    text-align: center;
  }
  .section-heading {
    align-items: start;
  }
}
</style>
