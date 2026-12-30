<template>
  <section class="workflow-panel" :aria-busy="isLoading" aria-label="Prüfung und Freigabe">
    <header class="workflow-header">
      <p v-if="refund"><NuxtLink :to="`/rechnungen/RechnungsDetails?id=${refund.original_id}`">Zur Originalrechnung {{ refund.original_number }}</NuxtLink></p>
      <p v-else>{{ supplierCredit ? 'Lieferantengutschrift ' + invoiceNumber : 'Rechnung #' + invoiceId + ' · ' + (nextStepInfo.isOutgoing ? 'Ausgangsrechnung' : 'Eingangsrechnung') }}</p>
      <h2>Prüfung und Freigabe</h2>
      <div v-if="menuAvailable" ref="workflowMenu" class="workflow-menu" @keydown.esc.stop="closeWorkflowMenu(true)">
        <button type="button" class="workflow-menu-trigger" aria-label="Weitere Vorgangsaktionen" :aria-expanded="menuOpen" @click="menuOpen = !menuOpen"><AppIcon name="more" /></button>
        <div v-if="menuOpen" class="workflow-menu-items">
          <NuxtLink v-if="incomingEditLink" :to="incomingEditLink" @click="closeWorkflowMenu()">{{ supplierCredit ? 'Gutschrift überarbeiten' : 'Rechnung überarbeiten' }}</NuxtLink>
          <button v-if="corrections?.refund_edit" type="button" @click="openAction('edit-refund')">Teilgutschrift überarbeiten</button>
          <button v-if="paymentMethodTarget" type="button" @click="openAction('payment-method')">Zahlungsart ändern</button>
          <button v-if="!outgoing && canCreateRule" type="button" @click="closeWorkflowMenu(true); emit('create-rule')">Regel aus Rechnung erstellen</button>
          <button v-if="remainderLabel" type="button" @click="openAction('remainder')">{{ remainderLabel }}</button>
          <button v-if="corrections?.return_payments?.length" type="button" @click="openAction('return')">Wegen Rückbuchung wieder öffnen</button>
          <button v-if="corrections?.can_create_credit" type="button" @click="openAction('credit')">Teilgutschrift erstellen</button>
          <button v-if="corrections?.can_create_full_refund" type="button" @click="openAction('full-refund')">Stornorechnung erstellen</button>
          <button v-if="corrections?.balance.tracked || corrections?.balance.correction_pending" type="button" @click="openAction('history')">Korrekturen und Zahlungen</button>
          <button v-if="!closed && nextStepInfo.canCancel" type="button" class="workflow-cancel-action" @click="openAction('cancel')">Workflow abbrechen</button>
        </div>
      </div>
    </header>
    <RechnungenReturnDecision
      v-if="outgoing && corrections?.return_review && (corrections.return_review.pending || corrections.return_review.decision)"
      :key="invoiceId + version" :review="corrections.return_review" :balance="corrections.balance"
      :invoice-id="invoiceId" :invoice-number="invoiceNumber" :version="version"
      :pause="reminderPause" @saved="correctionChanged" />
    <div v-else-if="corrections?.return_review?.tasks.length" class="bank-review">
      <strong>Zahlungsrückgabe vom {{ invoiceDate(corrections.return_review.day) }}</strong>
      <div v-for="task in corrections.return_review.tasks" :key="task" class="return-task">
        <strong>{{ taskLabels[task] }}</strong>
        <template v-if="corrections.return_review.allowed.includes(task)">
          <label class="form-field">Ergebnis der Prüfung<input v-model="taskNotes[task]" maxlength="500" placeholder="Ergebnis oder nächster Schritt"></label>
          <button type="button" class="secondary-button" :disabled="isExecuting || taskNotes[task].trim().length<5" @click="finishTask(task)">Prüfung abschließen</button>
        </template>
      </div>
    </div>
    <div v-if="corrections?.bank_review" class="bank-review">
      <strong>{{ corrections.bank_review.debit ? 'Lastschrift' : 'Kontoauszug' }} · {{ Number(corrections.balance.outstanding) ? 'Teilzahlung erfasst' : 'Bezahlt' }}</strong>
      <p>{{ reviewNotice }}</p>
      <button v-if="corrections.bank_review.can_verify" class="secondary-button" :disabled="isExecuting" @click="verifyStatement">Bereits erfassten Kontoauszug bestätigen</button>
    </div>
    <div v-if="corrections && !(outgoing && corrections.return_review?.pending) && (corrections.balance.tracked || corrections.can_create_credit || corrections.can_record_payment)" class="workflow-balance">
      <span>{{ Number(corrections.balance.refundable) ? 'Guthaben' : 'Offener Betrag' }}</span>
      <strong>{{ invoiceMoney(Number(corrections.balance.refundable) ? corrections.balance.refundable : corrections.balance.outstanding, currency) }}</strong>
    </div>
    <RechnungenInvoiceWaiverDecision
      v-if="corrections?.waiver_request && corrections.waiver_request.state !== 'rejected'" :request="corrections.waiver_request"
      :invoice-id="invoiceId" :version="version" :currency="currency" @saved="correctionChanged" />
    <p v-if="awaitingBudget" class="workflow-empty awaiting-budget">{{ supplierCredit ? 'Die Gutschrift' : 'Die Rechnung' }} wartet im Sekretariat auf eine Budgetzuordnung. Freigabe und Zahlung sind pausiert.</p>
    <div v-else class="workflow-content">
      <div class="workflow-section-heading">
        <h3>Workflow-Schritte</h3><HelpHint label="Workflow-Schritte" :text="helpText" hover /><span class="workflow-progress">{{ progressLabel }}</span>
      </div>
      <p v-if="isLoading" class="workflow-empty" role="status">Prozessschritte werden geladen …</p>
      <div v-else-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="secondary-button" @click="loadWorkflowData">Erneut laden</button></div>
      <p v-else-if="!workflowSteps.length" class="workflow-empty">Für diesen Vorgang sind keine Prozessschritte hinterlegt.</p>
      <template v-else>
        <p v-if="duplicateBlocked && !closed" class="error-box" role="status">Dublettenprüfung offen. Freigabe und Zahlung sind bis zur Klärung gesperrt.</p>
        <p v-if="budgetControlError" class="error-box" role="alert">{{ budgetControlError }} <button type="button" class="secondary-button" @click="emit('status-changed')">Neu laden</button></p>
        <p v-if="correctionError" class="error-box" role="alert">Korrekturen und Zahlungen konnten nicht geladen werden. <button type="button" class="secondary-button" @click="loadCorrections">Neu laden</button></p>
        <div v-if="nextStepInfo.cancelled" class="workflow-cancellation" role="status">
          <strong>Workflow abgebrochen</strong>
          <p v-if="nextStepInfo.cancellationMode === 'internal'">Der Vorgang wurde intern beendet. Es wurde keine Stornorechnung versendet.</p>
          <template v-else><p>Stornorechnung {{ nextStepInfo.cancellationNumber }} · {{ cancellationDeliveryLabel }}</p><button type="button" class="secondary-button" @click="cancellationPreview = true">Stornorechnung ansehen</button></template>
        </div>
        <p v-else-if="closed" class="workflow-result" :class="{ rejected: hasRejection }" role="status"><AppIcon :name="hasRejection ? 'close' : 'check'" />{{ hasRejection ? 'Vorgang abgelehnt' : 'Vorgang abgeschlossen' }}</p>
        <p v-else-if="draft" class="workflow-empty" role="status">Die Rechnung ist wieder im Entwurf. Nach dem Speichern beginnt die Freigabe von vorn.</p>
        <ol class="workflow-steps">
          <template v-for="row in timeline" :key="row.key">
          <li v-if="row.failure" class="workflow-step" :data-state="row.failure.resolution ? 'done' : 'current'">
            <span class="workflow-step-icon" aria-hidden="true"><AppIcon :name="row.failure.resolution ? 'check' : 'mail'" /></span>
            <div class="workflow-step-main delivery-issue">
              <div class="workflow-step-heading">
                <h4>E-Mail nicht zugestellt</h4>
                <span class="workflow-step-status">{{ row.failure.resolution ? 'Geklärt' : row.failure.retry_id ? 'Vorgemerkt' : 'Offen' }}</span>
              </div>
              <p class="workflow-responsibility">{{ invoiceTimestamp(row.failure.at, 'Europe/Berlin') }} · {{ row.failure.recipient }}</p>
              <p class="delivery-reason">{{ row.failure.reason }}</p>
              <a class="report-file" :href="`/api/v1/inbox/invoices/${invoiceId}/originals/${row.failure.document_id}/file`">
                <AppIcon name="download" /> Zustellbericht herunterladen (.eml)
              </a>
              <template v-if="row.failure.resolution">
                <p class="delivery-result">{{ resolutionLabels[row.failure.resolution] }}</p>
                <p v-if="row.failure.retry_recipient" class="delivery-reason">An {{ row.failure.retry_recipient }}</p>
                <p v-if="row.failure.manual_note" class="delivery-reason">{{ row.failure.manual_note }}</p>
                <p v-if="row.failure.resolved_at" class="workflow-responsibility">
                  {{ invoiceTimestamp(row.failure.resolved_at, 'Europe/Berlin') }}<template v-if="row.failure.actor_name"> · {{ row.failure.actor_name }}</template>
                </p>
                <p v-if="row.failure.comment" class="delivery-reason">{{ row.failure.comment }}</p>
              </template>
              <p v-else-if="row.failure.retry_id || !nextStepInfo.canExecute" class="workflow-action-notice">
                {{ nextStepInfo.permissionReason || 'Bestätigung durch den Mailserver ausstehend.' }}
              </p>
              <template v-else-if="!closed">
                <button type="button" class="primary-button" :disabled="isExecuting || mailOpen" @click="manualMail = false; mailOpen = true">
                  <AppIcon name="send" /> Rechnung erneut versenden
                </button>
                <details class="receipt">
                  <summary>Rechnung bereits zugegangen?</summary>
                  <form @submit.prevent="confirmReceipt">
                    <label>Wie wurde der Zugang bestätigt? (Pflichtfeld)
                      <textarea
                        v-model="receiptComment" rows="3" maxlength="2000" required :disabled="isExecuting"
                        placeholder="z. B. Empfang heute telefonisch bestätigt" />
                    </label>
                    <p v-if="receiptError" role="alert" class="error-box">{{ receiptError }}</p>
                    <button class="secondary-button" type="submit" :disabled="isExecuting || !receiptComment.trim()">
                      Zugang ohne erneuten Versand bestätigen
                    </button>
                  </form>
                </details>
              </template>
            </div>
          </li>
          <li v-else-if="row.event" class="workflow-step" :data-state="correctionStep(row.event)">
            <span class="workflow-step-icon" aria-hidden="true"><AppIcon :name="correctionStep(row.event) === 'rejected' ? 'close' : correctionStep(row.event) === 'pending' ? 'clock' : 'check'" /></span>
            <div class="workflow-step-main">
              <div class="workflow-step-heading"><h4>{{ eventTitle(row.event) }}</h4><span class="workflow-step-status">{{ eventStatus(row.event) }}</span></div>
              <p v-if="row.event.kind === 'waiver_rejected'" class="workflow-responsibility">
                Beantragter Verzicht · {{ invoiceMoney(row.event.amount, currency) }}
              </p>
              <p v-else class="workflow-responsibility">
                <template v-if="row.event.early_bank_method">{{ bankMethods[row.event.early_bank_method] }} · </template>
                {{ invoiceMoney(row.event.amount, currency) }}<template v-if="row.event.number"> · {{ row.event.number }}</template>
                <template v-if="row.event.kind !== 'credit'"> · Buchungsdatum {{ invoiceDate(row.event.date) }}</template>
                <template v-else-if="creditDocuments[row.event.id]?.issued_at"> · Ausgestellt {{ invoiceTimestamp(row.event.date, 'Europe/Berlin') }}</template>
              </p>
              <p v-if="row.event.return_details" class="workflow-responsibility">
                {{ row.event.return_details.bank ? 'Kontoauszug' : 'Manuell erfasst' }} · Danach offen {{ invoiceMoney(row.event.return_details.outstanding,currency) }}
                <template v-if="row.event.return_details.fee && Number(row.event.return_details.fee)"> · Gebühr {{ invoiceMoney(row.event.return_details.fee,currency) }}
                  <NuxtLink v-if="row.event.return_details.booking_id" :to="'/budget/buchungen?budget='+row.event.return_details.budget_id"> · Buchung #{{ row.event.return_details.booking_id }}</NuxtLink>
                </template>
              </p>
              <WorkflowStepEvidence :entries="correctionEvidence(row.event)" />
              <NuxtLink
                v-if="creditDocuments[row.event.id]?.refund_invoice_id" class="secondary-button"
                :to="`/rechnungen/RechnungseingangEinzelansicht?id=${creditDocuments[row.event.id]?.refund_invoice_id}`">Freigabevorgang öffnen</NuxtLink>
              <RechnungenInvoiceCreditPdf
                v-if="row.event.kind === 'credit' && creditDocuments[row.event.id]"
                :invoice-id="invoiceId" :credit="creditDocuments[row.event.id]!" :label="creditDocuments[row.event.id]?.kind === 'storno' ? 'Stornorechnung ansehen' : 'Teilgutschrift ansehen'" />
            </div>
          </li>
          <li v-else-if="row.step" class="workflow-step" :data-state="stepState(row.step)" :class="{ 'budget-exception-step':row.step.budget_control && isCurrentStep(row.step), 'budget-rejected-step':row.step.rejected }" :aria-current="isCurrentStep(row.step) ? 'step' : undefined">
            <span class="workflow-step-icon" aria-hidden="true"><AppIcon v-if="stepState(row.step) === 'rejected' || stepState(row.step) === 'cancelled'" name="close" /><AppIcon v-else-if="row.step.completed" name="check" /><AppIcon v-else-if="row.step.budget_control" name="lock" /><AppIcon v-else-if="isCurrentStep(row.step)" name="arrow" /><template v-else>{{ row.position }}</template></span>
            <div class="workflow-step-main">
              <div class="workflow-step-heading"><h4 :title="showPayment(row.step) || reviewingPayment(row.step) || row.step.statement_closure ? undefined : row.step.description">{{ stepTitle(row.step) }}</h4><span class="workflow-step-status">{{ stateLabel(row.step) }}</span></div>
              <p class="workflow-responsibility">{{ automaticClose(row.step) ? 'System' : workflowRole(row.step) }}</p>
              <p v-if="!showPayment(row.step) && !reviewingPayment(row.step) && !row.step.statement_closure && workflowDetail(row.step) && !(supplierCredit && ['MARK_AS_PAID','PAID'].includes(row.step.step_id))" class="workflow-step-detail">{{ workflowDetail(row.step) }}</p>
              <slot v-if="row.step.step_id === 'REFUND_DELIVERY'" name="refund-delivery" />
              <WorkflowStepEvidence v-else :entries="evidence(row.step)" />
              <div v-if="row.step.review_checklist?.length && (row.step.completed || (isCurrentStep(row.step) && nextStepInfo.canExecute))" class="review-list">
                <strong>{{ row.step.completed ? 'Bestätigte Prüfpunkte' : 'Prüfliste' }}</strong>
                <label v-for="item in row.step.review_checklist" :key="item">
                  <input v-if="!row.step.completed" v-model="reviewItems" type="checkbox" :value="item" :disabled="isExecuting">
                  <span v-else>✓</span> {{ item }}
                </label>
              </div>
              <p v-for="msg in row.step.review_exchange" :key="msg.at" class="workflow-step-detail">
                <strong>{{ messageLabels[msg.kind] }} · {{ new Date(msg.at).toLocaleString('de-DE') }}</strong> {{ msg.text }}
              </p>
              <details v-if="!closed && isCurrentStep(row.step) && nextStepInfo.reviewMessage" class="review-list">
                <summary>{{ messageLabels[nextStepInfo.reviewMessage] }}</summary>
                <p>Die Prüfung bleibt offen. Eine Antwort erteilt keine Freigabe.</p>
                <textarea v-model="messageText" rows="3" maxlength="2000" aria-label="Nachricht zur Prüfung" />
                <button class="secondary-button" :disabled="isExecuting || !messageText.trim()" @click="sendReviewMessage">Bestätigen</button>
              </details>
              <p v-if="isCurrentStep(row.step) && !row.step.budget_control && row.step.step_id !== 'REFUND_DELIVERY' && actionCopy(row.step)" class="workflow-action-copy">{{ actionCopy(row.step) }}</p>
              <template v-if="isCurrentStep(row.step) && !row.step.budget_control">
                <p v-if="secondReminderNotice" class="workflow-action-notice reminder-notice" role="status">
                  <AppIcon name="info" /><span>{{ secondReminderNotice }}</span>
                </p>
                <p v-else-if="blockedActionReason && row.step.step_id !== 'REFUND_DELIVERY' && !reviewingPayment(row.step)" class="workflow-action-notice" role="status"><AppIcon name="clock" />{{ blockedHint }}</p>
                <RechnungenInvoiceSettlementForm
                  v-if="creditPayment && corrections?.can_record_payment && !budgetControlError && !closed && !duplicateBlocked"
                  :key="invoiceId + ':' + version + ':' + corrections.balance.outstanding"
                  :invoice-id="invoiceId" :version="version" :currency="currency" :maximum="corrections.balance.outstanding"
                  :document-date="documentDate" :budget-start-date="budgetStartDate"
                  payment review-payment supplier-credit :expense-reduction="expenseReduction" :booking-locked="corrections.balance.tracked"
                  :budget-label="budgetLabel" @busy="paymentBusy = $event" @saved="correctionChanged" />
                <p v-if="transferRestored && showPaymentDate && shouldShowActionButtons" class="workflow-action-notice" role="status">
                  <AppIcon name="info" />Von Lastschrift auf Überweisung umgestellt. Bitte vor der Überweisung prüfen, ob der Lieferant bereits eingezogen hat oder noch einziehen wird.
                </p>
                <label v-if="shouldShowActionButtons && showPaymentDate" class="form-field">Bezahldatum
                  <input
                    v-model="paymentDate" type="date" required :min="(Number(todayBerlin.slice(0,4))-1) + '-01-01'" :max="todayBerlin"
                    :aria-invalid="!!dateError" :aria-describedby="dateError ? dateErrorId : undefined" :disabled="isExecuting || isCompleting">
                  <small v-if="dateError" :id="dateErrorId" class="field-error" role="alert">{{ dateError }}</small>
                </label>
                <fieldset
                  v-if="shouldShowActionButtons && showPaymentDate && discountOptions.length" class="discount-choice"
                  :disabled="isExecuting || isDeclining || isCompleting">
                  <legend>Tatsächlich gezahlt</legend>
                  <label>
                    <input v-model="discountIndex" type="radio" :name="'discount-' + invoiceId" :value="null">
                    <span><strong>{{ invoiceMoney(discountOptions[0]?.original, currency) }}</strong> ohne Skonto</span>
                  </label>
                  <label v-for="option in discountOptions" :key="option.index" :class="{ expired: paymentDate > option.deadline }">
                    <input
                      v-model="discountIndex" type="radio" :name="'discount-' + invoiceId" :value="option.index"
                      :disabled="!paymentDate || paymentDate > option.deadline">
                    <span><strong>{{ invoiceMoney(option.amount, currency) }}</strong> mit {{ invoiceQuantity(option.percent) }} % Skonto
                      <small>Bis {{ invoiceDate(option.deadline) }}<template v-if="paymentDate > option.deadline"> · Frist abgelaufen</template></small>
                    </span>
                  </label>
                  <p v-if="selectedDiscount && !dateError" role="status">{{ invoiceMoney(selectedDiscount.deduction, currency) }} werden im Budget wieder frei.</p>
                </fieldset>
                <ActionCommentField v-if="shouldShowActionButtons && !waiverPending" v-model="actionComment" :required="row.step.review_comment_required" :disabled="isExecuting || isCompleting || isDeclining" />
                <WorkflowActions v-if="shouldShowActionButtons" v-model:open="showSecondaryActions" :primary="primaryButtonAction" :secondary="secondaryButtonActions" :busy="isExecuting || isCompleting || isDeclining" />
              </template>
              <p v-if="awaitingDelivery && row.step.step_id === 'SENT2CUSTOMER'" class="workflow-action-notice"><AppIcon name="clock" />Bestätigung durch den Mailserver ausstehend.</p>
              <button
                v-if="!mailOpen && nextStepInfo.canReturn && isCurrentStep(row.step)"
                type="button" class="draft-button" :disabled="isExecuting || returning" @click="openDraft(version)">
                <AppIcon name="undo" />Zurück zum Entwurf
              </button>
              <BudgetInvoiceControl v-if="row.step.budget_control && isCurrentStep(row.step) && budgetControl" :invoice-id="invoiceId" :control="budgetControl" :duplicate-blocked="duplicateBlocked" @updated="budgetDecisionChanged" />
            </div>
          </li>
          </template>
        </ol>
      </template>
    </div>
    <footer v-if="workflowSteps[0]?.process_version_number" class="workflow-footer"><AppIcon name="check" />Prozessversion {{ workflowSteps[0].process_version_number }} · signiert</footer>
    <Teleport to="body"><div v-if="notification.show" class="workflow-notification" :class="notification.type" :role="notification.type === 'error' ? 'alert' : 'status'"><AppIcon :name="notification.type === 'error' ? 'alert' : 'check'" /><span>{{ notification.message }}</span><button type="button" aria-label="Meldung schließen" @click="notification.show=false"><AppIcon name="close" /></button></div></Teleport>
  </section>
  <InvoiceMailComposer
    v-if="mailOpen && (openFailure || currentStep)" v-model:comment="actionComment" :invoice-id="invoiceId"
    :manual="manualMail" :invoice-number="invoiceNumber" :customer-name="customerName" :version="version"
    :lead-approved="leadApproved" :step-id="openFailure ? 'SENT2CUSTOMER' : currentStep!.step_id"
    :failure-id="openFailure?.message_id" :can-return="!openFailure && nextStepInfo.canReturn"
    @close="mailClosed" @sent="mailSent" @return-to-draft="openDraft" />
  <RechnungenInvoiceWorkflowDialog
    v-if="draftVersion" title="Zurück zum Entwurf?" :invoice-number="invoiceNumber"
    :busy="returning" @close="draftVersion = undefined">
    <div class="draft-confirmation">
      <p>Sie können die Rechnung anschließend bearbeiten. Beim erneuten Einreichen müssen alle erforderlichen Freigaben neu erteilt werden.</p>
      <p class="draft-tip"><AppIcon name="info" />Bei aktiviertem E-Mail-Versand können Sie die Adresse im Versanddialog ändern. Die Freigabe bleibt dabei erhalten.</p>
      <p v-if="draftError" class="error-box" role="alert">{{ draftError }}</p>
      <button type="button" class="primary-button" :disabled="returning" @click="returnToDraft">{{ returning ? 'Wird zurückgesetzt …' : 'Als Entwurf bearbeiten' }}</button>
      <button type="button" class="secondary-button" :disabled="returning" @click="draftVersion = undefined">Abbrechen</button>
    </div>
  </RechnungenInvoiceWorkflowDialog>
  <RechnungenInvoiceWorkflowDialog
    v-if="activeAction === 'payment-method' && paymentMethodTarget"
    title="Zahlungsart ändern" :invoice-number="invoiceNumber" :busy="paymentBusy" @close="closeAction">
    <div class="draft-confirmation">
      <p v-if="paymentMethodTarget === 'transfer'">Statt den Lastschrifteinzug zu bestätigen, erhält die Kasse bei freigegebener Rechnung den Auftrag zur Überweisung. Bitte vorher prüfen, ob der Lieferant bereits eingezogen hat oder noch einziehen wird.</p>
      <p v-else>Der Lieferant zieht den Betrag ein. Die Kasse prüft den Einzug auf dem Konto. Ein offener Überweisungsauftrag in der App entfällt.</p>
      <p class="draft-tip"><AppIcon name="info" />Bestehende Freigaben bleiben erhalten. Die Änderung löst keine Bankzahlung aus und storniert keine bereits beauftragte Zahlung.</p>
      <p v-if="methodError" class="error-box" role="alert">{{ methodError }}</p>
      <button type="button" class="primary-button" :disabled="paymentBusy" @click="changePaymentMethod">
        {{ paymentBusy ? 'Wird geändert …' : paymentMethodTarget === 'transfer' ? 'Auf Überweisung umstellen' : 'Auf Lastschrift umstellen' }}
      </button>
      <button type="button" class="secondary-button" :disabled="paymentBusy" @click="closeAction">Abbrechen</button>
    </div>
  </RechnungenInvoiceWorkflowDialog>
  <InvoiceCancellationDialog v-if="!closed && activeAction === 'cancel'" :invoice-id="invoiceId" @close="closeAction" @cancelled="correctionChanged" />
  <RechnungenInvoicePreviewDialog
    v-if="cancellationPreview" :title="`Stornorechnung ${nextStepInfo.cancellationNumber}`"
    :pdf-url="`${cancellationBase}/pdf`" :xml-url="`${cancellationBase}/xml`" close-label="Schließen" @close="cancellationPreview = false" />
  <BankManualReturn
    v-if="activeAction==='return' && corrections?.return_payments?.length" :invoice-id="invoiceId" :invoice-number="invoiceNumber"
    :outgoing="!!outgoing" :method="paymentMethod" :payments="corrections.return_payments" @close="closeAction" @saved="correctionChanged" />
  <RechnungenInvoiceCreditDialog
    v-if="activeAction === 'edit-refund' && refund && corrections?.refund_edit"
    :invoice-id="refund.original_id" :invoice-number="refund.original_number" :refund-id="invoiceId"
    :edit="corrections.refund_edit" requires-approval :version="version" :currency="currency"
    :positions="corrections.refund_edit.positions" :balance="corrections.refund_edit.balance"
    :default-intro="corrections.refund_edit.intro" @close="closeAction" @saved="correctionChanged" />
  <RechnungenInvoiceCreditDialog
    v-if="(activeAction === 'credit' || activeAction === 'full-refund') && corrections" :invoice-id="invoiceId" :invoice-number="invoiceNumber"
    :full="activeAction === 'full-refund'" :requires-approval="corrections.needs_refund_approval"
    :version="version" :currency="currency" :positions="corrections.positions" :balance="corrections.balance" :default-intro="corrections.intro || ''" @close="closeAction" @saved="correctionChanged" />
  <RechnungenInvoiceWorkflowDialog
    v-if="corrections && (activeAction === 'payment' || (activeAction === 'remainder' && remainderLabel))"
    :title="activeAction === 'remainder' ? remainderLabel : 'Zahlung erfassen'" :invoice-number="invoiceNumber" :busy="paymentBusy" @close="closeAction">
    <RechnungenInvoiceSettlementForm
      :invoice-id="invoiceId" :version="version" :currency="currency" :maximum="corrections.balance.outstanding"
      :document-date="documentDate" :budget-start-date="budgetStartDate"
      :receipt-discount="corrections.receipt_discount" :receipt-waiver="corrections.receipt_waiver"
      :remainder-label="remainderLabel" :remainder-only="activeAction === 'remainder'" :already-paid="corrections.balance.paid"
      :waiver-pending="waiverPending" payment review-payment
      @remainder="openAction('remainder')" @close="closeAction" @busy="paymentBusy = $event" @saved="correctionChanged" />
  </RechnungenInvoiceWorkflowDialog>
  <RechnungenInvoiceWorkflowDialog v-if="activeAction === 'history'" title="Korrekturen und Zahlungen" :invoice-number="invoiceNumber" @close="closeAction">
    <RechnungenInvoiceCorrections :invoice-id="invoiceId" :version="version" :currency="currency" outgoing @changed="correctionChanged" />
  </RechnungenInvoiceWorkflowDialog>
