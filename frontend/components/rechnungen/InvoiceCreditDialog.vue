<template>
  <Teleport to="body">
    <dialog ref="dialog" class="credit-dialog" aria-labelledby="credit-dialog-title" @cancel.prevent="!busy && emit('close')">
      <header class="heading">
        <div><p class="step">{{ step === 1 ? (full ? 'Grund · 1 von 2' : 'Positionen · 1 von 2') : (requiresApproval ? 'Einreichung · 2 von 2' : 'Texte und Versand · 2 von 2') }}</p><h2 id="credit-dialog-title">{{ documentLabel }} {{ edit ? 'überarbeiten' : 'erstellen' }}</h2><p class="subtle">Zur Rechnung {{ invoiceNumber }}</p></div>
        <button type="button" class="secondary-button" aria-label="Schließen" :disabled="busy" @click="emit('close')"><AppIcon name="close" /></button>
      </header>
      <form @submit.prevent="step === 1 ? advance() : openPreview(true)">
        <fieldset v-if="step === 1" :disabled="busy" class="fields">
          <legend>{{ full ? 'Vollständige Korrektur' : 'Positionen aus der Originalrechnung' }}</legend>
          <p v-if="full">Die Stornorechnung übernimmt sämtliche Positionen der Originalrechnung.</p>
          <div v-else class="positions">
            <div v-for="(line, index) in positions" :key="line.position" class="position">
              <label class="choice"><input v-model="selection[index]!.checked" type="checkbox"><span>{{ line.description }}<small>{{ invoiceQuantity(line.quantity) }} {{ invoiceUnit(line.unit, line.quantity) }} verfügbar · {{ line.tax }} % USt.</small></span></label>
              <span class="amount">{{ money(line.net) }} netto</span>
              <div v-if="selection[index]!.checked" class="position-fields">
                <label class="form-field">Menge<input v-model="selection[index]!.quantity" :aria-label="'Menge für ' + line.description" required inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,6}0*)?"></label>
                <label v-if="priceMode" class="form-field">Nachlass je Einheit netto<input v-model="selection[index]!.discount" :aria-label="'Nachlass für ' + line.description" required inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,6}0*)?"></label>
              </div>
            </div>
          </div>
          <label v-if="!full" class="choice"><input v-model="priceMode" type="checkbox"> Preisnachlass je Einheit erfassen</label>
          <label class="form-field">Interner Grund<input v-model.trim="reason" minlength="3" maxlength="300" required placeholder="Zum Beispiel reduzierter Leistungsumfang"></label>
        </fieldset>
        <fieldset v-else class="fields" :disabled="busy">
          <label v-if="!full" class="form-field">Anrede und Begleittext im PDF
            <textarea v-model.trim="intro" required maxlength="5000" rows="6" />
          </label>
          <div v-if="draft && !stale" class="preview-links">
            <strong>{{ documentLabel }} {{ draft.number }}</strong>
            <button type="button" class="secondary-button" @click="openPreview(false)">PDF ansehen</button>
          </div>
          <button v-else type="button" class="secondary-button preview-action" :disabled="(!full && !intro.trim()) || busy" @click="prepare(true)">{{ busy ? 'PDF wird geprüft …' : full ? 'Stornorechnung prüfen' : 'PDF mit aktuellem Text prüfen' }}</button>
          <EInvoiceValidationReport v-if="draft && !stale" :report="draft.validation_report" context="outgoing" compact />
          <template v-if="requiresApproval">
            <p class="subtle">Nach der Freigabe versendet die Kasse oder die Budgetverantwortung den Beleg. Anschließend bestätigt die Kasse die Rückzahlung.</p>
            <label class="form-field">IBAN für die Rückzahlung<input v-model.trim="refundIban" maxlength="42" autocomplete="off"></label>
          </template>
          <label v-else class="form-field">Versandweg<select v-model="method">
            <option value="email" :disabled="!draft?.email_available">Rechnungspostfach</option>
            <option value="manual">Bereits anderweitig zugestellt</option>
          </select></label>
          <template v-if="draft && ((requiresApproval || method === 'email') && draft.email_available || edit?.mail)">
            <p v-if="edit?.mail" class="notice">Bitte den Betrag in der individuellen Nachricht mit der neuen Vorschau abgleichen.</p>
            <p class="subtle">Empfänger {{ draft.recipient }}</p>
            <RechnungenMailAttachments
              v-model="draft.attachment_options.include_additional_file"
              :options="draft.attachment_options" :disabled="busy" />
            <label class="form-field">Betreff<input v-model.trim="subject" required maxlength="200"></label>
            <label class="form-field">Nachricht<textarea v-model.trim="body" required maxlength="10000" rows="6" /></label>
          </template>
          <label v-else-if="!requiresApproval && method === 'manual'" class="form-field">Nachweis der Zustellung
            <textarea v-model.trim="evidence" required minlength="10" maxlength="1000" rows="2" />
          </label>
        </fieldset>
        <p v-if="error && !previewOpen" class="error-box" role="alert">{{ error }}</p>
        <footer class="actions">
          <div class="effect" aria-live="polite">
            <strong>{{ full ? 'Vollstorno' : `${selected.length} ${selected.length === 1 ? 'Position' : 'Positionen'}` }}<template v-if="projectedCredit !== null"> · {{ money(projectedCredit) }}</template></strong>
            <p v-if="due !== null" class="subtle">{{ step === 1 ? 'Voraussichtlich ' : '' }}{{ due < 0 ? 'Guthaben' : 'noch offen' }} · {{ money(Math.abs(due)) }}</p>
            <p v-if="Number(balance.paid)" class="subtle">Erfasste Zahlungen {{ money(balance.paid) }}</p>
          </div>
          <div class="action-buttons">
            <button type="button" class="secondary-button" :disabled="busy" @click="step === 2 ? back() : emit('close')">{{ step === 2 ? (full ? 'Grund ändern' : 'Positionen ändern') : 'Abbrechen' }}</button>
            <button class="primary-button" :disabled="busy || (step === 1 ? !canAdvance : !draft || stale)">
              {{ busy ? 'Wird verarbeitet …' : step === 1 ? (requiresApproval ? 'Weiter zur Einreichung' : 'Weiter zu Texten und Versand') : `${documentLabel} prüfen` }}
            </button>
          </div>
        </footer>
      </form>
    </dialog>
  </Teleport>
  <RechnungenInvoicePreviewDialog
    v-if="previewOpen && draft && !stale" :title="`Geprüfte ${documentLabel} ${draft.number}`" :pdf="previewPdf" :pdf-url="documentUrl('pdf')"
    :pdf-name="draft.file_name" :xml-url="documentUrl('xml')" :xml-name="draft.xml_name" :busy="busy" @close="previewOpen = false">
    <template #subtitle><p class="subtle">Zur Rechnung {{ invoiceNumber }} · {{ money(draft.amount) }}</p></template>
    <EInvoiceValidationReport :report="draft.validation_report" context="outgoing" compact />
    <template v-if="confirmDispatch">
      <p v-if="requiresApproval">Auszahlung nach Freigabe und Zustellung · {{ money(draft.approval_amount || '0') }}</p>
      <p v-else-if="method === 'email'">Versand an {{ draft.recipient }}</p>
      <p v-else>Zustellung wird am Vorgang dokumentiert.</p>
    </template>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <template v-if="confirmDispatch" #actions="{ loading: pdfLoading }">
      <button type="button" class="primary-button" :disabled="busy || pdfLoading" @click="dispatch">
        {{ busy ? 'Wird verarbeitet …' : edit ? 'Änderungen zur Freigabe speichern' : requiresApproval ? 'Zur Freigabe einreichen' : method === 'manual' ? 'Zustellung dokumentieren' : 'Teilgutschrift versenden' }}
      </button>
    </template>
  </RechnungenInvoicePreviewDialog>
