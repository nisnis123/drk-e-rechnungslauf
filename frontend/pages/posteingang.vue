<template>
  <div class="workspace-page inbox-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Rechnungsbearbeitung</p><h1 class="page-title">Posteingang</h1>
      </div>
      <template #description><p class="page-description">{{ canManage ? 'Eine E-Mail, ein Arbeitsvorgang: Original prüfen, Budget wählen und Rechnung weitergeben.' : 'Rechnungsanhänge aus den Ihnen zugeordneten Budgets prüfen und erfassen.' }}</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="selected = null; perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <nav v-if="canManage" class="tabs" aria-label="Posteingangsbereiche">
      <button v-for="item in sections" :key="item.key" class="secondary-button" :aria-current="section === item.key ? 'page' : undefined" :disabled="busy" @click="section = item.key; skip = 0; selected = null; perform(load)">{{ item.label }}</button>
    </nav>
    <template v-if="section === 'documents'">
      <p v-if="documentId" class="notice">Verlinkter Rechnungseingang <NuxtLink class="secondary-button" to="/posteingang">Alle Vorgänge anzeigen</NuxtLink></p>
      <section v-if="canManage && returnedTotal && !documentId" class="surface-card card"><h2 class="section-title">Zurück ans Sekretariat</h2><p>Diese bereits erfassten Rechnungen warten auf eine neue Budgetzuordnung. Ihre Freigabe ist pausiert.</p><p v-for="item in returned" :key="item.id"><NuxtLink class="secondary-button" :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + item.id">{{ item.invoice_number }} · {{ item.supplier_name }}</NuxtLink></p><div v-if="returnedTotal > 25" class="actions"><button :disabled="busy || returnedSkip === 0" class="secondary-button" @click="returnedSkip -= 25; perform(loadReturned)">Zurück</button><span>{{ returnedSkip + 1 }}–{{ Math.min(returnedSkip + 25, returnedTotal) }} / {{ returnedTotal }}</span><button :disabled="busy || returnedSkip + 25 >= returnedTotal" class="secondary-button" @click="returnedSkip += 25; perform(loadReturned)">Weiter</button></div></section>
      <div v-if="!selected" class="toolbar"><label class="form-field">Anzeige<select v-model="state" :disabled="busy" @change="skip = 0; perform(load)"><option value="open">Offene Vorgänge</option><option v-if="canManage" value="unassigned">Ohne Zuordnung</option><option value="all">Alle Vorgänge</option></select></label><span class="subtle">{{ total }} E-Mails in Ihrem Zugriffsbereich</span></div>
      <p v-if="!busy && !docs.length" class="surface-card empty-state">{{ documentId ? 'Der verlinkte Vorgang ist nicht verfügbar oder liegt außerhalb Ihres aktuellen Zugriffsbereichs.' : 'Keine Dokumente in dieser Ansicht. Automatisch eingelesene Anhänge erscheinen hier, sobald ein Postfach verbunden ist und passende Nachrichten eingegangen sind.' }}</p>
      <div v-if="!selected" class="mail-list">
        <section v-for="group in mailGroups" :key="group.id" class="surface-card mail-case">
          <header class="mail-case-heading"><span class="mail-icon"><AppIcon name="inbox" /></span><div><p class="page-eyebrow">E-Mail · {{ date(group.imported_at) }}</p><h2>{{ group.subject || 'Rechnungseingang' }}</h2><p class="subtle">{{ group.sender || 'Nachricht aus Ihrem Zugriffsbereich' }}</p></div><span v-if="group.items.length > 1" class="badge">{{ group.items.length }} Anhänge / Vorgänge</span></header>
          <p v-if="group.items.length > 1" class="mail-hint">Mehrere Anhänge in einer E-Mail: Beim Bearbeiten wählen Sie das Rechnungsoriginal. Nur tatsächlich getrennte Rechnungen werden als eigene Vorgänge erfasst.</p>
          <article v-for="doc in group.items" :key="doc.id" class="mail-document">
            <div class="document-info"><strong>{{ doc.filename }}</strong><p class="subtle">{{ status(doc.status) }} · {{ doc.budget_name || 'Budget noch zuordnen' }} · {{ originalLabel(doc.source_kind) }}</p><p v-if="doc.original_count > 1" class="subtle">{{ doc.original_count }} zusammengehörige Originale</p><p v-if="doc.needs_attachment_review" class="subtle">Weitere Anhänge beim Bearbeiten einordnen.</p><p v-if="doc.duplicate_count" class="duplicate">Gleicher Dateiinhalt bereits vorhanden. Vor der Erfassung auf Dubletten prüfen.</p><p v-if="doc.error_code" class="error-box">{{ errorLabel(doc.error_code) }}</p><p v-if="doc.read_only" class="subtle">Zur Information an die Leitung · Bearbeitung durch das Sekretariat.</p></div>
            <div class="actions"><button v-if="!doc.read_only && !['converted', 'ignored'].includes(doc.status)" class="primary-button" :disabled="busy" @click="open(doc)">Bearbeiten</button><NuxtLink v-if="doc.invoice_id" class="secondary-button" :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + doc.invoice_id">Rechnung öffnen</NuxtLink><a v-if="!doc.error_code" class="text-link" :href="base + '/documents/' + doc.id + '/file'">Original ↗</a></div>
          </article>
          <button v-if="canManage" class="text-link mail-context-link" :disabled="busy" @click="showMessage(group.id)">E-Mail ansehen / abschließen</button>
        </section>
      </div>
      <section v-if="selected" ref="editor" class="surface-card card editor" tabindex="-1">
        <div class="item-heading"><div><p class="page-eyebrow">Rechnung erfassen</p><h2 class="section-title">{{ selected.filename }}</h2></div><button class="secondary-button" :disabled="busy" @click="selected = null; perform(load)">Zurück zum Posteingang</button></div>
        <ol class="intake-steps" aria-label="Erfassung in drei Schritten"><li><a href="#mail-original"><span>1</span><strong>Original</strong><small>Ist das die richtige Rechnung?</small></a></li><li><a href="#mail-data"><span>2</span><strong>Angaben &amp; Budget</strong><small>Mit dem Original vergleichen.</small></a></li><li><a href="#mail-confirm"><span>3</span><strong>Freigabe</strong><small>Prüfung bestätigen und weitergeben.</small></a></li></ol>
        <EInvoiceValidationReport v-if="preview" :report="preview.pruefbericht" compact class="intake-validation" />
        <LoadingState v-if="busy" :label="progress" detail="Bereits geprüfte Originale werden wiederverwendet. Falls erforderlich, wird die technische Prüfung aktualisiert." />
        <p v-if="error" ref="editorError" class="error-box" role="alert" tabindex="-1">{{ error }}</p>
        <fieldset class="editor-fields" :disabled="busy" :aria-busy="busy">
        <InboxAttachmentBundle v-if="attachmentBundle && (attachmentBundle.originals.length > 1 || attachmentBundle.needs_review)" :bundle="attachmentBundle" :selected-id="selected.id" :disabled="busy" @select="selectSource" @resolve="resolveAttachments" />
        <InboxMailText :key="selected.id + ':' + selected.version" :document-id="selected.id" />
        <div v-if="!selected.error_code" class="mail-intake-layout">
          <aside v-if="originalUrl" id="mail-original" class="mail-original"><h3>1. Original ansehen</h3><RechnungenOriginalPreview :url="originalUrl" :filename="selected.filename" :pdf="selected.media_type === 'application/pdf'" /></aside>
          <div id="mail-data" class="mail-fields"><h3>2. Angaben &amp; Budget prüfen</h3>
          <div v-if="Object.keys(fieldErrors).length" ref="errorSummary" tabindex="-1" class="error-box" role="alert"><strong>Bitte folgende Angaben korrigieren:</strong><ul><li v-for="(message, field) in fieldErrors" :key="field"><a :href="'#mail-' + field" @click.prevent="focusField(field)">{{ message }}</a></li></ul></div>
          <div class="budget-assignment">
            <BudgetChoice v-if="canManage || !selected.budget_id" id="mail-budget_id" v-model="budgetId" :income="kind === 'credit'" :label="multipleBudgets ? 'Standardbudget' : 'Budget'" required @update:model-value="reviewed = false" />
            <div v-else class="current-budget"><AppIcon name="wallet" /><div><span>{{ multipleBudgets ? 'Standardbudget' : 'Budget' }} · zuständiges Referat</span><strong>{{ selected.budget_name || '#' + selected.budget_id }}</strong></div></div>
            <BudgetReassignment v-if="selected.can_reassign" :key="selected.id + ':' + selected.version" :document-id="selected.id" :budget-id="selected.budget_id" :version="selected.version" :label="canManage ? 'An anderes Referat übergeben' : 'Budget ändern'" @done="assignmentDone" />
          </div>
          <RechnungenIncomingDocumentKind
            v-if="preview && !selected.incoming_cancellation_id" :model-value="kind" :allow-reference="kindRules.allowReference"
            :fixed="kindRules.fixed" :allow-standalone="kindRules.allowStandalone" @update:model-value="changeKind" />
          <RechnungenIncomingCancellationIntake v-if="correction || selected.incoming_cancellation_id" :key="selected.id" :document-id="selected.id" :version="selected.version" :budget-id="selected.budget_id" :existing-case-id="selected.incoming_cancellation_id" :disabled="attachmentBundle?.needs_review" />
          <p v-if="requirements" class="subtle">* Pflichtfeld<span v-if="preview?.structured"> · Kerndaten aus dem geprüften Original</span></p>
          <RechnungenInvoiceDocumentPreview v-if="preview?.metadata?.posten?.length" :metadata="preview.metadata" :report="preview.pruefbericht" positions-only />
          <p v-else-if="preview" class="subtle">Keine ausgelesenen Positionen. Bitte im Original prüfen.</p>
          <form v-if="preview && !correction && !selected.incoming_cancellation_id" class="invoice-form" novalidate @submit.prevent="convert">
            <label v-for="field in inputFields" :key="field.key" class="form-field" :class="{ wide: field.key === 'iban' || field.key === 'description' || field.key === 'notes' }">{{ intakeLabel(field.key, field.label, kind === 'credit') }}{{ required(field.key) || (kind === 'credit' && field.key === 'supplier_name') ? ' *' : ' (optional)' }}<input :id="'mail-' + field.key" v-model="invoice[field.key]" :required="required(field.key)" :type="field.type || 'text'" :inputmode="field.decimal ? 'decimal' : undefined" :maxlength="field.max || 100" :aria-invalid="!!fieldErrors[field.key]" :aria-describedby="fieldErrors[field.key] ? 'mail-error-' + field.key : undefined" autocomplete="off" @input="delete fieldErrors[field.key]; reviewed = false" @blur="checkField(field.key)"><span v-if="fieldErrors[field.key]" :id="'mail-error-' + field.key" class="field-error">{{ fieldErrors[field.key] }}</span></label>
            <RechnungenIncomingCorrections class="wide" :corrections="sourceCorrections" />
            <div id="mail-budget_distribution" class="wide" tabindex="-1">
              <label class="check"><input v-model="multipleBudgets" type="checkbox" @change="distributionChanged"> Mehrere Budgets</label>
              <RechnungenIncomingBudgetDistribution
                v-if="multipleBudgets" v-model="budgetDistribution" :standard-budget="budgetId"
                :total="invoice.amount" :currency="invoice.currency" :structured="preview.structured"
                :metadata="preview.metadata ? { ...preview.metadata } : null" @update:model-value="distributionChanged"
              />
            </div>
            <RechnungenIncomingPaymentChoice v-if="kind !== 'credit'" v-model="paymentMethod" class="wide" :hint="preview.direct_debit_hint" @update:model-value="reviewed = false" />
            <label v-if="!preview.structured" class="form-field wide">Grundlage der manuellen Prüfung *<textarea id="mail-review_reason" v-model="reviewReason" :aria-invalid="!!fieldErrors.review_reason" required minlength="10" maxlength="2000" rows="3" /></label>
            <h3 id="mail-confirm" class="wide">3. Zur Freigabe erfassen</h3>
            <label class="check wide"><input id="mail-reviewed" v-model="reviewed" :aria-invalid="!!fieldErrors.reviewed" type="checkbox" required> Ich habe die Angaben mit dem Original abgeglichen und auf eine doppelte Erfassung geprüft.</label>
            <button class="primary-button wide" :disabled="busy || !requirements || attachmentBundle?.needs_review">{{ busy ? 'Rechnung wird verarbeitet …' : kind === 'credit' ? 'Gutschrift zur Freigabe erfassen' : 'Rechnung erfassen & zur Freigabe geben' }}</button>
          </form>
          </div>
        </div>
        <details v-if="canManage" class="ignore-options"><summary>Keine Rechnung / Dublette? Vorgang zurückstellen</summary><form class="ignore-form" @submit.prevent="ignore">
          <h3>Dokument zurückstellen</h3><p class="subtle">Für Dubletten und fachfremde Anhänge. Das Dokument bleibt mit Begründung unter „Alle Dokumente“ erhalten.</p>
          <label class="form-field">Begründung<textarea v-model="ignoreReason" required minlength="5" maxlength="500" rows="2" /></label>
          <button class="secondary-button" :disabled="busy || ignoreReason.trim().length < 5">Als erledigt zurückstellen</button>
        </form></details>
        </fieldset>
      </section>
    </template>
    <template v-else-if="section === 'messages'">
      <p class="subtle">Das Sekretariat verwaltet vollständige Nachrichten. Zuständige Budgetverantwortliche und Kasse sehen den begleitenden Mailtext beim Dokument und bei der Rechnung.</p>
      <div class="toolbar"><label class="form-field">Anzeige<select v-model="messageState" :disabled="busy" @change="skip = 0; perform(load)"><option value="open">Offene Nachrichten</option><option value="all">Alle Nachrichten einschließlich erledigter</option></select></label></div>
      <p v-if="pendingActions || failedActions" class="notice" role="status">Postfach: {{ pendingActions }} Verschiebungen ausstehend, {{ failedActions }} benötigen Prüfung. <button class="secondary-button" :disabled="busy" @click="messageState = 'all'; skip = 0; perform(load)">Alle Nachrichten anzeigen</button></p>
      <p v-if="!busy && !messages.length" class="surface-card empty-state">Keine Nachrichten in dieser Ansicht.</p>
      <article v-for="mail in messages" :key="mail.id" class="surface-card item"><h2>{{ mail.subject || '(Ohne Betreff)' }}</h2>
        <p class="subtle">{{ mail.sender || 'Absender nicht lesbar' }} · {{ date(mail.imported_at) }} · {{ status(mail.status) }}</p>
        <p v-if="mail.mailbox_action" :class="mail.mailbox_action.state === 'failed' ? 'error-box' : 'subtle'">{{ moveLabel(mail.mailbox_action) }}</p>
        <p v-if="mail.error_code" class="error-box">{{ errorLabel(mail.error_code) }}</p><button class="secondary-button" :disabled="busy" @click="showMessage(mail.id)">Nachricht ansehen</button></article>
    </template>
    <template v-else>
      <section class="surface-card card">
        <h2 class="section-title">Zuordnungsregeln</h2><p class="subtle">Eine genaue Kombination aus Absender und Käuferreferenz ordnet erfolgreich geprüfte E-Rechnungen einem Budget zu, auch bei XML in einem PDF. Absenderangaben sind kein Echtheitsnachweis. Bei unklaren oder ungeprüften Angaben übernimmt das Sekretariat die Zuordnung; Freigaben erfolgen immer separat.</p>
        <article v-for="rule in rules" :key="rule.id" class="rule"><div><strong>{{ rule.label }}</strong><p class="subtle">{{ rule.sender }} · {{ rule.buyer_reference }} · Budget #{{ rule.budget_id }}</p></div>
          <button class="secondary-button" :disabled="busy" @click="toggleRule(rule)">{{ rule.active ? 'Deaktivieren' : 'Aktivieren' }}</button></article>
        <form class="invoice-form" @submit.prevent="createRule">
          <h3 class="wide">Neue Regel</h3><label class="form-field">Bezeichnung<input v-model="ruleForm.label" required maxlength="100"></label>
          <label class="form-field">Exakte Absenderadresse<input v-model="ruleForm.sender" type="email" required maxlength="254"></label>
          <label class="form-field wide">Exakte Bestellreferenz<input v-model="ruleForm.buyer_reference" required maxlength="100"></label>
          <BudgetChoice v-model="ruleForm.budget_id" class="wide" required /><button class="primary-button wide" :disabled="busy || !ruleForm.budget_id">Regel speichern</button>
        </form>
      </section>
    </template>
    <nav v-if="!selected && section !== 'rules' && total > 25" class="actions pagination" aria-label="Ergebnisseiten"><button class="secondary-button" :disabled="busy || skip === 0" @click="skip -= 25; perform(load)">Zurück</button><span>Seite {{ Math.floor(skip / 25) + 1 }}</span><button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; perform(load)">Weiter</button></nav>
    <dialog ref="mailDialog" class="mail-dialog" aria-labelledby="mail-preview-title"><template v-if="currentMessage"><div class="item-heading"><h2 id="mail-preview-title">{{ currentMessage.subject || '(Ohne Betreff)' }}</h2><button class="secondary-button" autofocus @click="mailDialog?.close()">Schließen</button></div>
      <p>{{ currentMessage.sender || 'Absender unbekannt' }}</p><pre>{{ currentMessage.preview_text || 'Keine lesbare Textvorschau vorhanden.' }}</pre>
      <p class="subtle">Die Original-E-Mail kann ungeprüfte Anhänge enthalten. Bei ausgesonderten Dateien die zuständige IT hinzuziehen.</p>
      <a class="secondary-button" :href="base + '/messages/' + currentMessage.id + '/original'">Originalnachricht (.eml) herunterladen</a>
      <p v-if="currentMessage.disposition_reason">{{ status(currentMessage.status) }}: {{ currentMessage.disposition_reason }}</p>
      <p v-if="currentMessage.mailbox_action" role="status">{{ moveLabel(currentMessage.mailbox_action) }}</p>
      <button v-if="currentMessage.mailbox_action?.state === 'failed'" class="secondary-button" :disabled="busy" @click="retryMove">Verschieben erneut versuchen</button>
      <form v-if="currentMessage.can_dispose" class="ignore-form" @submit.prevent="disposeMessage">
        <h3>Nachricht abschließen</h3>
        <p class="subtle">Die Nachricht und alle noch nicht übernommenen Anhänge verschwinden aus der offenen Ansicht. Originale bleiben unter „Alle Nachrichten“ erhalten.</p>
        <label class="form-field">Einordnung<select v-model="disposition"><option value="irrelevant">Irrelevant für die Rechnungsbearbeitung</option><option value="spam">Spam</option><option value="fraud">Betrugsverdacht / Fraud</option></select></label>
        <p class="subtle">{{ disposition === 'irrelevant' ? 'Die Mail im externen Postfach bleibt unverändert, damit sie dort beantwortet werden kann.' : 'Die Mail wird im Postfach als gelesen markiert und in den Unterordner „Spam“ verschoben.' }}</p>
        <label class="form-field">Begründung<textarea v-model="dispositionReason" required minlength="5" maxlength="500" rows="3" /></label>
        <button class="primary-button" :disabled="busy || dispositionReason.trim().length < 5">{{ disposition === 'irrelevant' ? 'Als irrelevant abschließen' : 'Als Spam / Fraud abschließen' }}</button>
      </form>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    </template></dialog>
  </div>