</template>

<script setup lang="ts">
import { describeNextStep } from "~/services/workflowService";
import InvoiceMailComposer from './InvoiceMailComposer.vue';
import InvoiceCancellationDialog from './InvoiceCancellationDialog.vue';
import ActionCommentField from './ActionCommentField.vue';
import WorkflowStepEvidence from './WorkflowStepEvidence.vue';
import WorkflowActions from './WorkflowActions.vue';
import HelpHint from '../HelpHint.vue';
import { workflowTitle, workflowRole, workflowDetail, workflowStepState, workflowStateLabel, workflowActionCopy, workflowEvidence, workflowHelp, correctionEvidence, remainderActionLabel } from '~/utils/workflowPresentation';

import { ref, reactive, onMounted, onBeforeUnmount, computed, watch, useId } from "vue";
import { berlinDay, firstReminderInView, observeBerlinDay, paymentDateError } from '~/utils/paymentDates';
import type { Invoice } from '~/services/invoiceService';
import { projectBudgetWorkflow, projectRefundDelivery, type DisplayWorkflowStep } from '~/utils/budgetWorkflow';
import type { InvoiceBudgetControl } from '~/types/budgetMonitoring';
import type { CorrectionEvent, InvoiceCorrections, ReturnTask } from '~/types/invoiceCorrection';
import { creditStatus, invoiceDate, invoiceMoney, invoiceQuantity, invoiceTimestamp } from '~/utils/invoiceDisplay';
import {
  useWorkflowService,
  type WorkflowStep, type DeliveryFailure, type PaymentDiscount,
} from "~/services/workflowService";
const boardName = useBoardName();
const mailOpen = ref(false);
const manualMail = ref(false);
type WorkflowAction = 'credit' | 'edit-refund' | 'full-refund' | 'payment' | 'remainder' | 'history' | 'cancel' | 'return' | 'payment-method';
const activeAction = ref<WorkflowAction>();
const paymentBusy = ref(false);
const paymentMethodTarget = ref<'transfer' | 'direct_debit' | null>(null);
const transferRestored = ref(false);
const methodError = ref('');
async function changePaymentMethod() {
  if (paymentBusy.value || !paymentMethodTarget.value) return;
  paymentBusy.value = true;
  methodError.value = '';
  try {
    await $fetch(`/api/v1/workflows/invoice/${props.invoiceId}/payment-method`, {
      method: 'PUT', retry: 0, headers: { 'If-Match': String(props.version) },
      body: { payment_method: paymentMethodTarget.value },
    });
    await correctionChanged();
    showNotification('Zahlungsart geändert.');
  } catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    methodError.value = typeof detail === 'string' ? detail : 'Zahlungsart konnte nicht geändert werden. Bitte Rechnung aktualisieren.';
  } finally { paymentBusy.value = false; }
}
const workflowMenu = ref<HTMLElement>();
const menuOpen = ref(false);
function closeWorkflowMenu(restoreFocus = false) {
  menuOpen.value = false;
  if (restoreFocus) workflowMenu.value?.querySelector('button')?.focus();
}
function openAction(action: WorkflowAction) {
  closeWorkflowMenu();
  methodError.value = '';
  activeAction.value = action;
}
async function closeAction() {
  const action = activeAction.value;
  paymentBusy.value = false;
  activeAction.value = undefined;
  await nextTick();
  if (action !== 'payment') workflowMenu.value?.querySelector('button')?.focus();
}
function menuPointerDown(event: PointerEvent) {
  const menu = workflowMenu.value;
  if (menuOpen.value && event.target instanceof Node && !menu?.contains(event.target)) {
    closeWorkflowMenu();
  }
}
function menuFocusIn(event: FocusEvent) {
  const target = event.target;
  if (menuOpen.value && target instanceof HTMLElement && target !== document.body && !workflowMenu.value?.contains(target)) {
    closeWorkflowMenu();
  }
}
const actionComment = ref('');
const reviewItems = ref<string[]>([]);
const messageText = ref('');
const messageLabels = { ask: 'Rückfrage an Ersteller', reply: 'Antwort auf Rückfrage', withdraw: 'Rückfrage zurückziehen' };
async function sendReviewMessage() {
  const step = currentStep.value;
  if (!step || isExecuting.value) return;
  isExecuting.value = true;
  try {
    await $fetch('/api/v1/workflows/invoice/' + props.invoiceId + '/review-message', {
      method: 'POST', body: { expected_invoice_version: step.invoice_version, expected_step_position: step.step_position,
        expected_step_id: step.step_id, kind: nextStepInfo.value.reviewMessage, comment: messageText.value },
    });
    messageText.value = '';
    await loadWorkflowData();
    emit('status-changed');
  } catch { showNotification('Rückfrage konnte nicht gespeichert werden. Bitte den Stand neu laden.', 'error'); }
  finally { isExecuting.value = false; }
}
const dateErrorId = useId();
const todayBerlin = ref(berlinDay());
const paymentDate = ref(todayBerlin.value);
const discountOptions = ref<PaymentDiscount[]>([]);
const discountIndex = ref<number | null>(null);
const selectedDiscount = computed(() => discountOptions.value.find(option => option.index === discountIndex.value));
const emit = defineEmits<{ 'status-changed': []; 'corrections-loaded': [InvoiceCorrections]; 'create-rule': [] }>();
function mailSent() {
  // InvoiceDetail remounts this panel with the new invoice version and its
  // delivery state. Don't combine the next steps with stale delivery props.
  isLoading.value = true;
  mailOpen.value = false;
  actionComment.value = '';
  emit('status-changed');
}
async function mailClosed() { mailOpen.value = false; await loadWorkflowData(); emit("status-changed"); }
async function correctionChanged() {
  actionComment.value = '';
  await closeAction();
  await loadWorkflowData();
  emit('status-changed');
}
const cancellationPreview = ref(false);
const cancellationBase = computed(() => `/api/v1/workflows/invoice/${props.invoiceId}/cancellation-document`);

