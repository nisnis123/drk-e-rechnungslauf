<template>
  <div class="workspace-page inbox-page" :class="{ editing: selected }">
    <WorkspacePageHeader v-if="!selected">
      <div><p class="page-eyebrow">Rechnungsbearbeitung</p><h1 class="page-title">Posteingang</h1>
      </div>
      <template #description><p class="page-description">{{ canManage ? 'Eine E-Mail, ein Arbeitsvorgang: Original prüfen, Budget wählen und Rechnung weitergeben.' : 'Rechnungsanhänge aus den Ihnen zugeordneten Budgets prüfen und erfassen.' }}</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="selected = null; perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <InboxAttachmentDialog
      v-if="reviewBundle" :files="reviewBundle" :busy="busy" :progress="progress" :error="error"
      :sender="mailGroups.find(group => group.id === reviewBundle?.document.message_id)?.sender"
      @resolve="resolveAttachments" @retry="retryAttachment" @close="closeFolders" />
    <p v-if="error && !selected && !reviewBundle" class="error-box" role="alert">{{ error }}</p><p v-if="notice && !selected" class="notice" role="status">{{ notice }}</p>
    <div v-if="!selected" class="inbox-bar">
      <div class="inbox-views">
        <nav v-if="canManage" class="inbox-tabs" aria-label="Posteingangsbereiche">
          <button
            v-for="item in sections" :key="item.key" type="button" class="workspace-tab"
            :aria-current="section === item.key ? 'page' : undefined" :disabled="busy"
            @click="section = item.key; skip = 0; selected = null; perform(load)">
            <AppIcon :name="item.icon" />{{ item.label }}
          </button>
        </nav>
        <span v-if="!selected && section === 'documents'" class="subtle inbox-total">
          {{ total }} {{ total === 1 ? 'E-Mail' : 'E-Mails' }}<span> in Ihrem Zugriffsbereich</span>
        </span>
      </div>
      <label v-if="!selected" class="form-field inbox-filter">
        Anzeige
        <select v-if="section === 'documents'" v-model="state" :disabled="busy" @change="skip = 0; perform(load)">
          <option value="open">Offene Vorgänge</option>
          <option v-if="canManage" value="unassigned">Ohne Zuordnung</option>
          <option value="all">Alle Vorgänge</option>
        </select>
        <select v-else v-model="messageState" :disabled="busy" @change="skip = 0; perform(load)">
          <option value="open">Offene Nachrichten</option>
          <option value="all" title="Alle Nachrichten einschließlich erledigter">Alle Nachrichten</option>
        </select>
      </label>
    </div>
    <template v-if="section === 'documents'">
      <section v-if="duplicateRequests.length && !selected && !documentId" class="surface-card card duplicate-requests">
        <h2 class="section-title">Dubletten zur Klärung</h2>
        <p v-for="item in duplicateRequests" :key="item.document_id || item.id">
          <NuxtLink v-if="item.document_id" class="text-link" :to="'/posteingang?document=' + item.document_id">Eingang {{ item.filename }} prüfen →</NuxtLink>
          <NuxtLink v-else class="text-link" :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + item.id">Rechnung {{ item.invoice_number }} prüfen →</NuxtLink>
        </p>
      </section>
      <p v-if="documentId && !selected" class="notice linked-entry">Verlinkter Rechnungseingang <NuxtLink class="secondary-button" to="/posteingang">Alle Vorgänge anzeigen</NuxtLink></p>
      <section v-if="canManage && returnedTotal && !documentId && !selected" class="surface-card card"><h2 class="section-title">Zurück ans Sekretariat</h2><p>Diese bereits erfassten Rechnungen warten auf eine neue Budgetzuordnung. Ihre Freigabe ist pausiert.</p><p v-for="item in returned" :key="item.id"><NuxtLink class="secondary-button" :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + item.id">{{ item.invoice_number }} · {{ item.supplier_name }}</NuxtLink></p><div v-if="returnedTotal > 25" class="actions"><button :disabled="busy || returnedSkip === 0" class="secondary-button" @click="returnedSkip -= 25; perform(loadReturned)">Zurück</button><span>{{ returnedSkip + 1 }}–{{ Math.min(returnedSkip + 25, returnedTotal) }} / {{ returnedTotal }}</span><button :disabled="busy || returnedSkip + 25 >= returnedTotal" class="secondary-button" @click="returnedSkip += 25; perform(loadReturned)">Weiter</button></div></section>
      <p v-if="!busy && !selected && !docs.length" class="surface-card empty-state">{{ documentId ? 'Der verlinkte Vorgang ist nicht verfügbar oder liegt außerhalb Ihres aktuellen Zugriffsbereichs.' : 'Keine Dokumente in dieser Ansicht. Automatisch eingelesene Anhänge erscheinen hier, sobald ein Postfach verbunden ist und passende Nachrichten eingegangen sind.' }}</p>
      <div v-if="!selected" class="mail-list">
        <section v-for="group in mailGroups" :key="group.id" class="surface-card mail-case">
          <header class="mail-case-heading"><span class="mail-icon"><AppIcon name="inbox" /></span><div><p class="page-eyebrow">E-Mail · {{ date(group.imported_at) }}</p><h2>{{ group.subject || 'Rechnungseingang' }}</h2><p class="subtle">{{ group.sender || 'Nachricht aus Ihrem Zugriffsbereich' }}</p></div><span v-if="group.items.length > 1" class="badge">{{ group.items.length }} Anhänge / Vorgänge</span></header>
          <p v-if="canManage && group.items.some(item => item.needs_attachment_review)" class="mail-hint">Beim Bearbeiten ordnen Sie zuerst die Anhänge dieser E-Mail den Vorgängen zu.</p>
          <article v-for="doc in group.items" :key="doc.id" class="mail-entry">
            <RechnungenDuplicateNotice compact :report="doc.duplicate_check" :documents="doc.duplicate_documents" :current="doc.comparison" />
            <p v-if="doc.duplicate_request" class="mail-hint">Klärung angefordert von {{ doc.duplicate_request.actor }}<template v-if="doc.duplicate_request.reason"> · {{ doc.duplicate_request.reason }}</template></p>
            <div class="mail-document">
            <div class="document-info"><strong>{{ doc.filename }}</strong><p class="subtle">{{ status(doc.status) }} · {{ doc.budget_name || 'Budget noch zuordnen' }} · {{ originalLabel(doc.source_kind, doc.validation_report) }}</p>
              <p v-if="doc.rule_conflict" class="rule-conflict">Die Regeln verweisen auf unterschiedliche Budgets. Bitte manuell zuordnen.</p>
              <p v-if="doc.original_count > 1" class="subtle">{{ doc.original_count }} zusammengehörige Originale</p><p v-if="doc.needs_attachment_review" class="subtle">Weitere Anhänge beim Bearbeiten einordnen.</p><p v-if="doc.error_code" class="error-box">{{ errorLabel(doc.error_code) }}</p><p v-if="doc.read_only" class="subtle">Zur Information an die Leitung · Bearbeitung durch das Sekretariat.</p></div>
            <div class="actions"><button v-if="!doc.read_only && !['converted', 'ignored'].includes(doc.status)" class="primary-button" :disabled="busy" @click="open(doc)">Bearbeiten</button><NuxtLink v-if="doc.invoice_id" class="secondary-button" :to="'/rechnungen/RechnungseingangEinzelansicht?id=' + doc.invoice_id">Rechnung öffnen</NuxtLink><a v-if="!doc.error_code" class="text-link" :href="base + '/documents/' + doc.id + '/file'">Original ↗</a></div>
            </div>
          </article>
          <button v-if="canManage" class="text-link mail-context-link" :disabled="busy" @click="showMessage(group.id)">E-Mail ansehen / abschließen</button>
        </section>
      </div>
      <section v-if="selected" ref="editor" class="editor" tabindex="-1">
        <RechnungenIntakeHeader
          :key="selected.id" ref="intakeHeader" v-model="duplicates.decision" :state="headerState"
          :current="invoice" :progress="busy ? progress : ''"
          @back="selected = null; perform(load)" @focus="focusField" @retry="duplicates.refresh"
          @rules="perform(loadRequirements, 'Erfassungsregeln werden geladen …')"
          @ignore="openIgnore" @request="requestClarification">
          <template #context="{ close }">
            <InboxMailText :key="selected.version" toolbar :document-id="selected.id" @open="close()" @sender="mailSender = $event" />
          </template>
        </RechnungenIntakeHeader>
        <fieldset class="editor-fields" :disabled="busy" :aria-busy="busy">
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <div class="mail-intake-layout">
          <aside id="mail-original" class="mail-original surface-card card" tabindex="-1">
            <details
              v-if="attachmentBundle && (attachmentBundle.originals.length > 1 || attachmentBundle.needs_review)"
              :key="selected.id" ref="attachments" :open="attachmentBundle.needs_review" class="mail-attachments">
              <summary id="mail-attachments">
                <h2 class="section-title">1. Belegoriginal</h2>
                <span :class="{ pending: attachmentBundle.needs_review }">
                  {{ attachmentBundle.needs_review ? 'Anhänge zuordnen' : attachmentBundle.originals.length + ' Anhänge' }}
                  <AppIcon name="chevron" />
                </span>
              </summary>
              <InboxAttachmentBundle
                :bundle="attachmentBundle" :selected-id="selected.id" :disabled="busy"
                @select="selectSource" @detach="detachAttachment" />
            </details>
            <h2 v-else class="section-title">1. Belegoriginal</h2>
            <RechnungenOriginalPreview
              v-if="originalUrl" :url="originalUrl" :filename="selected.filename"
              :pdf="selected.media_type === 'application/pdf'" :structured="preview?.structured" />
            <strong v-else class="unavailable">{{ selected.filename }}</strong>
            <RechnungenInvoicePositionTable v-if="xmlOnly" class="original-positions" :metadata="preview?.metadata || {}" show-totals />
          </aside>
          <div v-if="!selected.error_code" id="mail-data" class="mail-fields surface-card card" tabindex="-1">
          <div class="fields-heading"><h2 class="section-title">2. Angaben &amp; Budget prüfen</h2><span v-if="requirements">* Pflichtfeld</span></div>
          <div class="budget-assignment">
            <p v-if="selected.rule_conflict" class="rule-conflict">Mehrere Regeln verweisen auf unterschiedliche Budgets. Bitte das richtige Budget auswählen und die Zuordnungsregeln prüfen.</p>
            <BudgetChoice v-if="canManage || !selected.budget_id" id="mail-budget_id" v-model="budgetId" :income="kind === 'credit'" :label="multipleBudgets ? 'Standardbudget' : 'Budget'" required @update:model-value="delete fieldErrors.budget_id; reviewed = false" />
            <div v-else class="current-budget"><AppIcon name="wallet" /><div><span>{{ multipleBudgets ? 'Standardbudget' : 'Budget' }} · zuständiges Referat</span><strong>{{ selected.budget_name || '#' + selected.budget_id }}</strong></div></div>
            <BudgetReassignment v-if="selected.can_reassign" :key="selected.id + ':' + selected.version" :document-id="selected.id" :budget-id="selected.budget_id" :version="selected.version" :label="canManage ? 'An anderes Referat übergeben' : 'Budget ändern'" @done="assignmentDone" />
            <InboxRuleFromInvoice
              v-if="can('inbox.rules.manage') && (canManage || selected.can_reassign) && preview?.structured && preview.metadata && !selected.incoming_cancellation_id && !correction"
              :key="selected.id" :metadata="preview.metadata" :budget-id="budgetId" :sender="mailSender" />
          </div>
          <RechnungenIncomingDocumentKind
            v-if="preview && !selected.incoming_cancellation_id" :model-value="kind" :allow-reference="kindRules.allowReference"
            :fixed="kindRules.fixed" :allow-standalone="kindRules.allowStandalone" @update:model-value="changeKind" />
          <RechnungenIncomingCancellationIntake v-if="correction || selected.incoming_cancellation_id" :key="selected.id" :document-id="selected.id" :version="selected.version" :budget-id="selected.budget_id" :existing-case-id="selected.incoming_cancellation_id" :disabled="attachmentBundle?.needs_review" @changed="menu.refresh" />
          <RechnungenInvoiceDocumentPreview
            v-if="(!xmlOnly && preview?.metadata?.posten?.length) || preview?.metadata?.skontostaffeln?.length"
            :metadata="preview.metadata" :report="preview.pruefbericht" positions-only :hide-positions="xmlOnly" />
          <p v-else-if="preview && !xmlOnly" class="subtle">Keine ausgelesenen Positionen. Bitte im Original prüfen.</p>
          <form v-if="preview && !correction && !selected.incoming_cancellation_id" class="invoice-form" novalidate @submit.prevent="convert">
            <template v-for="field in inputFields" :key="field.key">
              <RechnungenIncomingDiscount
                v-if="field.key === 'due_date' && canEnterDiscount" v-model="discount" v-model:due="invoice.due_date"
                prefix="mail-" :form="invoice" :errors="fieldErrors" :required="required(field.key)"
                @update:model-value="reviewed = false; delete fieldErrors.manual_discount"
                @update:due="reviewed = false; delete fieldErrors.due_date" />
              <label v-else class="form-field" :class="{ wide: field.key === 'iban' || field.key === 'description' || field.key === 'notes' }">{{ field.key === 'payment_amount' && canEnterDiscount && discount.some(tier => tier.percent) ? 'Zahlbetrag vor Skonto' : intakeLabel(field.key, field.label, kind === 'credit') }}{{ required(field.key) || (kind === 'credit' && field.key === 'supplier_name') ? ' *' : ' (optional)' }}<input :id="'mail-' + field.key" v-model="invoice[field.key]" :required="required(field.key)" :type="field.type || 'text'" :inputmode="field.decimal ? 'decimal' : undefined" :maxlength="field.max || 100" :aria-invalid="!!fieldErrors[field.key]" :aria-describedby="fieldErrors[field.key] ? 'mail-error-' + field.key : undefined" autocomplete="off" @input="payable.input(field.key); reviewed = false" @blur="checkField(field.key)"><span v-if="fieldErrors[field.key]" :id="'mail-error-' + field.key" class="field-error">{{ fieldErrors[field.key] }}</span></label>
            </template>
            <RechnungenIncomingCorrections class="wide" :corrections="sourceCorrections" />
            <div id="mail-budget_distribution" class="wide" tabindex="-1">
              <label class="check"><input v-model="multipleBudgets" type="checkbox" @change="distributionChanged"> Mehrere Budgets</label>
              <RechnungenIncomingBudgetDistribution
                v-if="multipleBudgets" v-model="budgetDistribution" :standard-budget="budgetId"
                :total="invoice.amount" :currency="invoice.currency" :structured="preview.structured"
                :metadata="preview.metadata ? { ...preview.metadata } : null" @update:model-value="distributionChanged"
              />
            </div>
            <RechnungenIncomingPaymentChoice v-if="canUseDebit" v-model="paymentMethod" class="wide" :hint="preview.direct_debit_hint" @update:model-value="reviewed = false" />
            <p v-else-if="kind === 'invoice'" class="wide subtle" role="status">Bei Skonto erhält die Kasse nach Freigabe den Auftrag zur Überweisung.</p>
            <label v-if="!preview.structured" class="form-field wide">Grundlage der manuellen Prüfung *<textarea id="mail-review_reason" v-model="reviewReason" :aria-invalid="!!fieldErrors.review_reason" required minlength="10" maxlength="2000" rows="3" @input="delete fieldErrors.review_reason" /></label>
            <h3 id="mail-confirm" class="wide" tabindex="-1">3. Zur Freigabe erfassen</h3>
            <label class="check wide"><input id="mail-reviewed" v-model="reviewed" :aria-invalid="!!fieldErrors.reviewed" type="checkbox" required @change="delete fieldErrors.reviewed"> Ich habe die Angaben mit dem Original abgeglichen und auf eine doppelte Erfassung geprüft.</label>
            <div class="wide save-actions">
              <RechnungenIntakeAlerts :state="headerState" before-save @activate="intakeHeader?.activate($event)" />
              <button class="primary-button" :aria-busy="duplicates.pending" :disabled="busy || awaitingClarification || duplicates.blocked || !requirements || attachmentBundle?.needs_review">{{ busy ? 'Rechnung wird verarbeitet …' : kind === 'credit' ? 'Gutschrift zur Freigabe erfassen' : 'Rechnung erfassen & zur Freigabe geben' }}</button>
            </div>
          </form>
          </div>
        </div>
        <details v-if="canManage" :key="selected.id" ref="ignoreOptions" class="ignore-options surface-card" :open="!!duplicateReason || customReason !== null">
          <summary>{{ duplicateReason ? 'Dublette zurückstellen' : 'Keine Rechnung / Dublette? Vorgang zurückstellen' }}</summary>
          <form class="ignore-form" @submit.prevent="ignore">
            <p class="subtle">Der Eingang bleibt mit Begründung unter „Alle Vorgänge“ erhalten.</p>
            <label class="form-field">Begründung<textarea v-model="ignoreReason" required minlength="5" maxlength="500" :rows="duplicateReason ? 3 : 2" /></label>
            <button type="submit" class="secondary-button" :disabled="busy || duplicates.pending || ignoreReason.trim().length < 5">
              {{ duplicateReason ? 'Dublette' : 'Als erledigt zurückstellen' }}
            </button>
          </form>
        </details>
        </fieldset>
      </section>
    </template>
    <template v-else-if="section === 'messages'">
      <p class="subtle">Das Sekretariat verwaltet vollständige Nachrichten. Zuständige Budgetverantwortliche und Kasse sehen den begleitenden Mailtext beim Dokument und bei der Rechnung.</p>
      <p v-if="pendingActions || failedActions" class="notice" role="status">Postfach: {{ pendingActions }} Verschiebungen ausstehend, {{ failedActions }} benötigen Prüfung. <button class="secondary-button" :disabled="busy" @click="messageState = 'all'; skip = 0; perform(load)">Alle Nachrichten anzeigen</button></p>
      <p v-if="!busy && !messages.length" class="surface-card empty-state">Keine Nachrichten in dieser Ansicht.</p>
      <article v-for="mail in messages" :key="mail.id" class="surface-card item"><h2>{{ mail.subject || '(Ohne Betreff)' }}</h2>
        <p class="subtle">{{ mail.sender || 'Absender nicht lesbar' }} · {{ date(mail.imported_at) }} · {{ status(mail.status) }}</p>
        <p v-if="mail.mailbox_action" :class="mail.mailbox_action.state === 'failed' ? 'error-box' : 'subtle'">{{ moveLabel(mail.mailbox_action) }}</p>
        <p v-if="mail.error_code" class="error-box">{{ errorLabel(mail.error_code) }}</p><button class="secondary-button" :disabled="busy" @click="showMessage(mail.id)">Nachricht ansehen</button></article>
    </template>
    <nav v-if="!selected && total > 25" class="actions pagination" aria-label="Ergebnisseiten"><button class="secondary-button" :disabled="busy || skip === 0" @click="skip -= 25; perform(load)">Zurück</button><span>Seite {{ Math.floor(skip / 25) + 1 }}</span><button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; perform(load)">Weiter</button></nav>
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
import { duplicateInput, suggestedDuplicateReason } from '~/utils/invoiceDuplicates';
import { discountDrafts, discountSchedule, hasPaymentDiscount } from '~/utils/manualDiscount';
import type { IntakeHeaderHandle, IntakeStatus } from '~/utils/intakeMessages';
import { originalLabel, type InboxDocument as Document, type InboxBundle } from '~/types/inboxBundle';
definePageMeta({ middleware: ['auth'] });