</template>

<script setup lang="ts">
import type { CreditDraft, CreditPosition, InvoiceBalance, RefundEdit } from '~/types/invoiceCorrection';
import { invoiceMoney, invoiceQuantity, invoiceUnit } from '~/utils/invoiceDisplay';
import { documentBlob, documentError } from '~/services/outgoingDocument';

const props = defineProps<{ invoiceId: string; invoiceNumber: string; version: number; currency: string; positions: CreditPosition[]; balance: InvoiceBalance; defaultIntro: string; full?: boolean; requiresApproval?: boolean; refundId?: string; edit?: RefundEdit }>();
const emit = defineEmits<{ close: []; saved: [] }>();
const dialog = ref<HTMLDialogElement>();
const step = ref<1 | 2>(1);
const selection = ref(props.positions.map(line => {
  const prior = props.edit?.selected.find(item => line.position === item.position);
  return { checked: !!prior, quantity: prior?.quantity ?? line.quantity, discount: prior?.unit_discount ?? '' };
}));
const priceMode = ref(!!props.edit?.selected.some(item => item.unit_discount));
const reason = ref(props.edit?.reason ?? ''), intro = ref(props.defaultIntro);
const subject = ref(props.edit?.mail?.subject ?? ''), body = ref(props.edit?.mail?.body ?? '');
const evidence = ref(''), refundIban = ref(props.edit?.refund_iban ?? '');
const documentLabel = computed(() => props.full ? 'Stornorechnung' : 'Teilgutschrift');
const busy = ref(false), error = ref(''), method = ref<'email' | 'manual'>('email');
type RevisionPreview = { pdf_sha256: string; xml_sha256: string; pdf_base64: string; xml_base64: string };
const draft = ref<CreditDraft & Partial<RevisionPreview>>();
const previewPdf = shallowRef<Blob>();
const urls = ref({ pdf: '', xml: '' });
function clearPreview() {
  for (const url of Object.values(urls.value)) if (url) URL.revokeObjectURL(url);
  urls.value = { pdf: '', xml: '' };
  previewPdf.value = undefined;
}
onBeforeUnmount(clearPreview);
const previewOpen = ref(false), confirmDispatch = ref(false);
let reservation: string | undefined;
const preparedIntro = ref('');
const base = `/api/v1/invoice-corrections/invoice/${props.invoiceId}`;
const money = (value: string | number) => invoiceMoney(value, props.currency);
const normalized = (value: string) => value.trim().replace(',', '.');
const selected = computed(() => props.positions.flatMap((line, index) => {
  const entry = selection.value[index]!;
  return entry.checked ? [{ line, quantity: normalized(entry.quantity), discount: normalized(entry.discount) }] : [];
}));
const stale = computed(() => preparedIntro.value !== intro.value.trim());
const estimate = computed(() => {
  if (props.full) return Number(props.balance.corrected);
  if (!selected.value.length) return null;
  const taxGroups = new Map<string, { cents: number; rate: number }>();
  for (const { line, quantity, discount } of selected.value) {
    const count = Number(quantity), unit = Number(priceMode.value ? discount : line.unit_net);
    if (!(count > 0) || count > Number(line.quantity) || !(unit > 0)) return null;
    const remaining = Math.round(Number(line.net) * 100);
    const requested = Math.round(unit * count * 100);
    const net = !priceMode.value && count === Number(line.quantity) ? Math.min(requested, remaining) : requested;
    if (net <= 0 || net > remaining) return null;
    const key = `${line.tax_category}:${line.tax}`;
    const group = taxGroups.get(key) || { cents: 0, rate: Number(line.tax) };
    group.cents += net;
    taxGroups.set(key, group);
  }
  return [...taxGroups.values()].reduce((total, { cents, rate }) => total + cents + Math.round(cents * rate / 100), 0) / 100;
});
const canAdvance = computed(() => estimate.value !== null && reason.value.length >= 3);
const projectedCredit = computed(() => draft.value ? Number(draft.value.amount) : estimate.value);
const due = computed(() => draft.value ? (props.requiresApproval ? -Number(draft.value.approval_amount || 0) : Number(draft.value.residual)) : estimate.value === null ? null :
  Number(props.balance.outstanding) - Number(props.balance.refundable) - estimate.value);