// Props
const props = defineProps<{
  duplicateBlocked?: boolean;
  invoiceId: string;
  invoiceNumber: string;
  documentDate?: string;
  dueDate?: string | null;
  budgetStartDate?: string;
  customerName?: string | null;
  draft?: boolean;
  awaitingDelivery?: boolean;
  version: number;
  currency: string;
  outgoing: boolean;
  canCreateRule?: boolean;
  closed?: boolean;
  supplierCredit?: boolean;
  refund?: Invoice['refund_reference'];
  refundDeliveredAt?: string;
  incomingEditLink?: string;
  awaitingBudget?: boolean;
  expenseReduction?: boolean;
  budgetLabel?: string;
  paymentMethod?: 'transfer' | 'direct_debit';
  budgetControl?: InvoiceBudgetControl | null;
  budgetControlError?: string;
}>();

// State
const nativeSteps = ref<WorkflowStep[]>([]);
const deliveryFailures = ref<DeliveryFailure[]>([]);
const openFailure = computed(() => deliveryFailures.value.find(item => !item.resolution));
const receiptComment = ref(''), receiptError = ref('');
async function confirmReceipt() {
  const step = nativeSteps.value.find(item => item.step_id === 'SENT2CUSTOMER' && item.completed);
  if (!step || !openFailure.value || isExecuting.value || !receiptComment.value.trim()) return;
  isExecuting.value = true;
  receiptError.value = '';
  try {
    await $fetch(`/api/v1/workflows/invoice/${props.invoiceId}/redeliver`, {
      method:'POST', retry:0, body:{ expected_invoice_version:props.version, expected_step_id:step.step_id,
        expected_step_position:step.step_position, failure_id:openFailure.value.message_id,
        received:true, comment:receiptComment.value.trim() },
    });
    receiptComment.value = '';
    mailSent();
  } catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    receiptError.value = typeof detail === 'string' ? detail : 'Zugang konnte nicht bestätigt werden. Bitte erneut prüfen.';
  } finally { isExecuting.value = false; }
}
const resolutionLabels = {
  received:'Zugang ohne erneuten Versand bestätigt',
  manual:'Anderweitiger Versand dokumentiert',
  email:'Erneuter Versand vom Mailserver bestätigt',
};
const leadApproved = computed(() => nativeSteps.value.some(step => step.step_id === 'LEAD_APPROVAL' && step.completed));
const workflowSteps = computed(() => projectRefundDelivery(
  projectBudgetWorkflow(nativeSteps.value, props.budgetControl, boardName.value), props.refund, props.refundDeliveredAt));