interface Preview { plain_pdf?: boolean; pdf_hints?: Record<string, string>; metadata?: import('~/utils/inboxPreview').InboxMetadata; direct_debit_hint?: string | null; suggested: Record<string, unknown>; structured: boolean; document_type?: string; pruefbericht: DocumentValidationReport }
interface MailboxAction { target: string; state: string; error_code?: string; paused: boolean }
interface Message { id: string; subject: string; sender: string | null; status: string; error_code: string | null; imported_at: string; preview_text?: string; version: number; can_dispose?: boolean; disposition_reason?: string; mailbox_action?: MailboxAction }
const mailSender = ref<string | null>(null);
const { can } = useAccess(); const canManage = computed(() => can('inbox.manage'));
const menu = useNavigationUpdates();
const route = useRoute();
const documentId = computed(() => typeof route.query.document === 'string' ? route.query.document : undefined);
const { requirements, fieldErrors, loadRequirements, required, validate, apiError, linkPayable } = useIncomingRequirements(() => ({
  kind: kind.value === 'credit' ? 'credit' : 'invoice', method: canUseDebit.value ? paymentMethod.value : 'transfer',
}));
const originalUrl = ref('');
const intakeHeader = ref<IntakeHeaderHandle>();
const attachments = ref<HTMLDetailsElement>();
const sessionExpired = ref(false);
function focusField(field: string) {
  if (field === 'attachments' && attachments.value) attachments.value.open = true;
  const section = window.document.getElementById('mail-' + field);
  const target = section?.querySelector<HTMLElement>('input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') ?? section;
  const jump = ['original', 'data', 'confirm', 'attachments'].includes(field);
  const focus = jump ? section : target;
  focus?.focus({ preventScroll: true });
  focus?.scrollIntoView({ block: jump ? 'start' : 'center' });
}
async function showErrors() { await nextTick(); intakeHeader.value?.showErrors(); }
function clearOriginal() { if (originalUrl.value) URL.revokeObjectURL(originalUrl.value); originalUrl.value = ''; }
function checkField(field: string) {
  if (field === 'payment_amount') payable.sync();
  if (field !== 'iban') return;
  const issue = ibanError(invoice.iban);
  if (issue) fieldErrors.value.iban = issue;
  else delete fieldErrors.value.iban;
}
const base = '/api/v1/inbox';
const sections = [
  { key: 'documents', label: 'Vorgänge', icon: 'clipboardList' },
  { key: 'messages', label: 'Nachrichten', icon: 'mail' },
];
const section = ref('documents'); const state = ref('open'); const skip = ref(0); const total = ref(0);
const messageState = ref('open'); const pendingActions = ref(0); const failedActions = ref(0);
const disposition = ref('irrelevant'); const dispositionReason = ref('');
const returned = ref<{ id: string; invoice_number: string; supplier_name: string }[]>([]); const returnedTotal = ref(0); const returnedSkip = ref(0);
interface MailGroup { id: string; subject: string | null; sender: string | null; imported_at: string; items: Document[] }
const mailGroups = ref<MailGroup[]>([]);
const docs = ref<Document[]>([]); const messages = ref<Message[]>([]);
const attachmentBundle = ref<InboxBundle | null>(null);
const reviewBundle = ref<InboxBundle | null>(null);
const selected = ref<Document | null>(null); const budgetId = ref<number | null>(null); const editor = ref<HTMLElement>();
const multipleBudgets = ref(false);
const budgetDistribution = ref<DistributionDraft[]>([]);
const mailDialog = ref<HTMLDialogElement>(); const currentMessage = ref<Message | null>(null);
const busy = ref(false); const error = ref(''); const notice = ref(''); const reviewed = ref(false);
const activity = useActivity(); const progress = ref('');
let operation: ReturnType<typeof activity.begin> | undefined;
let previewRequest: AbortController | undefined;
function setProgress(label: string) { progress.value = label; operation?.update(label); }
const emptyInvoice = () => ({ invoice_number: '', supplier_name: '', description: '', amount: '', currency: 'EUR', iban: '', invoice_date: '', due_date: '', payment_amount: '', vat_id: '', notes: '' });
const invoice = reactive(emptyInvoice());
const payable = linkPayable(invoice);
const inputFields = (Object.keys(emptyInvoice()) as (keyof typeof invoice)[]).map(key => ({ key, label: intakeLabels[key], type: ['invoice_date', 'due_date'].includes(key) ? 'date' : 'text', decimal: ['amount', 'payment_amount'].includes(key), max: key === 'vat_id' ? 50 : key === 'notes' ? 5000 : key === 'description' ? 500 : key === 'supplier_name' ? 255 : key === 'currency' ? 3 : 100 }));
const preview = ref<Preview | null>(null); const reviewReason = ref('');
const paymentMethod = ref<'transfer' | 'direct_debit'>('transfer');
const sourceCorrections = computed(() => incomingCorrections(preview.value?.suggested || {}, invoice));
const kind = ref<IncomingKind>('invoice');
const canEnterDiscount = computed(() => kind.value === 'invoice' && !!preview.value?.plain_pdf);
const discount = ref(discountDrafts());
const canUseDebit = computed(() => kind.value === 'invoice' && !hasPaymentDiscount(preview.value?.metadata,
  canEnterDiscount.value ? discount.value : [], preview.value?.suggested.discount_percentage));
