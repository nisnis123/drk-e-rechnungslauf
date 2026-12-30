<template>
  <div class="workspace-page detail-page">
    <WorkspacePageHeader class="detail-header">
      <div>
        <p class="page-eyebrow">{{ invoice?.is_supplier_credit ? 'Eingangsrechnungen · Lieferantengutschrift' : invoice?.refund_reference ? 'Rückzahlung an Kunden' : invoice?.is_self_billed ? 'Gutschrift nach § 14 UStG' : outgoing ? 'Ausgangsrechnungen' : 'Eingangsrechnungen' }}</p>
        <h1 class="page-title">{{ invoice?.invoice_number || 'Rechnung ansehen' }}</h1>
      </div>
      <template #description><p v-if="invoice" class="page-description">{{ invoice.description }}</p></template>
      <template #actions>
        <NuxtLink v-if="invoice?.refund_reference" class="secondary-button" :to="`/rechnungen/RechnungsDetails?id=${invoice.refund_reference.original_id}`">Originalrechnung {{ invoice.refund_reference.original_number }}</NuxtLink>
        <NuxtLink class="secondary-button" :to="overview">Zur Übersicht</NuxtLink>
      </template>
    </WorkspacePageHeader>
    <LoadingState v-if="loading" label="Rechnung wird geladen …" detail="Rechnungsdaten, Budget und Freigabeschritte werden abgerufen." />
    <div v-if="error" class="error-box" role="alert"><p>{{ error }}</p><button class="secondary-button" @click="load">Erneut laden</button></div>
    <template v-if="invoice && !error">
      <section class="detail-card summary-card" aria-label="Rechnungsübersicht">
        <div class="summary-heading">
          <div>
            <p class="eyebrow">{{ invoice.is_supplier_credit ? 'Aussteller' : invoice.refund_reference ? 'Zahlungsempfänger' : invoice.is_self_billed ? 'Leistungserbringer und Zahlungsempfänger' : outgoing ? 'Rechnungsempfänger' : 'Lieferant' }}</p>
            <h2>{{ outgoing ? invoice.customer_name || 'Nicht hinterlegt' : invoice.supplier_name || 'Nicht hinterlegt' }}</h2>
          </div>
          <div class="badges">
            <span v-if="invoice.is_supplier_credit" class="credit-tag"><AppIcon name="creditIn" /> Gutschrift · {{ invoice.expense_reduction ? 'Ausgabenminderung' : 'Einnahme' }}</span>
            <span :class="getStatusClass(invoice.status)">{{ awaitingDelivery ? 'Versand vorgemerkt' : statusDisplayMap[invoice.status] || 'Unbekannter Status' }}</span>
            <BudgetMonitoringBadge v-if="invoiceBudgetStatus" :value="invoiceBudgetStatus" />
            <span v-if="invoice.is_archived" class="archive-badge">Archiviert</span>
          </div>
        </div>
        <dl class="summary-values">
          <div><dt>{{ invoice.is_supplier_credit ? 'Gutschriftsbetrag' : 'Bruttobetrag' }}</dt><dd class="amount">{{ money(invoice.current_amounts?.gross ?? invoice.amount) }}</dd></div>
          <div><dt>{{ invoice.is_supplier_credit ? 'Noch offen' : invoice.is_self_billed || invoice.refund_reference ? 'Auszahlungsbetrag' : invoice.current_amounts ? 'Noch zu zahlen' : 'Zahlbetrag' }}</dt><dd>{{ money(invoice.current_amounts?.outstanding ?? invoice.payment_amount ?? invoice.amount) }}</dd></div>
          <div v-if="Number(invoice.current_amounts?.refundable)"><dt>Offene Rückzahlung</dt><dd>{{ money(invoice.current_amounts?.refundable) }}</dd></div>
          <div><dt>{{ invoice.is_supplier_credit ? 'Belegdatum' : 'Rechnungsdatum' }}</dt><dd>{{ pendingDispatch && !invoice.dispatch_data?.manual_date ? 'Am Versandtag' : invoiceDate(invoice.invoice_date || invoice.dispatch_data?.manual_date) }}</dd></div>
          <div><dt>{{ pendingDispatch ? 'Zahlungsfrist' : 'Fällig am' }}</dt><dd>{{ pendingDispatch ? invoice.dispatch_data ? invoice.dispatch_data.payment_days + ' Tage ab Versand' : 'Wird beim Versand berechnet' : invoiceDate(invoice.due_date) }}</dd></div>
        </dl>
        <p v-if="outgoing && (invoice.applied_discount || invoice.applied_goodwill)" class="notice">
          <strong>{{ money(invoice.cash_paid_amount) }} eingegangen.</strong>
          {{ money(invoice.applied_discount || invoice.applied_goodwill) }} {{ invoice.applied_goodwill ? 'Restbetrag erlassen' : 'Skonto gewährt' }}.
        </p>
        <p v-else-if="invoice.applied_discount" class="notice">
          <strong>{{ money(invoice.cash_paid_amount) }} bezahlt.</strong> Durch Skonto wurden {{ money(invoice.applied_discount) }} im Budget frei.
        </p>
        <RechnungenIncomingCorrections v-if="!outgoing" :corrections="invoice.source_corrections" />
        <RechnungenDuplicateNotice
          v-if="!outgoing" :key="'duplicates-' + invoice.id + ':' + invoice.version"
          :report="invoice.duplicate_check?.blocked ? invoice.duplicate_check : null" :documents="invoice.duplicate_documents"
          :current="{ supplier_name: invoice.supplier_name, invoice_number: invoice.invoice_number, invoice_date: invoice.invoice_date, amount: String(invoice.amount), currency: invoice.currency }"
          :invoice-id="invoice.id" :version="invoice.version" :stage="nextStep?.step_id" :closed="invoiceClosed(invoice)" @refresh="load" />
        <p v-if="!outgoing && invoice.payment_method === 'direct_debit'" class="notice"><strong>Lastschrift – keine Überweisung tätigen.</strong> {{ invoice.status === 'rejected' ? invoice.direct_debit_blocked_at ? 'Die Lastschriftsperre wurde bestätigt.' : 'Rechnung abgelehnt: Die Kasse muss die Lastschrift blockieren.' : invoice.is_paid ? 'Der Einzug wurde als bezahlt bestätigt.' : 'Der Lieferant zieht den Betrag automatisch ein. Die Freigabe bestätigt noch keinen erfolgten Einzug.' }}</p>
        <section v-if="!outgoing && invoice.payment_method === 'direct_debit' && invoice.status === 'rejected' && !invoice.direct_debit_blocked_at" class="notice" aria-label="Lastschrift blockieren">
          <h2>Lastschrift blockieren</h2><p>Die Sperre bei der Bank beziehungsweise beim Lieferanten veranlassen und anschließend hier bestätigen.</p>
          <template v-if="canBlock"><label class="check"><input v-model="blockConfirmed" type="checkbox"> Ich habe die Lastschrift extern blockieren lassen.</label><button class="primary-button" :disabled="!blockConfirmed || blocking" @click="confirmBlock">Lastschriftsperre bestätigen</button></template>
          <p v-if="blockError" class="error-box" role="alert">{{ blockError }}</p>
        </section>
        <p v-if="invoice.is_archived" class="notice">Dieser Beleg ist archiviert. Originaldateien, Prüfbericht und Verlauf bleiben erhalten.</p>
        <p v-else-if="invoice.is_paid" class="notice">Die Rechnung wurde als bezahlt erfasst. Die Rechnungsdaten sind gesperrt.</p>
        <p v-else-if="awaitingDelivery" class="notice" role="status">Die E-Mail ist zum Versand vorgemerkt. Die Bestätigung des Mailservers steht noch aus.</p>
        <p v-else-if="started && pendingDispatch" class="notice">Die Freigabe hat begonnen. Bei aktiviertem E-Mail-Versand können Sie die Empfängeradresse direkt im Versanddialog ergänzen oder korrigieren.</p>
        <p v-else-if="started && !invoice.is_self_billed && !invoice.refund_reference" class="notice">{{ outgoing ? 'Die Freigabe hat begonnen. Die Rechnungsdaten und Originaldateien sind gesperrt.' : 'Die Prüfung hat begonnen. Rechnungsdaten können nicht mehr frei bearbeitet werden. Nachweislich zugehörige Rechnungsquellen können, sofern unten angeboten, bis zur Genehmigung gewechselt werden.' }}</p>
        <p v-if="workflowError" class="notice" role="status">{{ workflowError }}</p>
        <NuxtLink v-if="outgoing && canEdit && !invoice.is_supplier_credit" class="secondary-button" :to="editLink">Rechnung überarbeiten</NuxtLink>
      </section>

      <section v-if="!budgetBlocked && !isDraft && !awaitingDelivery && nextStep?.responsible && !invoiceClosed(invoice)" class="responsibility-notice" aria-label="Zuständigkeit">
        <p class="eyebrow">Aktuelle Zuständigkeit</p><h2>{{ nextStep.responsible }}</h2>
        <p v-if="nextStep.step_id === 'REFUND_DELIVERY'">{{ invoice.dispatch_data?.self_billing_delivery?.mail_id ? 'Versandbestätigung steht aus. Bitte den Versandstatus prüfen.' : nextStep.description + '. Erst danach kann die Kasse die Rückzahlung bestätigen.' }}</p>
        <p v-else>{{ invoice.is_supplier_credit && nextStep.step_id === 'BUDGET_APPROVAL' ? 'Gutschrift und Budgetzuordnung prüfen und freigeben.' : invoice.is_supplier_credit && ['MARK_AS_PAID', 'PAID'].includes(nextStep.step_id) ? 'Zahlungseingang oder Verrechnung prüfen und bestätigen. Keine Überweisung an den Aussteller tätigen.' : invoice.payment_method === 'direct_debit' && ['MARK_AS_PAID', 'PAID'].includes(nextStep.step_id) ? 'Automatischer Einzug – keine Überweisung tätigen. Der tatsächliche Einzug kann nach Kontoprüfung bestätigt werden.' : nextStep.description }}</p>
        <p v-if="assignedBudgets" class="subtle">Budgetzuordnung: {{ assignedBudgets }}</p>
      </section>
      <div class="detail-columns">
        <section class="workflow-section" aria-label="Prüfung und Freigabe">
          <WorkflowStatus
            :key="invoice.id + ':' + invoice.version"
            :duplicate-blocked="invoice.duplicate_check?.blocked" :invoice-id="invoice.id" :invoice-number="invoice.invoice_number || ''" :version="invoice.version"
            :can-create-rule="canCreateRule" :document-date="invoice.invoice_date" :due-date="invoice.due_date"
            :budget-start-date="budget?.start_date" :awaiting-budget="!invoice.budget_id"
            :incoming-edit-link="!outgoing && canEdit ? editLink : undefined" :supplier-credit="invoice.is_supplier_credit"
            :expense-reduction="invoice.expense_reduction" :budget-label="assignedBudgets || undefined" :draft="isDraft"
            :awaiting-delivery="awaitingDelivery" :customer-name="invoice.customer_name" :currency="invoice.currency || 'EUR'"
            :outgoing="outgoing" :closed="invoiceClosed(invoice)" :payment-method="invoice.payment_method" :budget-control="budgetControl" :budget-control-error="budgetControlError"
            :refund="invoice.refund_reference" :refund-delivered-at="invoice.dispatch_data?.self_billing_delivery?.at"
            @create-rule="ruleDialog?.start()" @corrections-loaded="outgoingCorrections = $event" @status-changed="load">
            <template #refund-delivery>
              <RechnungenSelfBillingDelivery embedded :invoice-id="invoice.id" :version="invoice.version" :invoice-number="invoice.invoice_number" :pdf-name="invoice.file_name" :xml-name="invoice.xml_name" @changed="load" />
            </template>
          </WorkflowStatus>
        </section>
        <p v-if="invoice.treasury_review_required && !invoiceClosed(invoice)" class="notice treasury-review-notice">Die Budgetprüfung wurde durch den einzigen Kassier bestätigt. Eine andere Leitungsperson muss zusätzlich freigeben, bevor der Kassier die Zahlung selbst bestätigen kann.</p>
        <div class="detail-column document-column">
          <RechnungenSelfBillingDelivery v-if="invoice.is_self_billed" :key="invoice.id + ':' + invoice.version" :invoice-id="invoice.id" :version="invoice.version" :invoice-number="invoice.invoice_number" :pdf-name="invoice.file_name" :xml-name="invoice.xml_name" @changed="load" />
          <template v-for="section in detailSections" :key="section">
            <section v-if="section === 'details' && sourceMetadata" class="detail-card" aria-label="Rechnungsvorschau">
              <h2>Angaben und Positionen aus dem Original</h2>
              <InvoiceDocumentPreview :metadata="sourceMetadata" :report="invoice.validation_report" />
            </section>

            <section v-else-if="section === 'details'" class="detail-card" aria-label="Rechnungsvorschau">
              <h2>Rechnungsdetails und Positionen</h2>
              <div v-if="invoice.introduction" class="invoice-introduction">
                <h3>Anrede und Einleitung</h3>
                <p class="multiline">{{ invoice.introduction }}</p>
              </div>
              <OutgoingInvoicePositions
                v-if="outgoingPositions"
                :positions="outgoingPositions"
                :currency="invoice.currency || 'EUR'"
                :net="invoice.total_net_amount"
                :tax="invoice.total_tax_amount"
                :gross="invoice.amount"
                :payable="invoice.payment_amount"
              />
              <component
                :is="outgoingPositions ? 'details' : 'div'"
                v-if="detailFields.length || manualTiers.length || Number(invoice.discount_percentage) > 0"
                :class="{ 'additional-details': outgoingPositions }"
              >
                <summary v-if="outgoingPositions">Weitere Rechnungsangaben</summary>
                <dl class="details-grid">
                  <template v-for="field in detailFields" :key="field.label"><dt>{{ field.label }}</dt><dd>{{ field.display }}</dd></template>
                  <template v-if="manualTiers.length">
                    <dt>Skonto laut PDF (manuell erfasst)</dt>
                    <dd><div v-for="tier in manualTiers" :key="tier.deadline">{{ invoiceQuantity(tier.percent) }} % bis {{ invoiceDate(tier.deadline) }}</div></dd>
                  </template>
                  <template v-else-if="Number(invoice.discount_percentage) > 0"><dt>Skonto</dt><dd>{{ invoice.discount_percentage }} %<template v-if="!nonEInvoice || hasDetailValue(invoice.discount_days)"> innerhalb von {{ invoice.discount_days ?? '–' }} Tagen</template></dd></template>
                </dl>
              </component>
              <p v-if="!outgoing" class="notice">Kontoverbindung mit den bekannten Lieferantendaten abgleichen. Die technische Prüfung bestätigt keine Zahlungsberechtigung.</p>
              <details v-if="!outgoingPositions && invoice.items.length" class="positions" open>
                <summary>{{ invoice.items.length }} gespeicherte Positionen</summary>
                <ol><li v-for="item in invoice.items" :key="item.position"><strong>{{ item.position }}. {{ item.description }}</strong><p>{{ money(item.amount) }} · Steuer {{ item.tax_percent }} %</p></li></ol>
              </details>
              <p v-else-if="invoice.refund_reference" class="subtle">Die Positionen stehen im geprüften Korrekturbeleg.</p>
              <p v-else-if="!outgoingPositions && !nonEInvoice" class="notice">Keine gespeicherten Positionen vorhanden. Bitte die Positionen im Original prüfen.</p>
              <section v-if="outgoingCorrections?.credits.length" class="invoice-credits" :aria-label="hasFullCredit ? 'Korrekturbelege' : 'Teilgutschriften'">
                <h3>{{ hasFullCredit ? 'Korrekturbelege' : 'Teilgutschriften' }}</h3>
                <article v-for="credit in outgoingCorrections.credits" :key="credit.id" class="credit-record">
                  <header class="credit-record-header">
                    <div><strong>{{ credit.number }}</strong><p class="subtle">{{ credit.refund_invoice_id || !credit.issued_at ? creditStatus(credit) : invoiceDate(credit.issued_at) }}</p></div>
                    <strong>−{{ money(credit.amount) }}</strong>
                    <RechnungenInvoiceCreditPdf :invoice-id="invoice.id" :credit="credit" />
                    <NuxtLink v-if="credit.refund_invoice_id" class="secondary-button" :to="`/rechnungen/RechnungseingangEinzelansicht?id=${credit.refund_invoice_id}`">Freigabevorgang öffnen</NuxtLink>
                  </header>
                  <details v-if="credit.positions" class="additional-details">
                    <summary>{{ credit.kind === 'storno' ? 'Stornierte Positionen' : 'Gutgeschriebene Positionen' }}</summary>
                    <OutgoingInvoicePositions
                      :positions="credit.positions" :currency="invoice.currency || 'EUR'"
                      :net="credit.net" :tax="credit.tax" :gross="credit.kind === 'storno' ? `-${credit.amount}` : credit.amount" />
                  </details>
                </article>
              </section>
            </section>

            <section v-else-if="section === 'addresses' && !sourceMetadata" class="detail-card">
              <h2>Adressen und Kontakt</h2>
              <div class="addresses">
                <div><h3>{{ invoice.is_supplier_credit ? 'Aussteller' : invoice.is_self_billed ? 'Leistungserbringer' : 'Lieferant' }}</h3><p>{{ invoice.supplier_name || 'Nicht hinterlegt' }}</p><p v-if="invoice.supplier_address_addition">{{ invoice.supplier_address_addition }}</p><p>{{ invoice.supplier_address }}</p><p>{{ [invoice.supplier_zip_code, invoice.supplier_city].filter(Boolean).join(' ') }}</p><p>{{ invoice.supplier_country }}</p><p>{{ invoice.supplier_email }}</p></div>
                <div><h3>{{ invoice.is_self_billed ? 'Aussteller und Leistungsempfänger' : 'Rechnungsempfänger' }}</h3><p>{{ invoice.customer_name || 'Nicht hinterlegt' }}</p><p v-if="invoice.customer_address_addition">{{ invoice.customer_address_addition }}</p><p>{{ invoice.customer_address }}</p><p>{{ [invoice.customer_zip_code, invoice.customer_city].filter(Boolean).join(' ') }}</p><p>{{ invoice.customer_country }}</p><p>{{ invoice.customer_email }}</p></div>
              </div>
            </section>

            <RechnungenInvoiceOriginals v-else-if="section === 'sources' && !outgoing" :key="'originals-' + invoice.id + ':' + invoice.version" :invoice-id="invoice.id" :version="invoice.version" @changed="load" />
            <section v-else-if="section === 'original'" class="detail-card">
              <div class="original-heading">
                <h2>Original und technische Prüfung</h2>
              </div>
              <p class="subtle">{{ formatLabel }}</p>
              <p v-if="pendingDispatch && !awaitingDelivery" class="notice">Noch nicht versandt. <span v-if="invoice.dispatch_data">Zahlungsfrist: {{ invoice.dispatch_data.payment_days }} Tage ab Versand.</span> Bitte verwenden Sie für die Weitergabe nur die aktuellen Dokumente aus dem Versanddialog.</p>
              <p v-if="outgoing && invoice.dispatch_data?.deliveries?.SENT2CUSTOMER && invoice.dispatch_data.deliveries.SENT2CUSTOMER.method !== 'email'" class="notice">Anderweitiger Versand dokumentiert: {{ invoice.dispatch_data.deliveries.SENT2CUSTOMER.note }} · {{ invoiceDate(invoice.dispatch_data.deliveries.SENT2CUSTOMER.at) }}</p>
              <template v-if="!plainPdfPreview">
                <EInvoiceValidationReport v-if="invoice.validation_report" :report="invoice.validation_report" :context="outgoing ? 'outgoing' : 'incoming'" compact />
                <p v-else class="notice">Für diesen Beleg liegt kein gespeicherter technischer Prüfbericht vor.</p>
              </template>
              <div v-if="!plainPdfPreview" class="file-actions">
                <a v-if="invoice.has_file" class="secondary-button" :href="fileUrl" :download="invoice.file_name || undefined">
                  {{ pendingDispatch ? 'PDF-Entwurf herunterladen' : invoice.document_format === 'xrechnung' ? 'PDF-Leseansicht herunterladen' : invoice.has_pdf ? 'PDF-Original herunterladen' : 'Originaldatei herunterladen' }}
                </a>
                <a v-if="invoice.has_xml" class="secondary-button" :href="xmlUrl" :download="invoice.xml_name || undefined">{{ pendingDispatch ? 'XML-Entwurf herunterladen' : 'XML herunterladen' }}</a>
                <button v-if="invoice.has_pdf" class="secondary-button" :aria-expanded="showPdf" @click="showPdf = !showPdf">{{ showPdf ? 'PDF-Vorschau schließen' : 'PDF-Vorschau öffnen' }}</button>
              </div>
              <UploadedPDFViewer v-if="(plainPdfPreview || showPdf) && invoice.has_pdf" :key="invoice.id + ':' + invoice.version" :invoice-id="invoice.id" :invoice-number="invoice.invoice_number" :plain-pdf="plainPdfPreview" />
              <p v-if="!invoice.has_file && invoice.has_xml" class="notice">Das Rechnungsoriginal liegt als XML vor. {{ sourceMetadata ? 'Die gespeicherten Rechnungsdetails und Positionen sehen Sie oben in der Vorschau.' : 'Die vollständigen strukturierten Daten erhalten Sie über den XML-Download.' }}</p>
              <p v-if="!invoice.has_file && !invoice.has_xml" class="notice">Für diesen älteren Beleg ist noch keine Originaldatei gespeichert.</p>
            </section>
          </template>
        </div>
        <div class="detail-column context-column">
          <InvoiceHistory :key="invoice.id + ':' + invoice.version" :invoice-id="invoice.id" />
          <RechnungenInvoiceCorrections
            v-if="!outgoing && !invoice.is_supplier_credit"
            :key="'corrections-' + invoice.id + ':' + invoice.version" :invoice-id="invoice.id"
            :has-discount="!!sourceMetadata?.skontostaffeln?.length || !!invoice.manual_discount"
            :document-date="invoice.invoice_date" :budget-start-date="budget?.start_date"
            :version="invoice.version" :currency="invoice.currency || 'EUR'" :outgoing="false" @changed="load" />
          <RechnungenIncomingCancellationsPanel v-if="!outgoing && !invoice.is_supplier_credit && !invoice.is_self_billed && !invoice.refund_reference" :key="'stornos-' + invoice.id + ':' + invoice.version" :invoice-id="invoice.id" @changed="load" />
          <section class="detail-card assignment-card">
            <div class="assignment-heading">
              <h2>Zuordnung</h2>
              <InboxRuleFromInvoice
                v-if="canCreateRule" :key="'rule-' + invoice.id + ':' + invoice.version" ref="ruleDialog" menu
                :metadata="invoice.validation_report?.status === 'gueltig' && !invoice.validation_report.partial_profile ? sourceMetadata : null"
                :budget-id="invoice.budget_id ?? null" :sender="mailSender" />
            </div>
            <dl class="details-grid">
              <dt>Budget</dt>
              <dd>
                <BudgetJournalLink :budget="canReadBudgets ? budget : null">
                  {{ invoice.budget_id ? 'Budget #' + invoice.budget_id : 'Nicht zugeordnet' }}
                </BudgetJournalLink>
              </dd>
              <template v-if="primaryBudgetAdjustment && !invoice.budget_approvals?.length">
                <dt>Budget nach Korrektur</dt><dd>{{ money(primaryBudgetAdjustment.gross) }} <span class="subtle">(−{{ money(primaryBudgetAdjustment.reduction) }})</span></dd>
              </template>
              <dt>Organisationseinheit</dt><dd>{{ (canReadBudgets && budget?.org_unit_name) || 'Nicht verfügbar' }}</dd>
              <dt>Belegversion</dt><dd>{{ invoice.version }}</dd>
            </dl>
            <p v-if="budgetError" class="notice" role="status">{{ budgetError }}</p>
            <RechnungenBudgetDistributionSummary
              v-if="invoice.budget_approvals?.length" :approvals="invoice.budget_approvals" :budgets="allocationBudgets"
              :currency="invoice.currency || 'EUR'" :adjustments="outgoingCorrections?.budget_adjustments" />
            <BudgetReassignment v-if="!outgoing" :key="invoice.id + ':' + invoice.version" :invoice-id="invoice.id" :budget-id="invoice.budget_id ?? null" :version="invoice.version" @done="navigateTo('/posteingang')" />
            <h3 class="notes-heading">Interne Notiz</h3>
            <p class="multiline">{{ invoice.notes || 'Keine Notiz hinterlegt.' }}</p>
          </section>
          <InboxMailText v-if="!outgoing" :key="'mail-' + invoice.id + ':' + invoice.version" :invoice-id="invoice.id" @sender="mailSender = $event" />
        </div>
      </div>
    </template>
  </div>