const boardStepActive = computed(() => workflowSteps.value.find(step => !step.completed)?.budget_control === true);
async function verifyStatement() {
  isExecuting.value=true;
  try {
    await $fetch(correctionBase.value+'/bank-review',{method:'POST',body:{expected_invoice_version:props.version}});
    await budgetDecisionChanged();
  } catch { showNotification('Kontoauszug konnte nicht bestätigt werden. Bitte Rechnung aktualisieren.','error'); }
  finally { isExecuting.value=false; }
}
async function budgetDecisionChanged() { await loadWorkflowData(); emit('status-changed'); }
const isLoading = ref(false);
const isExecuting = ref(false);
const isDeclining = ref(false);
const isCompleting = ref(false);
const error = ref<string | null>(null);
const showSecondaryActions = ref(false);
const corrections = ref<InvoiceCorrections>();
const taskLabels = { clarify:'Rückgabe klären', account:'Bankverbindung prüfen', fee:'Weiterberechnung der Bankgebühr prüfen' };
const taskNotes = reactive({clarify:'',account:'',fee:''});
const reminderPause = computed(()=>{
  const until=corrections.value?.return_review?.pause_until;
  return !props.closed && until && until>todayBerlin.value ? until : '';
});
async function finishTask(task:ReturnTask) {
  isExecuting.value=true;
  try {
    await $fetch(correctionBase.value+'/return-review',{method:'POST',body:{version:props.version,task,note:taskNotes[task]}});
    taskNotes[task]='';
    await budgetDecisionChanged();
  } catch { showNotification('Prüfung konnte nicht abgeschlossen werden. Bitte Rechnung aktualisieren.','error'); }
  finally { isExecuting.value=false; }
}
const creditDocuments = computed(() => Object.fromEntries((corrections.value?.credits || []).map(credit => [credit.id, credit])));
const waiverPending = computed(() => corrections.value?.waiver_request?.state === 'pending');
const canRecordPayment = computed(() => props.outgoing && corrections.value?.can_record_payment === true);
const remainderLabel = computed(() => props.outgoing && !props.closed && !props.duplicateBlocked
  ? remainderActionLabel(corrections.value) : '');
const correctionError = ref(false);
const correctionBase = computed(() => `/api/v1/invoice-corrections/invoice/${props.invoiceId}`);
const menuAvailable = computed(() => !isLoading.value && !error.value && (
  paymentMethodTarget.value ||
  (!props.outgoing && props.canCreateRule) || remainderLabel.value || corrections.value?.return_payments?.length ||
  props.incomingEditLink || corrections.value?.refund_edit || (!props.closed && nextStepInfo.value.canCancel) || corrections.value?.can_create_credit || corrections.value?.can_create_full_refund ||
  corrections.value?.balance.tracked || corrections.value?.balance.correction_pending));
let correctionPoll: ReturnType<typeof setTimeout> | undefined;
let disposed = false;

async function loadCorrections() {
  clearTimeout(correctionPoll);
  correctionError.value = false;
  const pending = corrections.value?.balance.correction_pending || corrections.value?.return_review?.delivery === 'queued';
  try {
    const result = await $fetch<InvoiceCorrections>(correctionBase.value);
    if (disposed) return;
    corrections.value = result;
    emit('corrections-loaded', result);
    if (result.balance.correction_pending || result.return_review?.delivery === 'queued') correctionPoll = setTimeout(loadCorrections, 8000);
    else if (pending) emit('status-changed');
  } catch { if (!disposed) correctionError.value = true; }
}

// Enhanced state for better UX
const nextStepInfo = ref(describeNextStep([], { action:false, decline:false }));