watch([canUseDebit, paymentMethod], ([allowed]) => {
  if (!allowed) paymentMethod.value = 'transfer';
});
const kindRules = computed(() => incomingKind(preview.value));
const correction = computed(() => kind.value === 'correction');
const xmlOnly = computed(() => !!originalUrl.value && !!preview.value && !correction.value && !selected.value?.incoming_cancellation_id &&
  selected.value?.source_kind === 'xml' && selected.value.media_type !== 'application/pdf' &&
  attachmentBundle.value?.originals.length === 1 && !attachmentBundle.value.needs_review);
const duplicateRequests = ref<{ id?: string; invoice_number?: string; document_id?: string; filename?: string }[]>([]);
const awaitingClarification = computed(() => selected.value?.duplicate_request && !selected.value.duplicate_request.can_resolve);
const duplicates = useDuplicateCheck(() => selected.value && preview.value && !correction.value && !selected.value.incoming_cancellation_id
  ? duplicateInput({ ...preview.value.suggested, ...invoice }, preview.value, { document_id: selected.value.id }) : null);
const headerState = computed<IntakeStatus>(() => {
  const doc = selected.value;
  const regular = !correction.value && !doc?.incoming_cancellation_id;
  const check = preview.value ? duplicates : {
    pending: false, failed: false, blocked: !!doc?.duplicate_check?.blocked,
    report: doc?.duplicate_check ?? null, documents: doc?.duplicate_documents ?? [],
  };
  return {
    inbox: {
      hasOriginal: !!originalUrl.value, hasForm: !!preview.value && regular, structured: preview.value?.structured,
      canIgnore: canManage.value, canRequest: !!preview.value && !doc?.duplicate_request,
      request: doc?.duplicate_request, needsReview: attachmentBundle.value?.needs_review,
    },
    validation: preview.value?.pruefbericht,
    pdfSuggestions: !!Object.keys(preview.value?.pdf_hints || {}).length,
    version: requirements.value?.version_number,
    missingRules: regular && !!preview.value && !requirements.value && !busy.value,
    duplicate: regular ? check : undefined,
    fields: regular ? fieldErrors.value : {},
    error: error.value || (doc?.error_code ? errorLabel(doc.error_code) : ''),
    sessionExpired: sessionExpired.value || duplicates.sessionExpired,
    budgetConflict: !!doc?.rule_conflict && !budgetId.value && !doc.error_code,
  };
});
const duplicateReason = computed(() => {
  if (!canManage.value || !selected.value || !preview.value || correction.value || selected.value.incoming_cancellation_id ||
      attachmentBundle.value?.needs_review || duplicates.pending || duplicates.failed || duplicates.decision) return '';
  return suggestedDuplicateReason(duplicates.report, duplicates.documents, selected.value);
});
const customReason = ref<string | null>(null);
const ignoreReason = computed({
  get: () => customReason.value ?? duplicateReason.value,
  set: (value: string) => { customReason.value = value; },
});
const ignoreOptions = ref<HTMLDetailsElement>();
function openIgnore() {
  if (!ignoreOptions.value) return;
  ignoreOptions.value.open = true;
  ignoreOptions.value.querySelector('textarea')?.focus();
  ignoreOptions.value.scrollIntoView({ block: 'center' });
}
function changeKind(next: IncomingKind) {
  discount.value = discountDrafts();
  delete fieldErrors.value.manual_discount;
  const before = intakeDescription(invoice.supplier_name, kind.value === 'credit');
  kind.value = next;
  reviewed.value = false;
  if (invoice.description === before) invoice.description = intakeDescription(invoice.supplier_name, next === 'credit');
}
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
  busy.value = true; error.value = ''; notice.value = ''; sessionExpired.value = false;
  progress.value = label; operation = activity.begin(label);
  try { await work(); } catch (e) {
    error.value = apiError(e);
    sessionExpired.value = (e as { status?: number }).status === 401;
    if ((e as { status?: number }).status === 409 && selected.value) duplicates.refresh();
  }
  finally { operation.finish(); operation = undefined; busy.value = false; }
  if (selected.value && (error.value || selected.value.error_code)) await showErrors();
}
async function loadReturned() { const result = await $fetch<{ items: typeof returned.value; total: number }>(base + '/unassigned-invoices', { query: { skip: returnedSkip.value } }); returned.value = result.items; returnedTotal.value = result.total; }
async function load() {
  if (section.value === 'messages') {
    const result = await $fetch<{ items: Message[]; total: number; pending_actions: number; failed_actions: number }>(base + '/messages', { query: { skip: skip.value, state: messageState.value } });
    messages.value = result.items; total.value = result.total; pendingActions.value = result.pending_actions; failedActions.value = result.failed_actions; return;
  }
  const query = { group_by_mail: true, skip: skip.value, state: documentId.value ? 'all' : state.value, document_id: documentId.value };
  const results = await Promise.allSettled([
    $fetch<{ items: Document[]; total: number; groups: MailGroup[]; duplicate_requests: typeof duplicateRequests.value }>(base + '/documents', { query })
      .then(result => {
        duplicateRequests.value = result.duplicate_requests || []; docs.value = result.items; mailGroups.value = result.groups; total.value = result.total;
        if (query.state === 'open' && !query.document_id) menu.update({ inbox: result.total });
      }),
    canManage.value ? loadReturned() : Promise.resolve(),
  ]);
  for (const result of results) if (result.status === 'rejected') throw result.reason;
}
async function open(doc: Document, keepSource = false) {
  if (busy.value) return;
  clearOriginal(); fieldErrors.value = {}; requirements.value = null; attachmentBundle.value = null; mailSender.value = null;
  reviewed.value = false; customReason.value = null; reviewReason.value = ''; preview.value = null; kind.value = 'invoice';
  multipleBudgets.value = false;
  budgetDistribution.value = [];
  Object.assign(invoice, emptyInvoice());
  discount.value = discountDrafts();
  await perform(async () => {
    if (doc.error_code) { selected.value = doc; return; }
    const bundle = keepSource
      ? await $fetch<InboxBundle>(base + '/documents/' + doc.id + '/bundle')
      : await $fetch<InboxBundle>(base + '/documents/' + doc.id + '/bundle/prepare', { method: 'POST', body: { version: doc.version } });
    if (bundle.can_resolve && bundle.needs_review) {
      selected.value = null;
      reviewBundle.value = bundle;
      return;
    }
    attachmentBundle.value = bundle; doc = bundle.document; selected.value = doc; budgetId.value = doc.budget_id;
    await nextTick(); editor.value?.focus({ preventScroll: true }); editor.value?.scrollIntoView({ block: 'start' });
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
          payable.initialize();
          invoice.description = intakeDescription(invoice.supplier_name, kind.value === 'credit');
        }),
      $fetch<Blob>(base + '/documents/' + doc.id + '/file', { responseType: 'blob', signal })
        .then(blob => { if (!signal.aborted) originalUrl.value = URL.createObjectURL(new Blob([blob], { type: doc.media_type })); }),
    ]);
    // Keep an otherwise valid preview available when only the rules need a retry.
    const failure = results.slice(1).find(result => result.status === 'rejected');
    if (failure) { preview.value = null; throw failure.reason; }
    if (results[0]?.status === 'rejected') throw results[0].reason;
  }, 'Rechnungsdaten und Original werden geladen …');
}
async function detachAttachment(id: string) {
  const bundle = attachmentBundle.value;
  if (!bundle || busy.value) return;
  await perform(async () => {
    const updated = await $fetch<InboxBundle>(base + '/documents/' + bundle.document.id + '/bundle/detach', {
      method: 'POST', body: { versions: bundle.versions, attachment_id: id }, retry: 0 });
    menu.refresh();
    if (attachmentBundle.value !== bundle) return;
    attachmentBundle.value = updated;
    selected.value = updated.document;
    reviewed.value = false;
    notice.value = 'Die Anlage liegt als eigener Vorgang im Posteingang.';
  }, 'Anlage wird gelöst …');
}
async function selectSource(id: string) {
  if (busy.value) return;
  let next: Document | undefined;
  await perform(async () => { next = (await $fetch<InboxBundle>(base + '/documents/' + id + '/bundle')).document; });
  if (next) await open(next, true);
}
function closeFolders() {
  if (busy.value) return;
  reviewBundle.value = null;
  void perform(load);
}
async function retryAttachment(id: string, version: number) {
  const review = reviewBundle.value;
  if (!review || busy.value) return;
  let next: Document | undefined;
  await perform(async () => {
    const result = await $fetch<InboxBundle>(base + '/documents/' + id + '/bundle/recheck', {
      method: 'POST', body: { version }, timeout: 130000, retry: 0 });
    menu.refresh();
    const updated = result.originals.some(item => item.id === review.document.id)
      ? result : await $fetch<InboxBundle>(base + '/documents/' + review.document.id + '/bundle');
    if (reviewBundle.value !== review) return;
    if (updated.can_resolve && updated.needs_review) reviewBundle.value = updated;
    else { reviewBundle.value = null; next = updated.document; }
  }, 'Anhang wird erneut geprüft …');
  if (next) await open(next, true);
}
async function resolveAttachments(assignments: Record<string, string>, confirmedBudgetChanges?: Record<string, string>) {
  const review = reviewBundle.value;
  if (!review || busy.value) return;
  let next: Document | undefined;
  await perform(async () => {
    const result = await $fetch<InboxBundle>(base + '/documents/' + review.document.id + '/bundle', {
      method: 'PUT', body: { versions: review.versions, assignments, confirmed_budget_changes: confirmedBudgetChanges }, retry: 0 });
    menu.refresh();
    if (reviewBundle.value !== review) return;
    reviewBundle.value = null;
    next = result.document;
  }, 'Anhänge werden zugeordnet …');
  if (next) { await open(next, true); notice.value = 'Anhänge zugeordnet. Bitte die Rechnungsdaten prüfen und den Vorgang erfassen.'; }
}
async function reloadAfterChange() {
  selected.value = null;
  // Filtered lists and message details do not contain the overall open count.
  if (section.value !== 'documents' || state.value !== 'open' || documentId.value) menu.refresh();
  await load();
}
async function assignmentDone() { await perform(reloadAfterChange); notice.value = 'Zuordnung gespeichert. Die zuständige Stelle kann das Dokument jetzt bearbeiten.'; }
function ignore() { return perform(async () => {
  const duplicate = !!duplicateReason.value;
  await $fetch(base + '/documents/' + selected.value!.id + '/ignore', { method: 'POST', retry: 0, body: { version: selected.value!.version, reason: ignoreReason.value.trim() } });
  await reloadAfterChange(); notice.value = duplicate ? 'Eingang als Dublette zurückgestellt.' : 'Dokument mit Begründung zurückgestellt.';
}); }
function distributionChanged() {
  delete fieldErrors.value.budget_distribution;
  reviewed.value = false;
}
function requestClarification(reason: string) {
  return perform(async () => {
    await $fetch(base + '/documents/' + selected.value!.id + '/duplicate-request', {
      method: 'POST', retry: 0, body: { version: selected.value!.version, reason },
    });
    await reloadAfterChange();
    notice.value = 'Rückfrage für das Sekretariat und die Kasse hinterlegt. Der Eingang bleibt offen.';
  });
}
async function convert() {
  if (busy.value || awaitingClarification.value || duplicates.blocked) return;
  if (attachmentBundle.value?.needs_review) { error.value = 'Bitte zuerst die weiteren Anhänge zuordnen.'; return; }
  if (!preview.value) return;
  const terms = canEnterDiscount.value ? discountSchedule(discount.value, invoice) : null;
  const valid = validate({ ...invoice, budget_id: budgetId.value }, reviewed.value, reviewReason.value, preview.value.structured);
  if (terms?.error) fieldErrors.value.manual_discount = terms.error;
  if (!valid || terms?.error) { await showErrors(); return; }
  if (multipleBudgets.value) {
    const issue = distributionError(budgetDistribution.value, invoice.amount, budgetId.value);
    if (issue) {
      fieldErrors.value.budget_distribution = issue;
      await showErrors();
      return;
    }
  }
  return perform(async () => {
  const result = await $fetch<{ invoice_id: string }>(base + '/documents/' + selected.value!.id + '/invoice', { method: 'POST', timeout: 130000, retry: 0,
    body: { version: selected.value!.version, manual_discount: terms?.value ?? null, duplicate_decision: duplicates.decision, is_supplier_credit: kind.value === 'credit', reviewed: reviewed.value, review_reason: reviewReason.value || null, invoice: { ...preview.value?.suggested, ...invoice,
    amount: invoice.amount.replace(',', '.'), currency: invoice.currency.toUpperCase(), iban: invoice.iban || null, vat_id: invoice.vat_id.trim() || null, payment_amount: invoice.payment_amount ? invoice.payment_amount.replace(',', '.') : null, notes: invoice.notes || null,
    invoice_date: invoice.invoice_date ? invoice.invoice_date + 'T00:00:00' : null, due_date: invoice.due_date ? invoice.due_date + 'T00:00:00' : null,
    budget_id: budgetId.value, is_outgoing: false, payment_method: canUseDebit.value ? paymentMethod.value : 'transfer', extraction_source: 'mailbox_reviewed',
    budget_distribution: multipleBudgets.value ? distributionPayload(budgetDistribution.value) : null } } });
  menu.refresh();
  setProgress('Rechnung gespeichert. Ansicht wird geöffnet …');
  await navigateTo('/rechnungen/RechnungseingangEinzelansicht?id=' + result.invoice_id);
}, 'Original wird geprüft und Rechnung gespeichert …'); }
function showMessage(id: string) { return perform(async () => { disposition.value = 'irrelevant'; dispositionReason.value = ''; currentMessage.value = await $fetch<Message>(base + '/messages/' + id); await nextTick(); mailDialog.value?.showModal(); }); }
function disposeMessage() { return perform(async () => {
  const message = currentMessage.value!;
  await $fetch(base + '/messages/' + message.id + '/disposition', { method: 'POST', retry: 0,
    body: { version: message.version, kind: disposition.value, reason: dispositionReason.value } });
  mailDialog.value?.close(); currentMessage.value = null; await reloadAfterChange();
  notice.value = disposition.value === 'irrelevant' ? 'Nachricht als irrelevant abgeschlossen. Das externe Postfach bleibt unverändert.' : 'Nachricht abgeschlossen. Das Verschieben nach „Spam“ ist vorgemerkt.';
}); }
function retryMove() { return perform(async () => {
  const message = currentMessage.value!;
  await $fetch(base + '/messages/' + message.id + '/retry-move', { method: 'POST', retry: 0, body: { version: message.version } });
  currentMessage.value = await $fetch<Message>(base + '/messages/' + message.id); await load();
}); }
watch(selected, value => { if (!value) clearOriginal(); });
watch(documentId, () => { section.value = 'documents'; skip.value = 0; selected.value = null; reviewBundle.value = null; perform(load); });
onBeforeUnmount(() => { previewRequest?.abort(); clearOriginal(); });
onMounted(() => perform(load));
</script>
<style scoped>
.inbox-page.editing { padding-top:20px; }
.editor { scroll-margin-top:20px; --jump-gap:90px; }
.editor:focus { outline:none; }
.editor-fields { border:0; padding:0; margin:14px 0 0; min-width:0; }
.editor-fields :is(input,textarea,select,button,summary,[tabindex]) { scroll-margin-top:var(--jump-gap); }
.mail-intake-layout { display:grid; gap:14px; align-items:start; }
.original-positions { margin-top:18px; }
.save-actions { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; }
.mail-intake-layout .card { padding:clamp(18px,3vw,30px); margin:0; }
.fields-heading { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 12px; justify-content:space-between; }
.fields-heading span { font-size:12px; color:var(--muted); }
.fields-heading,.mail-original h2 { margin-bottom:16px; }
.mail-attachments { container-type:inline-size; margin-bottom:16px; }
.mail-attachments summary { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; padding:0; min-height:32px; }
.mail-attachments summary::-webkit-details-marker { display:none; }
.mail-attachments summary h2 { margin:0; }
.mail-attachments summary span { display:inline-flex; align-items:center; gap:6px; color:var(--accent-text); font-size:13px; }
.mail-attachments summary span.pending { color:var(--warning-text); }
.mail-attachments svg { width:16px; height:16px; }
.mail-attachments[open] svg { transform:rotate(180deg); }
.unavailable { overflow-wrap:anywhere; }
@media(min-width:1200px) {
  .mail-intake-layout { grid-template-columns:repeat(2,minmax(0,1fr)); gap:24px; }
  .mail-original { position:sticky; top:82px; max-height:calc(100vh - 102px); overflow:auto; }
}
@media(max-width:1199px) { .editor { --jump-gap:142px; } }
@media(max-width:767px) { .editor { scroll-margin-top:85px; --jump-gap:216px; } }
.rule-conflict { color:var(--warning-text); background:var(--warning-bg); padding:12px; border-radius:8px; }
.budget-assignment{padding:16px;background:var(--surface-subtle);border:1px solid var(--line);border-radius:12px;margin-bottom:20px}.current-budget{display:flex;align-items:center;gap:12px}.current-budget>svg{width:22px;height:22px;color:var(--muted);flex-shrink:0}.current-budget>div{display:grid;gap:4px;min-width:0;overflow-wrap:anywhere}.current-budget span{font-size:.75rem;color:var(--muted)}.current-budget strong{font-size:.9rem;line-height:1.5}.budget-assignment :deep(.routing){margin-bottom:0}