</template>
<script setup lang="ts">
import { incomingKind, intakeLabel, intakeDescription, type IncomingKind } from '~/types/incomingCancellation';
import { distributionError, distributionPayload, type DistributionDraft } from '~/utils/budgetDistribution';
import { ibanError, intakeLabels } from '~/utils/incomingValidation';
import { incomingCorrections } from '~/utils/incomingCorrections';
import type { DocumentValidationReport } from '~/types/documentValidation';
import { originalLabel, type InboxDocument as Document, type InboxBundle } from '~/types/inboxBundle';
definePageMeta({ middleware: ['auth'] });

interface Preview { metadata?: import('~/utils/inboxPreview').InboxMetadata; direct_debit_hint?: string | null; suggested: Record<string, unknown>; structured: boolean; document_type?: string; pruefbericht: DocumentValidationReport }
interface MailboxAction { target: string; state: string; error_code?: string; paused: boolean }
interface Message { id: string; subject: string; sender: string | null; status: string; error_code: string | null; imported_at: string; preview_text?: string; version: number; can_dispose?: boolean; disposition_reason?: string; mailbox_action?: MailboxAction }
interface Rule { id: string; label: string; sender: string; buyer_reference: string; budget_id: number; active: boolean; version: number }
const { can } = useAccess(); const canManage = computed(() => can('inbox.manage'));
const route = useRoute();
const documentId = computed(() => typeof route.query.document === 'string' ? route.query.document : undefined);
const { requirements, fieldErrors, loadRequirements, required, validate, apiError } = useIncomingRequirements();
const originalUrl = ref(''); const errorSummary = ref<HTMLElement>();
const editorError = ref<HTMLElement>();
function focusField(field: string) { window.document.getElementById('mail-' + field)?.focus(); }
async function showErrors() { await nextTick(); errorSummary.value?.focus(); errorSummary.value?.scrollIntoView({ block: 'nearest' }); }
function clearOriginal() { if (originalUrl.value) URL.revokeObjectURL(originalUrl.value); originalUrl.value = ''; }
function checkField(field: string) {
  if (field === 'amount' && kind.value === 'credit' && !invoice.payment_amount && !preview.value?.structured) {
    invoice.payment_amount = invoice.amount;
    delete fieldErrors.value.payment_amount;
  }
  if (field !== 'iban') return;
  const issue = ibanError(invoice.iban);
  if (issue) fieldErrors.value.iban = issue;
  else delete fieldErrors.value.iban;
}
const base = '/api/v1/inbox';
const sections = [{ key: 'documents', label: 'Vorgänge' }, { key: 'messages', label: 'Nachrichten' }, { key: 'rules', label: 'Zuordnungsregeln' }];
const section = ref('documents'); const state = ref('open'); const skip = ref(0); const total = ref(0);
const messageState = ref('open'); const pendingActions = ref(0); const failedActions = ref(0);
const disposition = ref('irrelevant'); const dispositionReason = ref('');
const returned = ref<{ id: string; invoice_number: string; supplier_name: string }[]>([]); const returnedTotal = ref(0); const returnedSkip = ref(0);
interface MailGroup { id: string; subject: string | null; sender: string | null; imported_at: string; items: Document[] }
const mailGroups = ref<MailGroup[]>([]);
const docs = ref<Document[]>([]); const messages = ref<Message[]>([]); const rules = ref<Rule[]>([]);
const attachmentBundle = ref<InboxBundle | null>(null);
const selected = ref<Document | null>(null); const budgetId = ref<number | null>(null); const editor = ref<HTMLElement>();
const multipleBudgets = ref(false);
const budgetDistribution = ref<DistributionDraft[]>([]);
const mailDialog = ref<HTMLDialogElement>(); const currentMessage = ref<Message | null>(null);
const busy = ref(false); const error = ref(''); const notice = ref(''); const reviewed = ref(false); const ignoreReason = ref('');
const activity = useActivity(); const progress = ref('');
let operation: ReturnType<typeof activity.begin> | undefined;
let previewRequest: AbortController | undefined;
function setProgress(label: string) { progress.value = label; operation?.update(label); }
const emptyInvoice = () => ({ invoice_number: '', supplier_name: '', description: '', amount: '', currency: 'EUR', iban: '', vat_id: '', invoice_date: '', due_date: '', payment_amount: '', notes: '' });
const invoice = reactive(emptyInvoice());
const inputFields = (Object.keys(emptyInvoice()) as (keyof typeof invoice)[]).map(key => ({ key, label: intakeLabels[key], type: ['invoice_date', 'due_date'].includes(key) ? 'date' : 'text', decimal: ['amount', 'payment_amount'].includes(key), max: key === 'vat_id' ? 50 : key === 'notes' ? 5000 : key === 'description' ? 500 : key === 'supplier_name' ? 255 : key === 'currency' ? 3 : 100 }));
const preview = ref<Preview | null>(null); const reviewReason = ref('');
const paymentMethod = ref<'transfer' | 'direct_debit'>('transfer');
const sourceCorrections = computed(() => incomingCorrections(preview.value?.suggested || {}, invoice));
const kind = ref<IncomingKind>('invoice');
const kindRules = computed(() => incomingKind(preview.value));
const correction = computed(() => kind.value === 'correction');
function changeKind(next: IncomingKind) {
  const before = intakeDescription(invoice.supplier_name, kind.value === 'credit');
  kind.value = next;
  reviewed.value = false;
  if (invoice.description === before) invoice.description = intakeDescription(invoice.supplier_name, next === 'credit');
}
const ruleForm = reactive({ label: '', sender: '', buyer_reference: '', budget_id: null as number | null });
const date = (value: string) => new Date(value.endsWith('Z') ? value : value + 'Z').toLocaleString('de-DE');
const statuses: Record<string, string> = { new: 'Ohne Zuordnung', assigned: 'Zugeordnet', converted: 'Als Rechnung erfasst', ignored: 'Zurückgestellt', quarantined: 'Ausgesondert', review: 'Zur Bearbeitung', no_documents: 'Keine direkt bearbeitbaren Anhänge', parsing: 'Wird eingelesen', processed: 'Bearbeitet', irrelevant: 'Irrelevant', spam: 'Spam', fraud: 'Betrugsverdacht / Fraud' };
const status = (value: string) => statuses[value] || value;
const errors: Record<string, string> = {
  INVALID_XML: 'Die XML-Datei ist beschädigt oder enthält unzulässige externe Verweise.',
  DOCUMENT_REJECTED: 'Das Dokument ist beschädigt, nicht unterstützt oder überschreitet die sicheren Verarbeitungsgrenzen.',
  UNSUPPORTED_XML_DOCUMENT: 'Die XML-Datei hat keinen unterstützten Rechnungstyp.',
  CONTENT_TYPE_MISMATCH: 'Dateiendung und Dateiinhalt stimmen nicht überein.',
  UNSUPPORTED_ATTACHMENT: 'Dieses Dateiformat wird nicht als Rechnungsanhang unterstützt.',
  NESTED_MESSAGE_ATTACHMENT: 'Eine weitergeleitete Nachricht wurde nicht automatisch geöffnet.',
  NO_SUPPORTED_DOCUMENT: 'Keine direkt bearbeitbaren Rechnungsanhänge gefunden.',
  EMPTY_ATTACHMENT: 'Die Nachricht enthält einen leeren Anhang.',
  ATTACHMENT_SIZE_LIMIT: 'Mindestens ein Anhang überschreitet die zulässige Größe.',
  ATTACHMENT_COUNT_LIMIT: 'Die Nachricht enthält mehr Anhänge als zulässig.',
  MESSAGE_TOO_LARGE: 'Die Nachricht überschreitet die zulässige Gesamtgröße.',
  MIME_RESOURCE_LIMIT: 'Die Nachricht konnte innerhalb der Verarbeitungsgrenzen nicht gelesen werden.',
  MIME_PARSE_FAILED: 'Die Nachricht konnte nicht zuverlässig gelesen werden.',
  GRAPH_NOT_FOUND: 'Die Nachricht war beim Abruf nicht mehr im Postfach vorhanden.',
  IMAP_MESSAGE_GONE: 'Die Nachricht war beim Abruf nicht mehr im Postfach vorhanden.',
};
const errorLabel = (code: string) => errors[code] || 'Die Nachricht benötigt eine manuelle Prüfung durch die zuständige IT.';
function moveLabel(action: MailboxAction) {
  if (action.state === 'done') return 'Im Postfach als gelesen markiert und nach „' + action.target + '“ verschoben.';
  if (action.paused) return 'Verschieben nach „' + action.target + '“ wartet auf die Aktivierung des ursprünglichen Postfachs.';
  const reasons: Record<string, string> = {
    IMAP_MOVE_UNSUPPORTED: 'Der IMAP-Server unterstützt kein sicheres Verschieben mit MOVE. Bitte den Mailanbieter prüfen.',
    IMAP_UIDVALIDITY_CHANGED: 'Die Ordnerkennung wurde geändert. Die ursprüngliche Nachricht muss im Postfach geprüft werden.',
    IMAP_MOVE_SOURCE_MISSING: 'Die Nachricht ist nicht mehr im Quellordner. Das Verschiebeergebnis muss im Postfach geprüft werden.',
    MESSAGE_FOLDER_CHANGED: 'Die Nachricht wurde außerhalb des Tools in einen anderen Ordner verschoben.',
    GRAPH_NOT_FOUND: 'Die ursprüngliche Nachricht wurde im Postfach nicht gefunden.',
    GRAPH_ACCESS_DENIED: 'Microsoft verweigert die Änderung. Bitte die Postfach-Schreibberechtigung prüfen.',
    IMAP_FOLDER_CREATE_FAILED: 'Der Zielordner konnte nicht angelegt oder geöffnet werden. Bitte die Schreibberechtigung prüfen.',
  };
  if (action.state === 'failed') return 'Verschieben nach „' + action.target + '“ nicht bestätigt. ' + (reasons[action.error_code || ''] || 'Bitte die Postfachverbindung prüfen und danach erneut versuchen.');
  return 'Als gelesen markieren und nach „' + action.target + '“ verschieben: ' + (action.error_code ? 'erneuter Versuch ausstehend.' : 'ausstehend.');
}
async function perform(work: () => Promise<void>, label = 'Posteingang wird aktualisiert …') {
  if (busy.value) return;
  busy.value = true; error.value = ''; notice.value = '';
  progress.value = label; operation = activity.begin(label);
  try { await work(); } catch (e) {
    error.value = apiError(e);
    if (Object.keys(fieldErrors.value).length) await showErrors();
    else if (selected.value) { await nextTick(); editorError.value?.focus(); editorError.value?.scrollIntoView({ block: 'nearest' }); }
  }
  finally { operation.finish(); operation = undefined; busy.value = false; }
}
async function loadReturned() { const result = await $fetch<{ items: typeof returned.value; total: number }>(base + '/unassigned-invoices', { query: { skip: returnedSkip.value } }); returned.value = result.items; returnedTotal.value = result.total; }
async function load() {
  if (section.value === 'rules') { rules.value = (await $fetch<{ items: Rule[] }>(base + '/rules')).items; return; }
  if (section.value === 'messages') {
    const result = await $fetch<{ items: Message[]; total: number; pending_actions: number; failed_actions: number }>(base + '/messages', { query: { skip: skip.value, state: messageState.value } });
    messages.value = result.items; total.value = result.total; pendingActions.value = result.pending_actions; failedActions.value = result.failed_actions; return;
  }
  const results = await Promise.allSettled([
    $fetch<{ items: Document[]; total: number; groups: MailGroup[] }>(base + '/documents', { query: { group_by_mail: true, skip: skip.value, state: documentId.value ? 'all' : state.value, document_id: documentId.value } })
      .then(result => { docs.value = result.items; mailGroups.value = result.groups; total.value = result.total; }),
    canManage.value ? loadReturned() : Promise.resolve(),
  ]);
  for (const result of results) if (result.status === 'rejected') throw result.reason;
}
async function open(doc: Document, keepSource = false) {
  if (busy.value) return;
  clearOriginal(); fieldErrors.value = {}; attachmentBundle.value = null;
  selected.value = doc; budgetId.value = doc.budget_id; reviewed.value = false; ignoreReason.value = ''; reviewReason.value = ''; preview.value = null; kind.value = 'invoice';
  multipleBudgets.value = false;
  budgetDistribution.value = [];
  Object.assign(invoice, emptyInvoice());
  await perform(async () => {
    await nextTick(); editor.value?.focus(); editor.value?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (doc.error_code) return;
    const bundle = keepSource
      ? await $fetch<InboxBundle>(base + '/documents/' + doc.id + '/bundle')
      : await $fetch<InboxBundle>(base + '/documents/' + doc.id + '/bundle/prepare', { method: 'POST', body: { version: doc.version } });
    attachmentBundle.value = bundle; doc = bundle.document; selected.value = doc; budgetId.value = doc.budget_id;
    previewRequest = new AbortController();
    const signal = previewRequest.signal;
    const results = await Promise.allSettled([
      loadRequirements(),
      $fetch<Preview>(base + '/documents/' + doc.id + '/preview', { method: 'POST', body: { version: doc.version }, timeout: 130000, retry: 0, signal })
        .then(result => {
          if (signal.aborted) return;
          preview.value = result;
          kind.value = kindRules.value.initial;
          paymentMethod.value = result.direct_debit_hint ? 'direct_debit' : 'transfer';
          for (const key of Object.keys(invoice) as (keyof typeof invoice)[]) {
            if (result.suggested[key] != null) invoice[key] = String(result.suggested[key]);
          }
          invoice.description = intakeDescription(invoice.supplier_name, kind.value === 'credit');
        }),
      $fetch<Blob>(base + '/documents/' + doc.id + '/file', { responseType: 'blob', signal })
        .then(blob => { if (!signal.aborted) originalUrl.value = URL.createObjectURL(new Blob([blob], { type: doc.media_type })); }),
    ]);
    for (const result of results) if (result.status === 'rejected') { preview.value = null; throw result.reason; }
  }, 'Rechnungsdaten und Original werden geladen …');
}
async function selectSource(id: string) {
  if (busy.value) return;
  let next: Document | undefined;
  await perform(async () => { next = (await $fetch<InboxBundle>(base + '/documents/' + id + '/bundle')).document; });
  if (next) await open(next, true);
}
async function resolveAttachments(assignments: Record<string, string>) {
  let next: Document | undefined;
  await perform(async () => {
    const result = await $fetch<InboxBundle>(base + '/documents/' + selected.value!.id + '/bundle', {
      method: 'PUT', body: { versions: attachmentBundle.value!.versions, assignments }, retry: 0 });
    next = result.document;
  }, 'Anhänge werden zugeordnet …');
  if (next) { await open(next, true); notice.value = 'Anhänge zugeordnet. Bitte die Rechnungsdaten prüfen und den Vorgang erfassen.'; }
}
async function assignmentDone() { selected.value = null; await perform(load); notice.value = 'Zuordnung gespeichert. Die zuständige Stelle kann das Dokument jetzt bearbeiten.'; }
function ignore() { return perform(async () => {
  await $fetch(base + '/documents/' + selected.value!.id + '/ignore', { method: 'POST', body: { version: selected.value!.version, reason: ignoreReason.value } });
  selected.value = null; await load(); notice.value = 'Dokument mit Begründung zurückgestellt.';
}); }
function distributionChanged() {
  delete fieldErrors.value.budget_distribution;
  reviewed.value = false;
}
async function convert() {
  if (busy.value) return;
  if (attachmentBundle.value?.needs_review) { error.value = 'Bitte zuerst die weiteren Anhänge zuordnen.'; return; }
  if (!preview.value || !validate({ ...invoice, budget_id: budgetId.value }, reviewed.value, reviewReason.value, preview.value.structured)) { await showErrors(); return; }
  if (multipleBudgets.value) {
    const issue = distributionError(budgetDistribution.value, invoice.amount);
    if (issue) {
      fieldErrors.value.budget_distribution = issue;
      await showErrors();
      return;
    }
  }
  return perform(async () => {
  const result = await $fetch<{ invoice_id: string }>(base + '/documents/' + selected.value!.id + '/invoice', { method: 'POST', timeout: 130000, retry: 0,
    body: { version: selected.value!.version, is_supplier_credit: kind.value === 'credit', reviewed: reviewed.value, review_reason: reviewReason.value || null, invoice: { ...preview.value?.suggested, ...invoice,
    amount: invoice.amount.replace(',', '.'), currency: invoice.currency.toUpperCase(), iban: invoice.iban || null, vat_id: invoice.vat_id.trim() || null, payment_amount: invoice.payment_amount ? invoice.payment_amount.replace(',', '.') : null, notes: invoice.notes || null,
    invoice_date: invoice.invoice_date ? invoice.invoice_date + 'T00:00:00' : null, due_date: invoice.due_date ? invoice.due_date + 'T00:00:00' : null,
    budget_id: budgetId.value, is_outgoing: false, payment_method: kind.value === 'credit' ? 'transfer' : paymentMethod.value, extraction_source: 'mailbox_reviewed',
    budget_distribution: multipleBudgets.value ? distributionPayload(budgetDistribution.value) : null } } });
  setProgress('Rechnung gespeichert. Ansicht wird geöffnet …');
  await navigateTo('/rechnungen/RechnungseingangEinzelansicht?id=' + result.invoice_id);
}, 'Original wird geprüft und Rechnung gespeichert …'); }
function showMessage(id: string) { return perform(async () => { disposition.value = 'irrelevant'; dispositionReason.value = ''; currentMessage.value = await $fetch<Message>(base + '/messages/' + id); await nextTick(); mailDialog.value?.showModal(); }); }
function disposeMessage() { return perform(async () => {
  const message = currentMessage.value!;
  await $fetch(base + '/messages/' + message.id + '/disposition', { method: 'POST', retry: 0,
    body: { version: message.version, kind: disposition.value, reason: dispositionReason.value } });
  mailDialog.value?.close(); currentMessage.value = null; selected.value = null; await load();
  notice.value = disposition.value === 'irrelevant' ? 'Nachricht als irrelevant abgeschlossen. Das externe Postfach bleibt unverändert.' : 'Nachricht abgeschlossen. Das Verschieben nach „Spam“ ist vorgemerkt.';
}); }
function retryMove() { return perform(async () => {
  const message = currentMessage.value!;
  await $fetch(base + '/messages/' + message.id + '/retry-move', { method: 'POST', retry: 0, body: { version: message.version } });
  currentMessage.value = await $fetch<Message>(base + '/messages/' + message.id); await load();
}); }
function createRule() { return perform(async () => { await $fetch(base + '/rules/new', { method: 'PUT', body: ruleForm }); Object.assign(ruleForm, { label: '', sender: '', buyer_reference: '', budget_id: null }); await load(); notice.value = 'Regel für künftig importierte Dokumente gespeichert.'; }); }
function toggleRule(rule: Rule) { return perform(async () => { const { id, ...value } = rule; await $fetch(base + '/rules/' + id, { method: 'PUT', body: { ...value, active: !rule.active } }); await load(); }); }
watch(selected, value => { if (!value) clearOriginal(); });
watch(documentId, () => { section.value = 'documents'; skip.value = 0; selected.value = null; perform(load); });
onBeforeUnmount(() => { previewRequest?.abort(); clearOriginal(); });
onMounted(() => perform(load));
</script>
<style scoped>
.intake-validation{margin-bottom:20px}.editor-fields :deep(.mail-text){padding:0 14px;margin:12px 0 20px}.editor-fields :deep(.mail-text>summary){min-height:44px;padding:12px 0}.budget-assignment{padding:16px;background:var(--surface-subtle);border:1px solid var(--line);border-radius:12px;margin-bottom:20px}.current-budget{display:flex;align-items:center;gap:12px}.current-budget>svg{width:22px;height:22px;color:var(--muted);flex-shrink:0}.current-budget>div{display:grid;gap:4px;min-width:0;overflow-wrap:anywhere}.current-budget span{font-size:.75rem;color:var(--muted)}.current-budget strong{font-size:.9rem;line-height:1.5}.budget-assignment :deep(.routing){margin-bottom:0}