function documentUrl(kind: 'pdf' | 'xml') { return urls.value[kind] || `${base}/credit/${draft.value?.id}/${kind}`; }
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());
function back() { step.value = 1; draft.value = undefined; reservation = undefined; error.value = ''; }
async function advance() {
  if (!canAdvance.value) return;
  step.value = 2;
  await prepare();
}
const revisionUrl = `${base}/refund/${props.refundId}`;
function draftCommand() {
  return {
    expected_invoice_version: props.edit?.original_version ?? props.version,
    reservation: props.edit?.reservation ?? reservation, reason: reason.value,
    ...(props.edit ? { expected_refund_version: props.version } : {}),
    ...(props.full ? { kind: 'storno' } : { intro: preparedIntro.value,
      positions: selected.value.map(({ line, quantity, discount }) => ({ position: line.position, quantity,
        ...(priceMode.value ? { unit_discount: discount } : {}) })) }),
  };
}
async function prepare(showPreview = false) {
  if (!canAdvance.value || (!props.full && !intro.value.trim()) || busy.value) return;
  error.value = ''; busy.value = true;
  const previous = draft.value;
  const emailChanged = previous ? subject.value !== previous.mail.subject || body.value !== previous.mail.body : !!props.edit?.mail;
  try {
    if (preparedIntro.value !== intro.value.trim()) reservation = undefined;
    if (!props.edit) reservation ??= crypto.randomUUID();
    preparedIntro.value = intro.value.trim();
    clearPreview();
    if (props.edit) {
      const result = await $fetch<CreditDraft & RevisionPreview>(revisionUrl + '/preview', { method: 'POST', retry: 0, body: draftCommand() });
      previewPdf.value = documentBlob(result.pdf_base64, 'application/pdf');
      urls.value.pdf = URL.createObjectURL(previewPdf.value);
      urls.value.xml = URL.createObjectURL(documentBlob(result.xml_base64, 'application/xml'));
      result.attachment_options.include_additional_file = props.edit.include_additional_file;
      draft.value = result;
    } else {
      draft.value = await $fetch<CreditDraft>(base + '/draft', { method: 'POST', retry: 0, body: draftCommand() });
    }
    if (previous) draft.value.attachment_options.include_additional_file = previous.attachment_options.include_additional_file;
    if (!previous || !draft.value.email_available) method.value = draft.value.email_available ? 'email' : 'manual';
    if (!emailChanged) { subject.value = draft.value.mail.subject; body.value = draft.value.mail.body; }
  } catch (issue) { draft.value = undefined; error.value = documentError(issue); }
  finally { busy.value = false; }
  if (showPreview && draft.value) openPreview(false);
}
function openPreview(dispatching: boolean) {
  if (!draft.value || stale.value || busy.value) return;
  confirmDispatch.value = dispatching;
  previewOpen.value = true;
  error.value = '';
}
async function dispatch() {
  if (!draft.value || stale.value || !confirmDispatch.value || busy.value) return;
  error.value = ''; busy.value = true;
  try {
    const mail = { subject: subject.value, body: body.value, include_additional_file: draft.value.attachment_options.include_additional_file };
    if (props.edit) {
      await $fetch(revisionUrl, { method: 'PUT', retry: 0, body: {
        ...draftCommand(), refund_iban: refundIban.value || null, mail,
        pdf_sha256: draft.value.pdf_sha256, xml_sha256: draft.value.xml_sha256,
      } });
    } else {
      await $fetch(`${base}/credit/${draft.value.id}/dispatch`, { method: 'POST', retry: 0, body: {
        expected_invoice_version: draft.value.expected_invoice_version,
        ...(props.requiresApproval ? { method: 'approval', refund_iban: refundIban.value || null, mail }
          : method.value === 'manual' ? { method: 'manual', evidence: evidence.value } : { method: 'email', mail }),
      } });
    }
    emit('saved');
  } catch (issue) { error.value = documentError(issue); }
  finally { busy.value = false; }
}
</script>