.mail-list{display:grid;gap:20px}.mail-case{overflow:hidden}.mail-case-heading{display:flex;gap:16px;padding:24px;align-items:start;background:var(--surface-subtle);border-bottom:1px solid var(--line)}.mail-case-heading>div{min-width:0;flex:1}.mail-case-heading h2{font-size:1.15rem;font-weight:700;margin:6px 0;overflow-wrap:anywhere}.mail-icon{display:grid;place-items:center;width:42px;height:42px;background:var(--surface);border:1px solid var(--line);border-radius:12px;flex-shrink:0}.mail-icon svg{width:22px;height:22px}.mail-document{display:flex;justify-content:space-between;align-items:center;gap:20px;padding:20px 24px}.mail-entry+.mail-entry{border-top:1px solid var(--line)}.document-info{min-width:0;flex:1}.document-info strong{overflow-wrap:anywhere}.document-info p{margin-top:6px;line-height:1.5}.mail-hint{margin:16px 24px 0;padding:12px;border-left:3px solid var(--accent-line);font-size:.85rem;line-height:1.6;color:var(--muted)}.text-link{color:var(--accent-text);font-size:.85rem;padding:10px 0;text-decoration:underline;background:none;border:0;cursor:pointer}.mail-context-link{margin:0 24px 14px}.mail-fields>div.invoice-document-preview{margin:20px 0;padding:18px;background:var(--surface-subtle);border-radius:10px}.ignore-options{margin-top:14px;padding:4px clamp(18px,3vw,30px)}.ignore-options[open]{padding-bottom:22px}summary{cursor:pointer;padding:14px 0;min-height:44px;font-size:.85rem;font-weight:600}@media(max-width:800px){.mail-document{align-items:stretch;flex-direction:column;gap:12px}.mail-case-heading{padding:18px}.mail-case-heading .badge{display:none}.mail-document{padding:18px}.mail-icon{display:none}}