.mail-list{display:grid;gap:20px}.mail-case{overflow:hidden}.mail-case-heading{display:flex;gap:16px;padding:24px;align-items:start;background:var(--surface-subtle);border-bottom:1px solid var(--line)}.mail-case-heading>div{min-width:0;flex:1}.mail-case-heading h2{font-size:1.15rem;font-weight:700;margin:6px 0;overflow-wrap:anywhere}.mail-icon{display:grid;place-items:center;width:42px;height:42px;background:var(--surface);border:1px solid var(--line);border-radius:12px;flex-shrink:0}.mail-icon svg{width:22px;height:22px}.mail-document{display:flex;justify-content:space-between;align-items:center;gap:20px;padding:20px 24px}.mail-document+.mail-document{border-top:1px solid var(--line)}.document-info{min-width:0;flex:1}.document-info strong{overflow-wrap:anywhere}.document-info p{margin-top:6px;line-height:1.5}.mail-hint{margin:16px 24px 0;padding:12px;border-left:3px solid var(--accent-line);font-size:.85rem;line-height:1.6;color:var(--muted)}.text-link{color:var(--accent-text);font-size:.85rem;padding:10px 0;text-decoration:underline;background:none;border:0;cursor:pointer}.mail-context-link{margin:0 24px 14px}.intake-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));list-style:none;padding:0;margin:0 0 24px;gap:12px}.intake-steps a{height:100%;display:grid;grid-template-columns:32px minmax(0,1fr);gap:4px 10px;padding:16px;background:var(--surface-subtle);border:1px solid var(--line);border-radius:10px;color:inherit;text-decoration:none}.intake-steps span{grid-row:span 2;width:30px;height:30px;border-radius:50%;background:var(--surface);color:var(--accent-text);display:grid;place-items:center;font-weight:700}.intake-steps strong{font-size:.85rem}.intake-steps small{font-size:.75rem;color:var(--muted);line-height:1.5}.mail-fields>h3,.mail-original>h3{margin:0 0 16px}.mail-fields>div.invoice-document-preview{margin:20px 0;padding:18px;background:var(--surface-subtle);border-radius:10px}.ignore-options{margin-top:24px;border-top:1px solid var(--line)}summary{cursor:pointer;padding:14px 0;min-height:44px;font-size:.85rem;font-weight:600}#mail-original,#mail-data,#mail-confirm{scroll-margin-top:90px}@media(max-width:800px){.intake-steps{gap:6px}.intake-steps a{display:flex;flex-direction:column;padding:10px;gap:8px}.intake-steps small{display:none}.intake-steps strong{font-size:.75rem}.intake-steps span{width:26px;height:26px}.mail-document{align-items:stretch;flex-direction:column;gap:12px}.mail-case-heading{padding:18px}.mail-case-heading .badge{display:none}.mail-document{padding:18px}.mail-icon{display:none}}