// Notification
const notification = ref({
  show: false,
  message: "",
  type: "success" as "success" | "error" | "info",
});

// Services
const workflowService = useWorkflowService();
const draftVersion = ref<number>();
const returning = ref(false);
const draftError = ref('');
function openDraft(version: number) {
  draftError.value = '';
  draftVersion.value = version;
}
async function returnToDraft() {
  if (!draftVersion.value || returning.value || !nextStepInfo.value.canReturn) return;
  returning.value = true;
  try {
    await workflowService.returnToDraft(props.invoiceId, draftVersion.value);
    draftVersion.value = undefined;
    mailOpen.value = false;
    actionComment.value = '';
    emit('status-changed');
    await navigateTo('/rechnungen/NeueRechnung?id=' + props.invoiceId);
  } catch (e) {
    draftError.value = (e as Error).message || 'Die Rechnung konnte nicht zurückgesetzt werden. Bitte laden Sie den Vorgang neu.';
  } finally { returning.value = false; }
}

// Computed properties
const isWorkflowCompleted = computed(() => {
  return (
    workflowSteps.value.length > 0 &&
    workflowSteps.value.every((step) => step.completed)
  );
});

const shouldShowActionButtons = computed(() => {
  if (boardStepActive.value || props.budgetControlError || isLoading.value || (props.closed || isWorkflowCompleted.value)) {
    return false;
  }

  return !!primaryButtonAction.value || secondaryButtonActions.value.length > 0;
});
const cancellationDeliveryLabel = computed(() => ({ sent: 'Versand vom Mailserver bestätigt', queued: 'Zum Versand vorgemerkt',
  sending: 'Versand läuft', uncertain: 'Versand ungeklärt – bitte den Postausgang prüfen' }[nextStepInfo.value.cancellationDeliveryState] || 'Versandstatus im Postausgang prüfen'));

const currentStep = computed<WorkflowStep | undefined>(() => {
  if (isWorkflowCompleted.value) return undefined;
  return workflowSteps.value.find((step) => isCurrentStep(step));
});
watch([() => props.invoiceId, () => currentStep.value?.step_id, () => currentStep.value?.step_position], () => {
  actionComment.value = '';
  reviewItems.value = [];
  messageText.value = '';
  todayBerlin.value = berlinDay();
  paymentDate.value = todayBerlin.value;
});
const paymentStep = computed(() => ['MARK_AS_PAID', 'PAID', 'PROCESS_CLOSED'].includes(currentStep.value?.step_id || ''));
const reviewNotice = computed(() => {
  const review = corrections.value?.bank_review;
  if (!review) return '';
  if (paymentStep.value) return review.independent
    ? 'Die Freigaben liegen vor. Eine weitere Person aus der Kasse muss nur den Kontoauszug prüfen.'
    : 'Die Freigaben liegen vor. Bitte den Zahlungsnachweis prüfen.';
  const pending = boardStepActive.value ? 'Wegen der Budgetsperre fehlt noch die Freigabe durch '+boardName.value+'.'
    : currentStep.value?.step_id === 'LEAD_APPROVAL' ? 'Die sachliche Prüfung ist abgeschlossen. Die Leitungsfreigabe steht noch aus.'
    : currentStep.value?.step_id === 'BUDGET_APPROVAL' ? 'Bitte die sachliche Richtigkeit prüfen.'
    : 'Weitere Freigaben stehen noch aus.';
  if (review.independent) return pending + ' Anschließend muss eine weitere Person aus der Kasse den Kontoauszug prüfen.';
  if (Number(corrections.value?.balance.outstanding)) return pending + ' Nach den Freigaben bleibt nur der Restbetrag offen.';
  return pending + ' Nach der letzten Freigabe schließt das System den Vorgang automatisch ab. Keine erneute Zahlung veranlassen.';
});
const creditPayment = computed(() => props.supplierCredit && paymentStep.value && !boardStepActive.value);
const showPaymentDate = computed(() => !creditPayment.value && !canRecordPayment.value && (paymentStep.value && nextStepInfo.value.canExecute ||
  !props.outgoing && nextStepInfo.value.canComplete && !isGenericExecuteStep.value));
const dateError = computed(() => {
  if (!showPaymentDate.value) return '';
  const error = paymentDateError(paymentDate.value, todayBerlin.value, props);
  if (error) return error;
  return selectedDiscount.value && paymentDate.value > selectedDiscount.value.deadline
    ? 'Die Skontofrist war am Bezahldatum abgelaufen. Bitte prüfen Sie Datum und Zahlbetrag.' : '';
});
const blockedActionReason = computed(() => !(props.outgoing && corrections.value?.return_review?.pending) && !boardStepActive.value && !isLoading.value && !error.value && !props.closed && currentStep.value &&
  !nextStepInfo.value.cancelled && !nextStepInfo.value.canExecute && !nextStepInfo.value.canComplete && !canRecordPayment.value
  ? nextStepInfo.value.permissionReason : '');
const legacyProcess = computed(() => workflowSteps.value.some(step => ['PENDIG', 'SEND2CHECK', 'SEND2CHECK51', 'ASSIGNED', 'INVOICE_OK', 'INVOICE_OK_NOTIFY'].includes(step.step_id)));

const isAwaitingPaymentStep = computed(() => currentStep.value?.step_id === 'REMINDER_1_SENT');
const isFirstReminderSent = computed(() => workflowSteps.value.some(step => step.step_id === 'REMINDER_1_SENT' && step.completed));
const isSecondReminderStep = computed(() => currentStep.value?.step_id === 'REMINDER_2_SENT');
const isDunningProcedureStep = computed(() => currentStep.value?.step_id === 'DUNNING');

const isGenericExecuteStep = computed(() =>
  !boardStepActive.value && nextStepInfo.value.canExecute && !!currentStep.value &&
  !['REMINDER_1_SENT', 'REMINDER_2_SENT', 'DUNNING', 'PROCESS_CLOSED'].includes(currentStep.value.step_id)
);
const primaryButtonAction = computed(() => {
  if (creditPayment.value || currentStep.value?.step_id === 'REFUND_DELIVERY') return undefined;
  if (canRecordPayment.value) {
    return {
      label: 'Zahlung erfassen',
      handler: () => openAction('payment'),
      disabled: paymentBusy.value,
      loading: false,
    };
  }
  if (isGenericExecuteStep.value) {
    const disabled = !!props.duplicateBlocked || isExecuting.value || !nextStepInfo.value.canExecute || !!dateError.value ||
      !!(currentStep.value?.review_comment_required && !actionComment.value.trim()) ||
      !!currentStep.value?.review_checklist?.some(item => !reviewItems.value.includes(item));
    return {
      label: isExecuting.value
        ? "Wird verarbeitet..."
        : currentStep.value?.step_id === 'SENT2CUSTOMER' ? 'Rechnung versenden' :
          props.supplierCredit && currentStep.value?.step_id === 'BUDGET_APPROVAL' && nextStepInfo.value.nextStepLabel === 'Zur Zahlung freigeben' ? 'Gutschrift freigeben' : nextStepInfo.value.nextStepLabel,
      handler: handleExecuteNextStep,
      disabled,
      loading: isExecuting.value,
      tooltip:
        disabled && !nextStepInfo.value.canExecute
          ? "Sie haben keine Berechtigung, diesen Workflow-Schritt auszuführen"
          : undefined,
    };
  }
  if (!props.outgoing && nextStepInfo.value.canComplete) {
    const disabled = !!props.duplicateBlocked || isCompleting.value || !nextStepInfo.value.canComplete || !!dateError.value;
    return {
      label: isCompleting.value
        ? "Wird abgeschlossen..."
        : "Rechnung als bezahlt markieren",
      handler: handleCompleteWorkflow,
      disabled,
      loading: isCompleting.value,
      tooltip:
        disabled && !nextStepInfo.value.canComplete
          ? "Sie haben keine Berechtigung, die Rechnung als bezahlt zu markieren"
          : undefined,
    };
  }
  return undefined;
});

const secondaryButtonActions = computed(() => {
  const actions = [];
  if (nextStepInfo.value.canExecute && ['REMINDER_1_SENT', 'REMINDER_2_SENT'].includes(currentStep.value?.step_id || '')) {
    actions.push({ label: 'Zahlungserinnerung anderweitig versenden',
      description: 'Dokumente herunterladen und den tatsächlichen Versand dokumentieren',
      handler: () => { closeSecondaryActions(); manualMail.value = true; mailOpen.value = true; }, disabled: isExecuting.value, loading: false,
      iconPath: 'M5 12h14m-6-6 6 6-6 6', iconColor: 'text-blue-600', tooltip: undefined });
  }

  // Zeige "2. Erinnerung senden" immer, wenn der aktuelle Step die Aktion ist
  if (isSecondReminderStep.value && nextStepInfo.value.canExecute) {
    actions.push({
      label: isExecuting.value ? "Wird gesendet..." : "2. Erinnerung senden",
      description: "Zweite Mahnung an den Kunden schicken",
      handler: handleExecuteNextStep,
      disabled: isExecuting.value,
      loading: isExecuting.value,
      iconPath: "M13 7l5 5m0 0l-5 5m5-5H6",
      iconColor: "text-blue-600",
      tooltip: isExecuting.value ? "Aktion läuft..." : undefined,
    });
  }

  // Zeige "Mahnverfahren einleiten" immer, wenn der aktuelle Step die Aktion ist
  if (isDunningProcedureStep.value && nextStepInfo.value.canExecute) {
    actions.push({
      label: isExecuting.value ? "Wird eingeleitet..." : "Mahnverfahren dokumentieren",
      description: "Ein außerhalb der App eingeleitetes Mahnverfahren dokumentieren",
      handler: handleExecuteNextStep,
      disabled: isExecuting.value,
      loading: isExecuting.value,
      iconPath: "M9 5H7a2 2 0 00-2 2v10a2 2 0 002 2h8a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4",
      iconColor: "text-red-600",
      tooltip: isExecuting.value ? "Aktion läuft..." : undefined,
    });
  }

  // Vor der 1. Mahnung: "1. Erinnerung senden" als Option
  if (isAwaitingPaymentStep.value && nextStepInfo.value.canExecute && !isFirstReminderSent.value) {
    actions.push({
      label: isExecuting.value ? "Wird gesendet..." : "1. Erinnerung senden",
      description: "Mahnung an den Kunden schicken",
      handler: handleExecuteNextStep,
      disabled: isExecuting.value,
      loading: isExecuting.value,
      iconPath: "M13 7l5 5m0 0l-5 5m5-5H6",
      iconColor: "text-blue-600",
      tooltip: isExecuting.value ? "Aktion läuft..." : undefined,
    });
  }

  if (!nextStepInfo.value.isOutgoing && nextStepInfo.value.canDecline) {
    const disabled = isDeclining.value || !nextStepInfo.value.canDecline;
    actions.push({
      label: isDeclining.value
        ? "Wird abgebrochen..."
        : props.supplierCredit ? 'Gutschrift ablehnen' : nextStepInfo.value.declineLabel,
      description: "Workflow vorzeitig beenden",
      handler: handleDeclineWorkflow,
      disabled,
      loading: isDeclining.value,
      iconPath: "M6 18L18 6M6 6l12 12",
      iconColor: "text-red-600",
      tooltip:
        disabled && !nextStepInfo.value.canDecline
          ? "Sie haben keine Berechtigung, den Workflow abzubrechen"
          : undefined,
    });
  }

  return actions;
});