</template>
<script setup lang="ts">
import { invoiceOverviewLink } from '~/utils/workspace';
import { uuidFromQuery } from '~/utils/invoiceIds';
import type { InvoiceCorrections } from '~/types/invoiceCorrection';
import { budgetStatusPriority, type InvoiceBudgetControl } from '~/types/budgetMonitoring';
import { useInvoiceService, type Invoice } from '~/services/invoiceService';
import { useBudgetService, type Budget, type JournalBudget } from '~/services/budgetService';
import { useWorkflowService, type WorkflowStep } from '~/services/workflowService';
import { creditStatus, invoiceMoney, invoiceDate, invoiceClosed, invoiceQuantity } from '~/utils/invoiceDisplay';
import { statusDisplayMap, getStatusClass } from './types';
import WorkflowStatus from './WorkflowStatus.vue';
import { projectBudgetWorkflow, projectRefundDelivery } from '~/utils/budgetWorkflow';
import InvoiceHistory from './InvoiceHistory.vue';
import UploadedPDFViewer from './UploadedPDFViewer.vue';
import InvoiceDocumentPreview from './InvoiceDocumentPreview.vue';
import OutgoingInvoicePositions from './OutgoingInvoicePositions.vue';

const props = defineProps<{ outgoing: boolean }>();
const route = useRoute();
const access = useAccess();
const menu = useNavigationUpdates();
const mailSender = ref<string | null>(null);
const ruleDialog = ref<{ start: () => void }>();
const canCreateRule = computed(() => {
  if (props.outgoing || !access.can('inbox.rules.manage')) return false;
  const rights = access.access.value;
  return rights?.roles.some(role => role === 'treasurer' || role === 'secretary')
    || (!!budget.value?.org_unit_id && !!rights?.responsible_org_ids?.includes(budget.value.org_unit_id));
});
const canBlock = computed(() => access.access.value?.roles.includes('treasurer') === true);
const blockConfirmed = ref(false), blocking = ref(false), blockError = ref('');
async function confirmBlock() {
  if (!invoice.value || !blockConfirmed.value || blocking.value) return;
  blocking.value = true; blockError.value = '';
  try {
    await $fetch('/api/v1/workflows/invoice/' + invoice.value.id + '/direct-debit-blocked', { method: 'POST', headers: { 'If-Match': String(invoice.value.version) } });
    blockConfirmed.value = false; await load();
  } catch (e) { blockError.value = (e as { data?: { detail?: string } }).data?.detail || 'Die Lastschriftsperre konnte nicht gespeichert werden. Bitte neu laden.'; }
  finally { blocking.value = false; }
}
const invoices = useInvoiceService();
const budgets = useBudgetService();
const workflows = useWorkflowService();
const invoice = ref<Invoice | null>(null);
const outgoingCorrections = ref<InvoiceCorrections>();
const hasFullCredit = computed(() => outgoingCorrections.value?.credits.some(credit => credit.kind === 'storno'));
const primaryBudgetAdjustment = computed(() => outgoingCorrections.value?.budget_adjustments?.find(row => row.budget_id === invoice.value?.budget_id));
const canReadBudgets = computed(() => access.can('budget.read'));
const budget = ref<Budget | null>(null);
const loading = ref(false);
const error = ref('');
const budgetError = ref('');
const workflowError = ref('');
const started = ref(true);
const nextStep = ref<WorkflowStep | null>(null);
const invoiceControl = ref<InvoiceBudgetControl | null>(null);
const budgetControl = computed(() => props.outgoing ? null : invoiceControl.value);
// The invoice can include shares outside the reader's organization. Only the
// budget endpoints establish which journals and balances this user may see.
const allocationBudgets = computed(() => {
  const visible = new Map<number, JournalBudget>();
  if (!canReadBudgets.value) return visible;
  for (const item of invoiceControl.value?.budgets || []) {
    if (item.id !== invoice.value?.budget_id) visible.set(item.id, item);
  }
  if (budget.value) visible.set(budget.value.id, budget.value);
  return visible;
});
const budgetControlError = ref('');
const budgetBlocked = computed(() => budgetControl.value?.pending && budgetControl.value.ready);
const invoiceBudgetStatus = computed(() => budgetControl.value?.budgets
  .filter(b => allocationBudgets.value.has(b.id)).map(b => b.monitoring)
  .filter(b => ['yellow', 'orange', 'red', 'purple'].includes(b.state))
  .sort((a, b) => budgetStatusPriority(a) - budgetStatusPriority(b))[0]);