<style scoped>
.credit-dialog{width:min(720px,calc(100vw - 24px));max-height:calc(100dvh - 24px);overflow:auto;border:1px solid var(--line);border-radius:16px;background:var(--surface);color:var(--text);padding:24px}
.credit-dialog::backdrop{background:#06132199}.heading,.actions,.action-buttons,.preview-links{display:flex;flex-wrap:wrap;gap:12px;align-items:center}.heading,.actions{justify-content:space-between}.heading{margin-bottom:20px}.heading h2{font-size:21px;margin:2px 0}.subtle,small{color:var(--muted);font-size:13px}.step{color:var(--accent-text);font-size:12px;font-weight:650}.heading p,.effect p{margin:0}
.fields{display:grid;gap:12px;min-width:0;margin:0;padding:0;border:0}.fields legend{margin-bottom:5px;font-weight:650}.position{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:start;padding:12px 0;border-bottom:1px solid var(--line)}.choice{display:flex;align-items:start;gap:9px;font-size:14px}.choice input{margin-top:4px;flex-shrink:0}.choice small{display:block;margin-top:3px}.amount{font-size:13px;font-variant-numeric:tabular-nums}.position-fields{grid-column:1/-1;display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));margin-inline-start:24px}.form-field{margin:0}.preview-action{justify-self:start}.actions{margin-top:17px;padding-top:13px;border-top:1px solid var(--line)}.action-buttons{justify-content:flex-end}.effect{font-variant-numeric:tabular-nums}.error-box{margin-top:12px;white-space:pre-line}
@media(max-width:600px){.credit-dialog{padding:16px}.actions{align-items:flex-start}.action-buttons{width:100%}.position-fields{margin-inline-start:0}}
</style>