.mail-fields, .mail-original { min-width: 0; }.field-error { color: var(--danger-text); font-size: 13px; line-height: 1.5; }[aria-invalid=true] { border-color: var(--danger-line); }.error-box ul { padding-left: 22px; line-height: 1.8; }.error-box a { text-decoration: underline; }
.card, .item { padding: clamp(18px, 3vw, 28px); margin-bottom: 18px; }.item h2 { font-size: 1.1rem; margin: 0; overflow-wrap: anywhere; }
.inbox-bar { container-type:inline-size; display:flex; flex-wrap:wrap; row-gap:12px; margin-block:14px 22px; }
.inbox-views { flex:1; display:flex; align-items:center; gap:12px; border-bottom:1px solid var(--line); }
.inbox-tabs { display:flex; gap:20px; align-self:stretch; }
.inbox-tabs + .inbox-total { margin-left:auto; }
.inbox-filter { flex-direction:row; align-items:center; gap:10px; padding:6px 0 6px 20px; border-bottom:1px solid var(--line); }
.inbox-filter select { width:212px; }
.duplicate-requests { display:grid; gap:12px; overflow-wrap:anywhere; }
.duplicate-requests .text-link { padding:0; }
.linked-entry { display:flex; flex-wrap:wrap; align-items:center; gap:12px; margin-bottom:18px; }
.mail-hint + .mail-entry:has(> .duplicate-notice) { margin-top:16px; }
.editor .invoice-form > .error-box { margin:0; }
.ignore-options .ignore-form { margin-top: 0; border-top: 0; padding-top: 0; }
.ignore-options textarea { field-sizing: content; min-height: 5em; }
@container (max-width:735px) {
  .inbox-total span { display:none; }
}
@container (max-width:580px) {
  .inbox-views { flex-basis:100%; }
  .inbox-filter { margin-left:auto; padding:0; border:0; }
  .inbox-total:only-child { padding-bottom:10px; }
}
@media print { .inbox-bar { display:none; } }
.item-heading { display: flex; justify-content: space-between; align-items: start; gap: 16px; }.item-heading > div { min-width: 0; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }.item .actions { margin-top: 18px; }
.invoice-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }.wide { grid-column: 1 / -1; }.check { display: flex; gap: 10px; align-items: start; line-height: 1.5; }.check input { margin-top: 5px; }
.editor p { margin: 12px 0; line-height: 1.6; }.assign { margin-top: 12px; }.editor h3 { margin-top: 24px; font-weight: 700; }.ignore-form { margin-top: 28px; border-top: 1px solid var(--line); padding-top: 12px; }.ignore-form button { margin-top: 12px; }
.notice { padding: 16px; border-radius: 10px; background: var(--surface-subtle); color: var(--success-text); }.pagination { justify-content: center; margin: 24px 0; }
.mail-dialog { width: min(760px, calc(100vw - 28px)); max-height: 85dvh; padding: 24px; border: 0; border-radius: 14px; }.mail-dialog::backdrop { background: #17202eb0; }.mail-dialog h2 { overflow-wrap: anywhere; }.mail-dialog pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; background: var(--surface-subtle); padding: 16px; border-radius: 8px; max-height: 45dvh; overflow: auto; }
@media (max-width: 640px) { .invoice-form { grid-template-columns: minmax(0, 1fr); }.actions > * { flex: 1 1 auto; }.item-heading { flex-wrap: wrap; }.mail-dialog { padding: 18px; } }
</style>