const api = useApi();
const showPdf = ref(false);
const nonEInvoice = computed(() => !props.outgoing && invoice.value !== null && !invoice.value.has_xml);
const manualTiers = computed(() => {
  const saved = invoice.value?.manual_discount;
  return Array.isArray(saved) ? saved : saved ? [saved] : [];
});
const plainPdfPreview = computed(() => nonEInvoice.value && invoice.value?.has_pdf === true);
const detailSections = computed(() => nonEInvoice.value
  ? ['original', 'addresses', 'sources', 'details']
  : ['details', 'addresses', 'sources', 'original']);
const isDraft = computed(() => props.outgoing && invoice.value?.status === 'OUT_DRAFT_CREATED');
const pendingDispatch = computed(() => props.outgoing && invoice.value && !invoiceClosed(invoice.value) && (invoice.value.dispatch_data ? !invoice.value.dispatch_data.deliveries?.SENT2CUSTOMER : ['pending', 'OUT_DRAFT_CREATED', 'OUT_AWAITING_APPROVAL', 'OUT_APPROVED_READY_TO_SEND'].includes(invoice.value.status)));
const awaitingDelivery = computed(() => !!pendingDispatch.value && invoice.value?.status === 'OUT_APPROVED_READY_TO_SEND');
const sourceMetadata = computed(() => {
  const metadata = invoice.value?.has_xml ? invoice.value.source_metadata : null;
  return metadata && Object.values(metadata).some(value => Array.isArray(value) ? value.length > 0 : value != null && value !== '') ? metadata : null;
});
const outgoingPositions = computed(() => props.outgoing ? invoice.value?.outgoing_positions : null);
let generation = 0;
const overview = computed(() => invoiceOverviewLink(props.outgoing, route.query));
const editLink = computed(() => props.outgoing ? '/rechnungen/NeueRechnung?id=' + invoice.value?.id : '/rechnungen/EingangErfassen?id=' + invoice.value?.id);
const canEdit = computed(() => invoice.value && !invoice.value.is_self_billed && !invoice.value.refund_reference && access.can('invoice.write') && !started.value &&
  !workflowError.value && !loading.value && !invoiceClosed(invoice.value));