.bundle-summary { display:flex; flex-wrap:wrap; gap:8px 18px; padding:14px 16px; border:1px solid var(--accent-line); border-radius:10px; background:var(--surface-subtle); font-size:.86rem; }.bundle-summary span { color:var(--muted); }.bundle-pending { font-size:.85rem; line-height:1.6; padding:12px 16px; border-left:3px solid var(--accent); background:var(--surface-subtle); }
.editor-fields { border: 0; padding: 0; margin: 0; min-width: 0; }.editor > .loading-feedback { margin-bottom: 20px; }
.mail-fields, .mail-original { min-width: 0; }.field-error { color: var(--danger-text); font-size: 13px; line-height: 1.5; }[aria-invalid=true] { border-color: var(--danger-line); }.error-box ul { padding-left: 22px; line-height: 1.8; }.error-box a { text-decoration: underline; }
@media(min-width:1200px) { .mail-intake-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 28px; align-items: start; }.mail-original { position: sticky; top: 20px; } }.card, .item { padding: clamp(18px, 3vw, 28px); margin-bottom: 18px; }.item h2 { font-size: 1.1rem; margin: 0; overflow-wrap: anywhere; }
.item-heading, .toolbar, .rule { display: flex; justify-content: space-between; align-items: start; gap: 16px; }.item-heading > div { min-width: 0; }.toolbar { align-items: end; margin: 20px 0; }.toolbar label { min-width: 240px; }
.actions, .tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }.tabs [aria-current] { background: var(--accent); color: var(--on-accent); }.item .actions { margin-top: 18px; }
.invoice-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }.wide { grid-column: 1 / -1; }.check { display: flex; gap: 10px; align-items: start; line-height: 1.5; }.check input { margin-top: 5px; }
.editor { border: 2px solid var(--accent-line); scroll-margin-top: 24px; }.editor .item-heading { margin-bottom: 20px; }.editor p { margin: 12px 0; line-height: 1.6; }.assign { margin-top: 12px; }.editor h3 { margin-top: 24px; font-weight: 700; }.ignore-form { margin-top: 28px; border-top: 1px solid var(--line); padding-top: 12px; }.ignore-form button { margin-top: 12px; }
.notice { padding: 16px; border-radius: 10px; background: var(--surface-subtle); color: var(--success-text); }.duplicate { padding: 12px; background: var(--surface-subtle); border-radius: 8px; }.rule { padding: 18px 0; border-bottom: 1px solid var(--line); }.rule p { overflow-wrap: anywhere; }.pagination { justify-content: center; margin: 24px 0; }
.mail-dialog { width: min(760px, calc(100vw - 28px)); max-height: 85dvh; padding: 24px; border: 0; border-radius: 14px; }.mail-dialog::backdrop { background: #17202eb0; }.mail-dialog h2 { overflow-wrap: anywhere; }.mail-dialog pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; background: var(--surface-subtle); padding: 16px; border-radius: 8px; max-height: 45dvh; overflow: auto; }
@media (max-width: 640px) { .invoice-form { grid-template-columns: minmax(0, 1fr); }.editor { scroll-margin-top: 85px; }.toolbar { display: grid; }.toolbar label { min-width: 0; }.actions > *, .tabs > * { flex: 1 1 auto; }.item-heading, .rule { flex-wrap: wrap; }.mail-dialog { padding: 18px; } }
</style>