// Keep the signed step and its actions intact. Only the timeline changes while waiting for payment.
const pendingFirstReminder = computed(() => props.outgoing && !props.closed
  ? workflowSteps.value.find(step => step.step_id === 'REMINDER_1_SENT' && !step.completed) : undefined);
const firstDeliveryPending = computed(() => ['delivery','outbox'].includes(nextStepInfo.value.reminderWait || ''));
const waitingForSecond = computed(() => props.outgoing && isSecondReminderStep.value && !nextStepInfo.value.canExecute &&
  !!(nextStepInfo.value.reminderWait || canRecordPayment.value || nextStepInfo.value.canComplete || reminderPause.value || waiverPending.value));
const secondReminderNotice = computed(() => {
  if (!waitingForSecond.value) return '';
  const info = nextStepInfo.value;
  if (info.reminderWait === 'delivery') return 'Die zweite Zahlungserinnerung ist möglich, sobald der Mailserver den Versand der ersten bestätigt hat.';
  if (info.reminderWait === 'outbox') return 'Der Versand der ersten Erinnerung ist ungeklärt. Bitte zuerst den Versand im Postausgang klären.';
  if (corrections.value?.return_review?.pending) return 'Die zweite Zahlungserinnerung ist erst nach Klärung der Rückbuchung möglich.';
  if (waiverPending.value) return 'Die zweite Zahlungserinnerung ist bis zur Entscheidung über den Restbetrag gesperrt.';
  const date = info.reminderAvailableFrom || reminderPause.value;
  if (date) return 'Die zweite Zahlungserinnerung kann ab dem ' + invoiceDate(date) + ' versendet werden.';
  return info.permissionReason || 'Die zweite Zahlungserinnerung ist derzeit gesperrt.';
});
const paymentInFocus = computed(() => waitingForSecond.value || (pendingFirstReminder.value &&
  (!isAwaitingPaymentStep.value || !firstReminderInView(props.dueDate, todayBerlin.value))));
const showPayment = (step: DisplayWorkflowStep) => paymentInFocus.value &&
  step === (waitingForSecond.value ? currentStep.value : pendingFirstReminder.value);

const visibleWorkflowSteps = computed(() => {
  if (workflowSteps.value.length === 0) return [];
  if (props.closed) return workflowSteps.value.filter(step => step.completed);
  return workflowSteps.value.filter(step => {
    if (step.completed) return true;
    if (pendingFirstReminder.value && ['REMINDER_2_SENT','DUNNING'].includes(step.step_id)) return false;
    return !paymentInFocus.value || step.step_id !== 'PROCESS_CLOSED';
  });
});

type TimelineRow = { key: string; when: string; position?: number; step?: DisplayWorkflowStep; event?: CorrectionEvent; failure?: DeliveryFailure };
function instantKey(value: string) {
  const stamp = new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z');
  return Number.isNaN(stamp.getTime()) ? '' : berlinDay(stamp) + '|' + stamp.toISOString();
}
function eventKey(event: CorrectionEvent) {
  if (event.kind === 'credit') return instantKey(event.date);
  return event.recorded_at ? instantKey(event.recorded_at) : event.date + '|~';
}
const timeline = computed(() => {
  const steps: TimelineRow[] = visibleWorkflowSteps.value.map((step, index) => ({
    position: pendingFirstReminder.value || props.refund ? index + 1 : step.step_position,
    key: step.step_id + ':' + step.step_position, when: step.completed_at ? instantKey(step.completed_at) : '', step,
  }));
  const events = corrections.value?.timeline || [];
  if (!events.length && !deliveryFailures.value.length) return steps;
  const done = steps.filter(row => row.step?.completed);
  done.push(...events.map(event => ({ key: event.kind + ':' + event.id, when: eventKey(event), event })));
  done.push(...deliveryFailures.value.map(failure => ({ key:'report:' + failure.message_id, when:instantKey(failure.at), failure })));
  done.sort((a, b) => a.when < b.when ? -1 : a.when > b.when ? 1 : 0);
  return [...done, ...steps.filter(row => !row.step?.completed)];
});
const bankMethods = {direct_debit:'Lastschrift',transfer:'Überweisung',other:'Kontobelastung'};
function eventTitle(event: CorrectionEvent) {
  if (event.early_bank_method) return 'Zahlungsausgang bestätigt';
  if (event.kind === 'return') return event.return_details?.method === 'direct_debit' ? 'Rücklastschrift · Zahlung wieder offen' : 'Zahlungsrückgabe · Zahlung wieder offen';
  if (event.kind === 'undo_skonto') return 'Skonto zurückgenommen';
  if (event.kind === 'waiver_rejected') return 'Restverzicht';
  const credit = creditDocuments.value[event.id];
  if (credit?.refund_invoice_id) return credit.kind === 'storno' ? 'Vollstorno zur Rückzahlung' : 'Teilgutschrift zur Rückzahlung';
  if (event.kind === 'discount') return 'Skonto gewährt';
  if (event.kind === 'goodwill') return 'Restbetrag erlassen';
  if (event.kind === 'payment') {
    if (Number(corrections.value?.balance.discount) || Number(corrections.value?.balance.goodwill)) return 'Zahlung eingegangen';
    return Number(event.amount) < Number(corrections.value?.balance.original) ? 'Teilzahlung erfasst' : 'Zahlung erfasst';
  }
  return { credit: 'Teilstorno ausgelöst', refund: 'Rückzahlung erfasst', offset: 'Verrechnung erfasst' }[event.kind];
}
function eventStatus(event: CorrectionEvent) {
  if (event.kind === 'waiver_rejected') return 'Abgelehnt';
  const credit = creditDocuments.value[event.id];
  return credit?.refund_invoice_id ? creditStatus(credit) : 'Erfolgt';
}
function correctionStep(event: CorrectionEvent) {
  if (event.kind === 'waiver_rejected') return 'rejected';
  const credit = creditDocuments.value[event.id];
  if (credit?.refund_status === 'rejected') return 'rejected';
  return credit?.refund_invoice_id && credit.refund_status !== 'PAID' ? 'pending' : 'done';
}

const isCurrentStep = (step: WorkflowStep): boolean => {
  return !openFailure.value && !props.closed && !props.draft && !props.awaitingDelivery && step === workflowSteps.value.find(candidate => !candidate.completed);
};


const helpText = computed(() => props.refund
  ? 'Nach allen Freigaben versendet die Kasse oder die Budgetverantwortung den Korrekturbeleg. Sobald die Zustellung bestätigt ist, kann die Kasse die Rückzahlung erfassen. Sie mindert die Einnahmen der Originalrechnung.'
  : corrections.value?.bank_review
  ? 'Der Kontoauszug belegt den Zahlungsausgang. Die sachliche Prüfung und alle erforderlichen Freigaben bleiben bestehen. Nur ein offener Restbetrag ist noch zu zahlen.'
  : workflowHelp({boardName:boardName.value,outgoing:nextStepInfo.value.isOutgoing,
  directDebit:props.paymentMethod === 'direct_debit',budgetLock:!!(props.budgetControl?.rows.length || props.budgetControl?.history.length || props.budgetControl?.rejection),legacy:legacyProcess.value}));
const hasRejection = computed(() => workflowSteps.value.some(step => step.rejected || step.step_id === 'DECLINED'));
const bankStepCount = computed(() => corrections.value?.timeline?.filter(event => event.early_bank_method).length || 0);
const progressLabel = computed(() => nextStepInfo.value.cancelled ? 'Beendet' : hasRejection.value ? 'Abgelehnt' :
  props.closed && !isWorkflowCompleted.value ? 'Abgeschlossen' : `${visibleWorkflowSteps.value.filter(step => step.completed).length + bankStepCount.value} / ${visibleWorkflowSteps.value.length + bankStepCount.value}`);
const stepState = (step:DisplayWorkflowStep) => workflowStepState(step,isCurrentStep(step));
const pausedReminder = (step:DisplayWorkflowStep) => props.outgoing && !showPayment(step) && (corrections.value?.return_review?.pending || reminderPause.value)
  && ['REMINDER_1_SENT','REMINDER_2_SENT','DUNNING'].includes(step.step_id);
const pendingFirstDelivery = (step:DisplayWorkflowStep) => firstDeliveryPending.value && step.step_id === 'REMINDER_1_SENT';
const stateLabel = (step:DisplayWorkflowStep) => pendingFirstDelivery(step) ? 'Versand offen' :
  (waiverPending.value || pausedReminder(step)) && isCurrentStep(step) ? 'Pausiert' :
  showPayment(step) && !isCurrentStep(step) ? 'Ausstehend' :
  props.awaitingDelivery && step.step_id === 'SENT2CUSTOMER' ? 'Vorgemerkt' : workflowStateLabel(step,isCurrentStep(step));