const assignedBudgets = computed(() => invoice.value?.budget_approvals?.map(share => share.budget_name).join(' · ') || budget.value?.name || '');
const fileUrl = computed(() => '/api/v1/invoices/' + invoice.value?.id + '/file');
const xmlUrl = computed(() => '/api/v1/invoices/' + invoice.value?.id + '/xml');
const formatLabel = computed(() => {
  if (invoice.value?.document_format === 'xrechnung') return 'XRechnung als XML mit zusätzlicher PDF-Leseansicht.';
  if (invoice.value?.document_format === 'zugferd') return 'ZUGFeRD / Factur-X mit eingebetteter XML.';
  if (invoice.value?.document_format === 'incoming') return 'Gespeichertes Eingangsoriginal mit zugehörigem Prüfbericht.';
  return 'Älterer Beleg ohne gespeicherten Formatnachweis.';
});
const money = (value: string | number | null | undefined) => invoiceMoney(value, invoice.value?.currency || 'EUR');
const hasDetailValue = (value: string | number | null | undefined) => value != null && (typeof value !== 'string' || value.trim() !== '');
const detailFields = computed(() => {
  const current = invoice.value;
  if (!current) return [];
  const serviceDates = [current.service_period_start, current.service_period_end];
  const servicePeriod = (nonEInvoice.value ? serviceDates.filter(hasDetailValue) : serviceDates).map(invoiceDate).join(' – ');
  return [
    ...(outgoingPositions.value ? [] : [
      { label: 'Netto', value: current.total_net_amount, display: money(current.total_net_amount) },
      { label: 'Umsatzsteuer', value: current.total_tax_amount, display: money(current.total_tax_amount) },
    ]),
    { label: 'Währung', value: current.currency, display: current.currency || 'EUR' },
    { label: 'Leistungszeitraum', value: serviceDates.find(hasDetailValue), display: servicePeriod },
    ...[
      ['Kontoinhaber', current.account_name], ['IBAN', current.iban], ['BIC', current.bic],
      ['Bank', current.bank_name], ['USt-IdNr.', current.vat_id], ['Steuernummer', current.tax_number],
      ['Zahlungsbedingungen', current.payment_terms],
    ].map(([label, value]) => ({ label, value, display: value || 'Nicht hinterlegt' })),
  ].filter(field => !nonEInvoice.value || hasDetailValue(field.value));
});
async function load() {
  // Workflow changes reload the current invoice without navigating away.
  if (invoice.value) menu.refresh();
  const ticket = ++generation;
  loading.value = true; error.value = ''; budgetError.value = ''; workflowError.value = ''; started.value = true;
  budget.value = null; invoiceControl.value = null; nextStep.value = null;
  try {
    const id = uuidFromQuery(route.query.id);
    if (!id) throw new Error('Ungültige Rechnungs-ID.');
    const result = await invoices.getInvoice(id);
    if (ticket !== generation) return;
    if (result.is_outgoing !== props.outgoing) throw new Error('Dieser Beleg gehört zum anderen Rechnungsbereich.');
    const resetPdf = invoice.value?.id !== result.id || invoice.value?.has_xml !== result.has_xml || invoice.value?.has_pdf !== result.has_pdf;
    invoice.value = result;
    if (resetPdf) showPdf.value = nonEInvoice.value && result.has_pdf;
    const needsAllocationBudgets = canReadBudgets.value && result.budget_approvals?.some(row => row.budget_id !== result.budget_id);
    const [budgetResult, stepsResult, controlResult] = await Promise.allSettled([
      canReadBudgets.value && result.budget_id ? budgets.getBudget(result.budget_id) : Promise.resolve(null),
      workflows.getWorkflowsForInvoice(result.id),
      props.outgoing && !needsAllocationBudgets ? Promise.resolve(null) : api.get<InvoiceBudgetControl>('/api/v1/invoices/' + result.id + '/budget-control'),
    ]);
    if (ticket !== generation) return;
    invoiceControl.value = controlResult.status === 'fulfilled' ? controlResult.value : null;
    budgetControlError.value = !props.outgoing && controlResult.status === 'rejected' ? 'Die Budgetkontrolle konnte nicht geladen werden. Bitte die Rechnung neu laden.' : '';
    if (budgetResult.status === 'fulfilled') {
      if (budgetResult.value?.id === result.budget_id) budget.value = budgetResult.value;
    } else if (budgetResult.reason?.statusCode !== 403) {
      budgetError.value = 'Die Budgetangaben konnten nicht geladen werden.';
    }
    if (stepsResult.status === 'fulfilled') {
      started.value = stepsResult.value.some(step => step.completed);
      nextStep.value = projectRefundDelivery(projectBudgetWorkflow(stepsResult.value), result.refund_reference,
        result.dispatch_data?.self_billing_delivery?.at).find(step => !step.completed) || null;
    }
    else workflowError.value = 'Die Freigabeschritte konnten nicht geladen werden. Bearbeitung vorerst gesperrt.';
  } catch (caught: unknown) {
    const cause = caught as { status?: number; statusCode?: number; response?: { status?: number }; message?: string };
    if (ticket !== generation) return;
    invoice.value = null;
    const status = cause?.status || cause?.statusCode || cause?.response?.status;
    error.value = status === 403 ? 'Für diese Rechnung besteht keine Zugriffsberechtigung.' :
      status === 404 ? 'Die Rechnung wurde nicht gefunden.' :
      status === 401 ? 'Ihre Sitzung ist abgelaufen. Bitte erneut anmelden.' :
      ['Ungültige Rechnungs-ID.', 'Dieser Beleg gehört zum anderen Rechnungsbereich.'].includes(cause?.message || '') ? cause.message! :
      'Die Rechnung konnte nicht geladen werden.';
  } finally { if (ticket === generation) loading.value = false; }
}
watch(() => route.query.id, () => { showPdf.value = false; invoice.value = null; outgoingCorrections.value = undefined; void load(); });
// "Eingang öffnen" opens another tab. Refresh the comparison on return without
// remounting the workflow or discarding a partially completed form.
async function refreshIncomingMatches() {
  const current = invoice.value;
  const ticket = generation;
  if (loading.value || props.outgoing || !current?.duplicate_documents?.length) return;
  try {
    const updated = await invoices.getInvoice(current.id);
    if (generation === ticket && current === invoice.value && updated.version === current.version) {
      current.duplicate_documents = updated.duplicate_documents;
      current.duplicate_check = updated.duplicate_check;
    }
  } catch {
    // Keep the existing warning until the next successful read.
  }
}
onMounted(() => {
  if (typeof window !== 'undefined') window.addEventListener('focus', refreshIncomingMatches);
  return load();
});
onBeforeUnmount(() => {
  generation++;
  window.removeEventListener('focus', refreshIncomingMatches);
});
</script>
<style scoped>
.credit-tag { display:inline-flex;align-items:center;gap:6px;color:var(--success-text);background:var(--success-bg);padding:6px 10px;border-radius:8px;font-size:13px;font-weight:600; }
.credit-tag svg { width:17px;height:17px; }
.invoice-credits{display:grid;gap:12px;margin-top:24px;padding-top:16px;border-top:1px solid var(--line)}.invoice-credits h3,.credit-record-header p{margin:0}.credit-record{padding:14px;border:1px solid var(--line);border-radius:10px}.credit-record-header{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}.credit-record-header>div{flex:1;min-width:120px}.credit-record-header>strong{font-variant-numeric:tabular-nums}
.responsibility-notice{padding:22px 24px;margin-bottom:24px;background:var(--surface-subtle);border:1px solid var(--line);border-left:4px solid var(--accent-line);border-radius:12px}.responsibility-notice p{line-height:1.65;font-size:.9rem}.summary-values>div{min-width:0}.detail-column{align-content:start}.detail-column :deep(input),.detail-column :deep(select){max-width:100%;min-width:0}

.detail-header, .summary-heading { display:flex; justify-content:space-between; align-items:flex-start; gap:20px; margin-bottom:24px; }
.detail-header > div, .detail-column, .summary-heading > div { min-width:0; }
.eyebrow { text-transform:uppercase; letter-spacing:.09em; font-size:.72rem; font-weight:700; color:var(--muted); margin-bottom:8px; }
.detail-card { background:var(--surface); border:1px solid var(--line); border-radius:14px; padding:24px; min-width:0; }
.summary-card { margin-bottom:24px; }
.detail-columns {
  display:grid;
  grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);
  grid-template-areas:'notice notice' 'document workflow' 'document context';
  grid-template-rows:auto auto 1fr;
  column-gap:24px;
  align-items:start;
}
.detail-column { display:grid; gap:24px; }.detail-column :deep(.history) { margin-top:0; }
.document-column { grid-area:document; }
.context-column { grid-area:context; }
.assignment-card { container-type:inline-size; }
.assignment-heading { display:flex; align-items:center; justify-content:space-between; margin-bottom:14px; }
.assignment-heading h2 { margin:0; }
.workflow-section { grid-area:workflow; margin-bottom:24px; min-width:0; }
h2 { font-size:1.15rem; font-weight:700; margin-bottom:14px; }h3 { font-size:.9rem; font-weight:700; margin-bottom:8px; }
.summary-heading h2 { font-size:1.4rem; }.badges { display:flex; gap:8px; flex-wrap:wrap; }.badges span { padding:6px 10px; border-radius:6px; font-size:.8rem; font-weight:600; }
.archive-badge { background:var(--surface-subtle); color:var(--muted); }.summary-values { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:20px; }.summary-values dt { margin-bottom:8px; }dt, .subtle { color:var(--muted); font-size:.875rem; }
.amount { font-size:1.5rem; font-weight:700; }.notice { margin:16px 0; padding:14px; border-radius:8px; background:var(--surface-subtle); font-size:.875rem; line-height:1.6; }
.treasury-review-notice { grid-area:notice; margin:0 0 16px; }
.file-actions { display:flex; flex-wrap:wrap; gap:10px; margin:20px 0; }.details-grid { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.5fr); gap:12px 18px; }
.assignment-card > .details-grid { grid-template-columns:minmax(max-content,1fr) minmax(0,2fr); }
@container (max-width:360px) {
  .assignment-card > .details-grid { grid-template-columns:minmax(0,1fr); gap:4px; }
  .assignment-card > .details-grid dd { margin-bottom:10px; }
}
.original-heading { display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:8px 20px; margin-bottom:14px; }.original-heading h2 { margin-bottom:0; }
.addresses { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:20px; }.addresses p { margin:4px 0; }.multiline { white-space:pre-wrap; }.notes-heading { margin-top:24px; }
.invoice-introduction { margin-bottom:24px; overflow-wrap:anywhere; }.invoice-introduction h3 { margin-bottom:12px; }
.additional-details { margin-top:18px; border-top:1px solid var(--line); }
.additional-details summary { color:var(--muted); font-size:.875rem; font-weight:650; }
.additional-details .details-grid { margin:0 0 8px; }
p, h1, h2, dd, strong, a { overflow-wrap:anywhere; }summary { cursor:pointer; padding:14px 0; min-height:44px; }.positions { margin-top:16px; }.positions li { padding:14px 0; border-top:1px solid var(--line); }.positions p { margin-top:8px; }
@media(max-width:1000px) {
  .detail-columns { grid-template-columns:minmax(0,1fr); grid-template-areas:'workflow' 'notice' 'document' 'context'; grid-template-rows:none; }
  .document-column { margin-bottom:24px; }
  .summary-values { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
@media(max-width:600px) { .detail-header, .summary-heading { flex-direction:column; }.detail-card { padding:18px; }.details-grid, .addresses { grid-template-columns:minmax(0,1fr); }.details-grid dd { margin-bottom:8px; }.file-actions { flex-direction:column; }.amount { font-size:1.25rem; } }
</style>