const reviewingPayment = (step:DisplayWorkflowStep) => step.step_id === 'MARK_AS_PAID' && !step.completed && !!corrections.value?.bank_review;
const automaticClose = (step:DisplayWorkflowStep) => reviewingPayment(step) && !Number(corrections.value?.balance.outstanding)
  && !corrections.value?.bank_review?.independent && !isCurrentStep(step);
const stepTitle = (step:DisplayWorkflowStep) =>
  showPayment(step) ? 'Zahlungseingang bestätigen' :
  bankStepCount.value && step.completed && step.step_id === 'BUDGET_APPROVAL' ? 'Rechnung freigegeben' :
  bankStepCount.value && step.completed && step.step_id === 'LEAD_APPROVAL' ? 'Leitungsfreigabe erteilt' :
  automaticClose(step) ? 'Automatischer Abschluss nach Freigabe' :
  reviewingPayment(step) && corrections.value?.bank_review?.independent ? 'Kontoauszug durch weitere Person prüfen' :
  reviewingPayment(step) && Number(corrections.value?.balance.outstanding) ? 'Restzahlung bestätigen' :
  props.supplierCredit && step.step_id === 'BUDGET_APPROVAL' ? 'Gutschrift freigeben' :
  props.supplierCredit && ['PAID', 'MARK_AS_PAID'].includes(step.step_id) ? 'Ausgleich durch die Kasse' : workflowTitle(step,nextStepInfo.value.isOutgoing,props.paymentMethod === 'direct_debit');
const actionCopy = (step:DisplayWorkflowStep) => pausedReminder(step) || waiverPending.value || reviewingPayment(step) ? '' :
  waitingForSecond.value ? '' :
  showPayment(step) ? 'Zahlungseingang im Konto prüfen und bestätigen.' :
  corrections.value?.bank_review && step.step_id === 'LEAD_APPROVAL' ? 'Bitte die Rechnung und den erfassten Zahlungsausgang als Leitung prüfen und freigeben.' :
  props.supplierCredit && ['PAID', 'MARK_AS_PAID'].includes(step.step_id) ? '' : workflowDetail(step) && props.paymentMethod !== 'direct_debit' ? '' : workflowActionCopy(step,nextStepInfo.value.isOutgoing,props.paymentMethod === 'direct_debit');
const evidence = (step:DisplayWorkflowStep) => {
  const entries = workflowEvidence(step,props.budgetControl);
  return pendingFirstDelivery(step) || ((props.awaitingDelivery || deliveryFailures.value.length > 0) && step.step_id === 'SENT2CUSTOMER')
    ? entries.map(entry => ({ ...entry, label:'Versand beauftragt' })) : entries;
};
const blockedHint = computed(() => /^Keine der verknüpften|^Keine Berechtigung/.test(blockedActionReason.value || '')
  ? 'Sie haben hier Lesezugriff. Die zuständige Person übernimmt diesen Schritt.' : blockedActionReason.value);

const showNotification = (
  message: string,
  type: "success" | "error" | "info" = "success"
) => {
  notification.value = { show: true, message, type };
  setTimeout(() => {
    notification.value.show = false;
  }, 4000);
};

const closeSecondaryActions = () => {
  showSecondaryActions.value = false;
};

// A queued reminder advances the signed step before the mail server acknowledges it.
let deliveryPoll: ReturnType<typeof setTimeout> | undefined;
let checkingDelivery = false;
function waitingForDelivery() {
  return props.awaitingDelivery || openFailure.value?.retry_id || nextStepInfo.value.reminderWait === 'delivery';
}
async function checkDelivery(remaining = 6) {
  if (disposed || checkingDelivery || (!waitingForDelivery() && !waitingForSecond.value)) return;
  checkingDelivery = true;
  try {
    if (!activeAction.value && !mailOpen.value && !document.hidden) {
      const actions = await workflowService.checkActionRequired(props.invoiceId);
      if (disposed || activeAction.value || mailOpen.value) return;
      if (actions.invoice_version && actions.invoice_version !== props.version) {
        emit('status-changed');
        return;
      }
      const previous = nextStepInfo.value;
      nextStepInfo.value = describeNextStep(nativeSteps.value, actions);
      if (previous.reminderWait !== nextStepInfo.value.reminderWait) await loadCorrections();
    }
  } catch { /* Keep the last known state until the next check. */ }
  finally { checkingDelivery = false; }
  if (remaining > 1 && !disposed && waitingForDelivery()) {
    deliveryPoll = setTimeout(() => checkDelivery(remaining - 1), 5000);
  }
}

const loadWorkflowData = async () => {
  isLoading.value = true;
  error.value = null;

  try {
    const [steps, actionRequiredResponse] = await Promise.all([
      workflowService.getWorkflowsForInvoice(props.invoiceId),
      workflowService.checkActionRequired(props.invoiceId),
      loadCorrections(),
    ]);

    nativeSteps.value = steps.sort(
      (a, b) => (a.execution_order ?? a.step_position) - (b.execution_order ?? b.step_position)
    );

    deliveryFailures.value = actionRequiredResponse.delivery_failures || [];
    paymentMethodTarget.value = props.closed || props.outgoing ? null : actionRequiredResponse.payment_method_target ?? null;
    transferRestored.value = !!actionRequiredResponse.transfer_restored;
    discountOptions.value = actionRequiredResponse.discount_options || [];
    discountIndex.value = null;
    nextStepInfo.value = describeNextStep(steps, actionRequiredResponse);
    if (isSecondReminderStep.value && actionRequiredResponse.invoice_version && actionRequiredResponse.invoice_version > props.version) {
      emit('status-changed');
      return;
    }
    if (waitingForDelivery()) {
      clearTimeout(deliveryPoll);
      deliveryPoll = setTimeout(checkDelivery, 2500);
    }

  } catch (e) {
    error.value =
      (e as Error)?.message || "Fehler beim Laden der Workflow-Daten";
  } finally {
    isLoading.value = false;
  }
};

const handleExecuteNextStep = async () => {
  if (dateError.value) return;
  if (['SENT2CUSTOMER', 'REMINDER_1_SENT', 'REMINDER_2_SENT'].includes(workflowSteps.value.find(step => !step.completed)?.step_id || '')) { closeSecondaryActions(); manualMail.value = false; mailOpen.value = true; return; }
  isExecuting.value = true;
  closeSecondaryActions();

  try {
    const actionLabel = isAwaitingPaymentStep.value
      ? "1. Erinnerung senden"
      : nextStepInfo.value.nextStepLabel;
    await workflowService.executeNextStep(props.invoiceId, nativeSteps.value.find(step => !step.completed), actionComment.value,
      showPaymentDate.value && paymentStep.value ? paymentDate.value : undefined, selectedDiscount.value?.index,
      currentStep.value?.review_checklist?.filter(item => reviewItems.value.includes(item)));
    actionComment.value = '';
    showNotification(`${actionLabel} wurde erfolgreich ausgeführt`, "success");
    if (currentStep.value?.temporary_review_access) { await navigateTo('/startseite'); return; }
    await loadWorkflowData();
    emit("status-changed");
  } catch (e) {
    const errorMessage =
      (e as Error)?.message || "Fehler beim Ausführen des nächsten Schritts";
    if (errorMessage.includes('Dublette')) emit('status-changed');
    showNotification(errorMessage, "error");
  } finally {
    isExecuting.value = false;
  }
};

const handleCompleteWorkflow = async () => {
  if (dateError.value) return;
  isCompleting.value = true;
  closeSecondaryActions();

  try {
    await workflowService.completeWorkflow(props.invoiceId, workflowSteps.value[0]?.invoice_version, actionComment.value, showPaymentDate.value ? paymentDate.value : undefined);
    actionComment.value = '';
    showNotification(`Rechnung wurde als bezahlt markiert`, "success"); // Text angepasst
    await loadWorkflowData();
    emit("status-changed");
  } catch (e) {
    const errorMessage =
      (e as Error)?.message || "Fehler beim Abschließen des Workflows";
    if (errorMessage.includes('Dublette')) emit('status-changed');
    showNotification(errorMessage, "error");
  } finally {
    isCompleting.value = false;
  }
};

const handleDeclineWorkflow = async () => {
  isDeclining.value = true;
  closeSecondaryActions();

  try {
    await workflowService.declineWorkflow(props.invoiceId, workflowSteps.value[0]?.invoice_version, actionComment.value);
    actionComment.value = '';
    showNotification("Workflow wurde abgelehnt", "success");
    if (currentStep.value?.temporary_review_access) { await navigateTo('/startseite'); return; }
    await loadWorkflowData();
    emit("status-changed");
  } catch (e) {
    const errorMessage =
      (e as Error)?.message || "Fehler beim Ablehnen des Workflows";
    showNotification(errorMessage, "error");
  } finally {
    isDeclining.value = false;
  }
};

let stopDayObserver: (() => void) | undefined;
onMounted(() => {
  if (typeof window !== 'undefined') stopDayObserver = observeBerlinDay(day => {
    todayBerlin.value = day;
    if (waitingForSecond.value || waitingForDelivery()) void checkDelivery(1);
  });
  document.addEventListener('pointerdown', menuPointerDown, true);
  document.addEventListener('focusin', menuFocusIn);
  if (props.awaitingBudget) return;
  return loadWorkflowData();
});
onBeforeUnmount(() => {
  stopDayObserver?.();
  disposed = true;
  clearTimeout(deliveryPoll);
  clearTimeout(correctionPoll);
  document.removeEventListener('pointerdown', menuPointerDown, true);
  document.removeEventListener('focusin', menuFocusIn);
});
</script>
<style scoped>
.review-list { display:grid; gap:9px; margin-block:12px; font-size:14px; overflow-wrap:anywhere; }
.review-list summary { cursor:pointer; color:var(--accent-text); font-weight:600 }
.review-list textarea { display:block; width:100%; margin-block:10px; padding:10px; color:var(--text); background:var(--surface); border:1px solid var(--field-border); border-radius:8px }
.bank-review{display:grid;gap:8px;padding:14px;background:var(--warning-bg);color:var(--warning-text);border-radius:10px;font-size:14px}
.return-task{display:grid;gap:8px;padding-top:10px;border-top:1px solid var(--warning-line)}
.return-task button{justify-self:start}
.discount-choice { display:grid; gap:6px; border:0; padding:0; margin:14px 0; min-width:0; font-size:13px; }
.discount-choice legend { margin-bottom:6px; font-weight:600; }
.discount-choice label { display:flex; align-items:baseline; gap:9px; cursor:pointer; padding:9px 10px; background:var(--surface); border:1px solid var(--line); border-radius:8px; }
.discount-choice label:has(input:checked) { border-color:var(--accent); }
.discount-choice input { width:1em; height:1em; margin:0; flex:none; accent-color:var(--accent); }
.discount-choice small { display:block; font-size:12px; color:var(--muted); }
.discount-choice label.expired { color:var(--muted); cursor:default; }
.discount-choice p { margin:2px 0; color:var(--success-text); }
.workflow-action-notice.reminder-notice{background:var(--info-bg);color:var(--info-text);padding:10px 12px;border-radius:8px}
.delivery-issue {font-size:13px;line-height:1.55}
.delivery-reason {margin:10px 0 6px;white-space:pre-wrap}
.delivery-result {margin:12px 0 0;color:var(--success-text);font-weight:600}
.report-file {display:inline-flex;align-items:center;gap:6px;color:var(--accent-text);padding:6px 0}
.delivery-issue svg {width:15px;height:15px;flex-shrink:0}
.delivery-issue button {width:100%;height:auto;min-height:44px;margin-top:12px;white-space:normal;line-height:1.45}
.receipt {margin-top:8px}
.receipt summary {padding:8px 0;cursor:pointer;color:var(--muted)}
.receipt label {display:grid;gap:6px;font-weight:600}
.receipt textarea {width:100%;resize:vertical;font:inherit;font-weight:400;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--text)}

.draft-button,.draft-tip {display:flex;align-items:center;gap:7px;color:var(--muted);font-size:13px}
.draft-button {width:100%;justify-content:center;min-height:44px;margin-top:6px;border-radius:8px}
.draft-button:hover {background:var(--surface-hover);color:var(--text)}
.draft-button svg,.draft-tip svg {flex:none;width:16px;height:16px}
.draft-confirmation {display:grid;gap:14px;font-size:14px;line-height:1.55}
.draft-tip {align-items:flex-start;padding:12px;background:var(--surface-subtle);border-radius:8px}
.draft-tip svg {margin-top:2px}

.workflow-panel{container:invoice-workflow/inline-size;min-width:0;max-width:100%;background:var(--surface);color:var(--text);border:1px solid var(--line);border-radius:14px;overflow-wrap:anywhere;box-shadow:0 5px 18px #17223308}.workflow-header{padding:20px 22px 18px;border-bottom:1px solid var(--line)}.workflow-header p{font-size:12px;line-height:1.6;color:var(--muted);margin:0 0 6px}.workflow-header h2{font-size:22px;line-height:1.35;letter-spacing:-.35px;font-weight:600;margin:0;color:var(--heading)}.workflow-content{padding:20px 22px 0}.workflow-section-heading{display:flex;flex-wrap:wrap;align-items:center;gap:7px;margin-bottom:25px}.workflow-section-heading h3{margin:0;font-family:inherit;font-size:12px;letter-spacing:.055em;text-transform:uppercase;font-weight:600;line-height:1.5;color:var(--muted)}.workflow-progress{margin-left:auto;font-size:12px;font-variant-numeric:tabular-nums;color:var(--muted);white-space:nowrap}.workflow-steps{list-style:none;margin:0;padding:0}.workflow-step{position:relative;display:grid;grid-template-columns:23px minmax(0,1fr);gap:14px;padding-bottom:27px;min-width:0}.workflow-step:not(:last-child)::before{content:'';position:absolute;left:11px;top:26px;bottom:4px;width:1px;background:var(--line)}.workflow-step-icon{position:relative;z-index:1;display:flex;align-items:center;justify-content:center;width:23px;height:23px;flex-shrink:0;border:1px solid var(--line);border-radius:50%;background:var(--surface);color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums}.workflow-step-icon svg{width:13px;height:13px;flex-shrink:0}.workflow-step[data-state=done] .workflow-step-icon{background:var(--success-bg);border-color:transparent;color:var(--success-text)}.workflow-step[data-state=current] .workflow-step-icon{background:var(--accent);border-color:var(--accent);color:var(--on-accent)}.workflow-step[data-state=rejected] .workflow-step-icon,.workflow-step[data-state=cancelled] .workflow-step-icon{background:var(--danger-bg);border-color:var(--danger-line);color:var(--danger-text)}.workflow-step-main{padding-top:1px;min-width:0}.workflow-step[data-state=current] .workflow-step-main{padding:14px;margin:-4px -3px 0 -1px;border-radius:10px;background:var(--surface-subtle)}.workflow-step-heading{display:flex;align-items:baseline;gap:8px 12px;flex-wrap:wrap;justify-content:space-between;min-width:0}.workflow-step-heading h4{margin:0;font-family:inherit;font-size:15px;font-weight:600;line-height:1.5;letter-spacing:-.12px;color:var(--heading)}.workflow-step-status{font-size:11px;line-height:1.6;font-weight:500;white-space:nowrap;color:var(--muted)}.workflow-step[data-state=done] .workflow-step-status{color:var(--success-text)}.workflow-step[data-state=current] .workflow-step-status{color:var(--accent-text)}.workflow-step[data-state=rejected] .workflow-step-status,.workflow-step[data-state=cancelled] .workflow-step-status{color:var(--danger-text)}.workflow-responsibility{font-size:12px;line-height:1.6;color:var(--muted);margin:3px 0 0}.workflow-action-copy{font-size:12px;line-height:1.7;color:var(--muted);margin:12px 0 0}.workflow-action-notice{display:flex;align-items:flex-start;gap:7px;font-size:12px;line-height:1.7;color:var(--muted);margin:14px 0 0}.workflow-action-notice svg{width:15px;height:15px;flex-shrink:0;margin-top:3px}.budget-exception-step[data-state=current] .workflow-step-main{background:var(--danger-bg);border:1px solid var(--danger-line);border-left:3px solid var(--danger-text)}.workflow-result{display:flex;gap:8px;align-items:center;margin:0 0 22px;font-size:13px;color:var(--success-text)}.workflow-result.rejected{color:var(--danger-text)}.workflow-result svg{width:16px;height:16px;flex-shrink:0}.workflow-cancellation{padding:14px;margin-bottom:22px;background:var(--surface-subtle);border:1px solid var(--line);border-radius:8px;font-size:12px;line-height:1.7}.workflow-cancellation p{margin:6px 0}.workflow-cancellation button{margin-top:6px;font-size:12px}.workflow-empty{font-size:13px;color:var(--muted);padding-bottom:24px}.workflow-footer{display:flex;align-items:center;gap:7px;padding:15px 22px;border-top:1px solid var(--line);font-size:11px;line-height:1.6;color:var(--muted)}.workflow-footer svg{width:13px;height:13px;flex-shrink:0}.workflow-notification{position:fixed;right:20px;bottom:20px;z-index:1000;display:flex;gap:10px;align-items:flex-start;width:min(380px,calc(100vw - 40px));padding:15px;border:1px solid var(--success-line);border-radius:10px;background:var(--success-bg);color:var(--success-text);font-size:13px;line-height:1.6;box-shadow:0 5px 25px #0002}.workflow-notification.error{background:var(--danger-bg);color:var(--danger-text);border-color:var(--danger-line)}.workflow-notification>svg{width:17px;height:17px;flex-shrink:0;margin-top:2px}.workflow-notification button{margin-left:auto;border:0;background:transparent;color:inherit;padding:0;flex-shrink:0}.workflow-notification button svg{width:17px;height:17px}.workflow-content>.workflow-actions{margin:0 0 24px}
@container invoice-workflow (max-width:22rem){.workflow-header{padding:18px 17px 16px}.workflow-content{padding:18px 17px 0}.workflow-step{gap:11px}.workflow-step-heading{gap:3px 8px}.workflow-footer{padding:14px 17px}.workflow-header h2{font-size:21px}}

.workflow-step-detail{font-size:12px;line-height:1.65;margin:10px 0 0;color:var(--muted)}
.workflow-balance{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding:10px 22px;background:var(--surface-subtle);font-size:13px;font-variant-numeric:tabular-nums}

.workflow-header { position: relative; padding-inline-end: 70px; }
.workflow-header p a { color: var(--accent-text); text-decoration: underline; text-underline-offset: 3px; }
.workflow-empty.awaiting-budget { padding: 18px 22px; }
.workflow-content > .error-box { margin-bottom: 18px; }
.workflow-menu { position: absolute; inset-block-start: 14px; inset-inline-end: 16px; z-index: 5; }
.workflow-menu-trigger { display: grid; place-items: center; width: 44px; height: 44px; border: 0; background: transparent; cursor: pointer; border-radius: 8px; }
.workflow-menu-trigger:hover, .workflow-menu-trigger[aria-expanded=true] { background: var(--surface-subtle); }
.workflow-menu-trigger svg { width: 24px; height: 24px; stroke-width: 3; }
.workflow-menu-items { position: absolute; inset-inline-end: 0; min-width: max-content; padding: 4px; background: var(--surface); border: 1px solid var(--line); border-radius: 8px; box-shadow: 0 6px 18px #10182822; }
.workflow-menu-items :is(button, a) { display: flex; align-items: center; width: 100%; min-height: 44px; padding: 8px 12px; text-align: left; color: var(--text); border-radius: 5px; text-decoration: none; }
.workflow-menu-items .workflow-cancel-action { color: var(--danger-text); }
.workflow-menu-items :is(button, a):is(:hover, :focus-visible) { background: var(--surface-subtle); }
</style>
