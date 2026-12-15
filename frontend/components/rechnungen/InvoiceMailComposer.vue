<template>
  <Teleport to="body">
    <dialog ref="dialog" class="mail-dialog" :class="{ wide }" aria-labelledby="invoice-mail-title" @cancel.prevent="!busy && !loading && emit('close')">
      <form @submit.prevent="send">
        <header>
          <div>
            <h2 id="invoice-mail-title">{{ failureId ? 'Rechnung erneut versenden' : initial ? 'Rechnung versenden' : draft?.expected_step_id === 'REMINDER_1_SENT' ? 'Erste Zahlungserinnerung' : 'Zweite Zahlungserinnerung' }}</h2>
            <p class="meta">{{ invoiceNumber }}</p>
          </div>
          <button type="button" class="close" :disabled="busy || loading" aria-label="Schließen" @click="emit('close')"><AppIcon name="close" /></button>
        </header>
        <p v-if="loading" class="hint" role="status">Die Versandvorschau wird vorbereitet …</p>
        <fieldset v-if="draft" :disabled="busy">
          <div class="mail-content">
            <div class="customer">
              <span class="stamp"><AppIcon name="building" /></span>
              <div>
                <strong>{{ customerName || 'Rechnungsempfänger' }}</strong>
                <p v-if="initial && leadApproved" class="approved"><AppIcon name="checked" /> Leitungsfreigabe erteilt</p>
                <p v-if="failureId || !initial" class="meta">Die ursprüngliche Rechnung bleibt unverändert.</p>
              </div>
              <div v-if="wide && initial" class="date-pair">
                <span>{{ failureId || draft.dispatch_data?.date_mode === 'manual' ? 'Rechnungsdatum' : 'Versand am' }}<b>{{ dateLabel(draft.invoice_date) }}</b></span>
                <AppIcon name="arrow" />
                <span>Fällig am<b>{{ dateLabel(draft.due_date) }}</b></span>
              </div>
            </div>
            <div class="delivery">
              <div class="methods" role="group" aria-label="Versandweg">
                <div class="email-method">
                  <button type="button" :aria-pressed="!manual" :disabled="!canEmail(draft)" @click="manual = false"><AppIcon name="mail" />E-Mail</button>
                  <HelpHint
                    v-if="!canEmail(draft)" icon="info" hover label="Warum ist der E-Mail-Versand nicht verfügbar?"
                    :text="draft.email_unavailable_reason || 'Das Rechnungspostfach ist für den Versand nicht verfügbar.'" />
                </div>
                <button type="button" :aria-pressed="manual" @click="manual = true"><AppIcon name="letters" />Anderweitig</button>
              </div>
              <p v-if="!manual && draft.local_mailpit" class="hint">Lokaler Testversand an Mailpit. Die Nachricht verlässt die Testumgebung nicht.</p>
              <template v-if="!manual && initial">
                <label class="field" for="delivery-address">E-Mail-Adresse des Empfängers</label>
                <div class="entry" :class="{ failed:failureId && recipient.trim() === draft.recipient }">
                  <span aria-hidden="true">@</span>
                  <input
                    id="delivery-address" v-model="recipient" type="text" inputmode="email" autocomplete="off" autocapitalize="off" spellcheck="false"
                    maxlength="254" required placeholder="buchhaltung@example.org" aria-describedby="address-hint" :aria-invalid="!validRecipient(recipient)" @keydown.enter.prevent>
                </div>
                <div id="address-hint" aria-live="polite">
                  <p v-if="!recipient.trim()" class="hint"><AppIcon name="info" /><span>{{ draft.recipient ? 'Bitte geben Sie die E-Mail-Adresse für den Versand ein.' : 'Keine E-Mail-Adresse hinterlegt. Tragen Sie die Adresse ein, um die Rechnung per E-Mail zu senden.' }}</span></p>
                  <p v-else-if="!validRecipient(recipient)" class="hint"><AppIcon name="info" />Bitte geben Sie eine gültige E-Mail-Adresse ein.</p>
                  <p v-else-if="failureId && recipient.trim() === draft.recipient" class="hint"><AppIcon name="info" />Die letzte E-Mail an diese Adresse kam zurück. Bitte vor dem Versand prüfen.</p>
                  <p v-else-if="recipient.trim() !== draft.recipient" class="hint valid"><AppIcon name="checked" />Die Adresse gilt für diese Rechnung. Bestehende Freigaben bleiben erhalten.</p>
                </div>
              </template>
              <p v-else-if="!manual" class="field">An {{ draft.recipient }}</p>
              <template v-else>
                <label class="field">Versandweg
                  <span class="select-box">
                    <select v-model="method" @change="confirmed = false">
                      <option value="post">Post</option><option value="email_external">Externes E-Mail-Programm</option>
                      <option value="portal">Kundenportal</option><option value="personal">Persönlich übergeben</option><option value="other">Anderer Versandweg</option>
                    </select>
                    <AppIcon v-if="wide" name="chevron" />
                  </span>
                </label>
                <label class="field">Versandnotiz<textarea v-model="note" required maxlength="1000" rows="2" placeholder="z. B. heute per Post versandt" /></label>
              </template>
              <div v-if="initial && !wide" class="dates">
                <AppIcon name="calendar" />
                <div>{{ failureId || draft.dispatch_data?.date_mode === 'manual' ? 'Rechnungsdatum' : 'Bei Versand am' }} <b>{{ dateLabel(draft.invoice_date) }}</b> <span>fällig am <b>{{ dateLabel(draft.due_date) }}</b></span></div>
              </div>
              <RechnungenMailAttachments v-if="!manual && draft.attachment_options"
                v-model="draft.attachment_options.include_additional_file" :options="draft.attachment_options" />
              <h3>Dokumente herunterladen</h3>
              <div class="files">
                <button type="button" :aria-label="draft.document_format === 'xrechnung' ? 'PDF-Leseansicht herunterladen' : 'Rechnungs-PDF herunterladen'" @click="download('file')">
                  <AppIcon name="document" />{{ draft.document_format === 'xrechnung' ? 'Leseansicht' : 'Rechnung' }} <span>PDF</span><AppIcon name="download" />
                </button>
                <button type="button" aria-label="E-Rechnungs-XML herunterladen" @click="download('xml')"><AppIcon name="xml" />E-Rechnung <span>XML</span><AppIcon name="download" /></button>
              </div>
              <button v-if="manual && !initial" type="button" class="quiet" @click="downloadText"><AppIcon name="download" />Zahlungserinnerung als Text</button>
            </div>
            <component :is="wide ? 'section' : 'details'" class="letter">
              <summary v-if="!wide"><AppIcon name="edit" />Betreff und Nachricht<AppIcon name="chevron" /></summary>
              <label class="field">Betreff<input v-model="draft.subject" required maxlength="200" @keydown.enter.prevent></label>
              <label class="field body-field">{{ manual ? 'Text für die manuelle Weitergabe' : 'Nachricht' }}<textarea v-model="draft.body" required maxlength="10000" :rows="wide ? 10 : 8" /></label>
              <details v-if="wide" class="internal" :open="initialComment">
                <summary><AppIcon name="lock" />Interner Kommentar <span>(optional)</span><AppIcon name="chevron" /></summary>
                <ActionCommentField v-model="comment" :disabled="busy" hide-label />
              </details>
              <template v-else>
                <ActionCommentField v-model="comment" :disabled="busy" />
                <p class="meta">Der Kommentar bleibt intern.</p>
              </template>
            </component>
            <p v-if="!draft.subject.trim() || !draft.body.trim()" class="hint letter-error" role="alert">Bitte ergänzen Sie Betreff und Nachricht.</p>
          </div>
          <label v-if="manual" class="confirmation"><input v-model="confirmed" type="checkbox" required> Ich habe {{ initial ? 'die geprüfte Rechnung' : 'die Zahlungserinnerung' }} bereits an den Empfänger übermittelt.</label>
        </fieldset>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
        <footer v-if="draft">
          <button type="submit" class="primary-button" :disabled="!ready">
            <AppIcon :name="manual ? 'check' : 'send'" />{{ busy ? 'Wird verarbeitet …' : manual ? 'Versand dokumentieren' : draft.local_mailpit ? 'An Mailpit senden' : 'E-Mail versenden' }}
          </button>
          <button v-if="initial && canReturn && !busy" type="button" class="quiet" @click="emit('returnToDraft', draft.expected_invoice_version)"><AppIcon name="undo" />Zurück zum Entwurf</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
import { supportReference } from '~/utils/supportReference';
import { computed } from 'vue';
import HelpHint from '../HelpHint.vue';
import ActionCommentField from './ActionCommentField.vue';
import { canEmail, deliveryCommand, emailDelivery, validRecipient, type DeliveryDraft } from '~/utils/invoiceDispatch';

const comment = defineModel<string>('comment', { default: '' });
const initialComment = !!comment.value.trim();
const props = defineProps<{
  invoiceId: string; invoiceNumber: string; customerName?: string | null; version: number;
  failureId?: string; manual?: boolean; leadApproved?: boolean; canReturn?: boolean; stepId: string;
}>();
const emit = defineEmits<{ close: []; sent: []; returnToDraft: [version: number] }>();
const dialog = ref<HTMLDialogElement>(), draft = ref<DeliveryDraft | null>(null);
// Keep the single column on short landscape phone screens as well.
const layout = typeof window !== 'undefined' ? window.matchMedia('(min-width: 700px) and (min-height: 500px), (min-width: 960px)') : null;
const wide = ref(layout?.matches ?? false);
function updateLayout(event: MediaQueryListEvent) { wide.value = event.matches; }
const loading = ref(true), busy = ref(false), error = ref(''), manual = ref(!!props.manual), confirmed = ref(false), note = ref('');
const method = ref('post'), recipient = ref('');
const initial = computed(() => (draft.value?.expected_step_id ?? props.stepId) === 'SENT2CUSTOMER');
const ready = computed(() => {
  const d = draft.value;
  if (!d || busy.value || !d.subject.trim() || !d.body.trim()) return false;
  return manual.value ? confirmed.value && !!note.value.trim() : canEmail(d) && (!initial.value || validRecipient(recipient.value));
});
const dateLabel = (value: string | null) => value ? value.slice(0, 10).split('-').reverse().join('.') : '—';
const base = '/api/v1/workflows/invoice/' + props.invoiceId;
function message(e: unknown) {
  const detail = (e as { data?: { detail?: unknown } }).data?.detail;
  if (typeof detail === 'string') return detail + supportReference(e);
  if (Array.isArray(detail) && detail.some(issue => issue.loc?.includes('recipient_email'))) return 'Bitte prüfen Sie die E-Mail-Adresse des Empfängers.';
  return 'Der Vorgang konnte nicht abgeschlossen werden. Bitte laden Sie die Rechnung neu und prüfen Sie den Versandstatus.' + supportReference(e);
}
onMounted(async () => {
  layout?.addEventListener('change', updateLayout);
  dialog.value?.showModal();
  try {
    const current = await $fetch<DeliveryDraft>(base + '/mail-draft');
    if ((current.failure_id ?? undefined) !== props.failureId ||
        current.expected_step_id !== props.stepId || current.expected_invoice_version !== props.version) {
      error.value = 'Die Rechnung wurde inzwischen geändert. Schließen Sie die Vorschau und prüfen Sie die Rechnung erneut.';
      return;
    }
    // A repeat delivery always reuses the already issued PDF, XML and dates.
    const prepared = props.failureId ? current : await $fetch<DeliveryDraft>(base + '/prepare-delivery', { method:'POST', retry:0, body:deliveryCommand(current), timeout:145000 });
    if (prepared.expected_step_id !== current.expected_step_id || prepared.expected_step_position !== current.expected_step_position) {
      error.value = 'Der Versandschritt hat sich geändert. Bitte schließen Sie die Vorschau.';
      return;
    }
    draft.value = prepared;
    recipient.value = prepared.recipient || '';
    if (!canEmail(prepared)) manual.value = true;
  } catch (e) { error.value = message(e); }
  finally { loading.value = false; }
});
onBeforeUnmount(() => {
  layout?.removeEventListener('change', updateLayout);
  dialog.value?.close();
});
function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob), link = document.createElement('a'); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function download(kind: 'file' | 'xml') {
  if (!draft.value) return;
  try {
    const blob = await $fetch<Blob>(`/api/v1/invoices/${props.invoiceId}/${kind}`, { responseType:'blob', query:{ expected_version:draft.value.expected_invoice_version } });
    saveBlob(blob, (kind === 'file' ? draft.value.file_name : draft.value.xml_name) || `Rechnung_${props.invoiceId}.${kind === 'file' ? 'pdf' : 'xml'}`);
  } catch (e) { error.value = message(e); }
}
function downloadText() { if (draft.value) saveBlob(new Blob([draft.value.subject + '\n\n' + draft.value.body], { type:'text/plain;charset=utf-8' }), `Zahlungserinnerung_${props.invoiceId}.txt`); }
async function send() {
  const d = draft.value;
  if (!d || !ready.value) return;
  busy.value = true; error.value = '';
  try {
    const delivery = manual.value
      ? { manual_delivery:{ method:method.value, note:note.value.trim(), confirmed:confirmed.value, content:{ subject:d.subject, body:d.body } } }
      : emailDelivery(d, recipient.value);
    await $fetch(base + (props.failureId ? '/redeliver' : '/execute'), { method:'POST', retry:0,
      body:{ ...deliveryCommand(d), ...delivery, ...(props.failureId ? { failure_id:props.failureId } : {}),
      ...(comment.value.trim() ? { comment: comment.value.trim() } : {}),
    } });
    emit('sent');
  } catch(e) {
    error.value = message(e);
    if (!manual.value && (e as { statusCode?: number }).statusCode === 409) {
      // The mailbox may have been deactivated since the preview was opened.
      // Keep the text edits, never retry the send or confirm manual delivery.
      const current = await $fetch<DeliveryDraft>(base + '/mail-draft', { retry:0 }).catch(() => null);
      if (current && current.expected_invoice_version === d.expected_invoice_version &&
          current.expected_step_id === d.expected_step_id && !canEmail(current)) {
        draft.value = { ...current, subject:d.subject, body:d.body };
        manual.value = true;
        confirmed.value = false;
      }
    }
  }
  finally { busy.value = false; }
}
</script>
<style scoped>
.mail-dialog {
  width:min(436px,calc(100vw - 24px)); max-width:100%; max-height:calc(100dvh - 24px);
  margin:auto; overflow:auto; overscroll-behavior:contain; padding:24px;
  border:1px solid var(--line); border-radius:20px; box-shadow:0 12px 36px #07192820;
  color:var(--text); background:var(--surface); overflow-wrap:anywhere; font-size:14px; line-height:1.45;
}
.mail-dialog::backdrop {background:#06132199;backdrop-filter:blur(5px)}
header,.customer,.dates,.approved,.confirmation,.hint {display:flex;gap:8px;align-items:center}
header {justify-content:space-between;align-items:flex-start}
h2 {font:normal 25px/1.18 Georgia,serif;letter-spacing:-.55px;color:var(--heading);margin:0}
p {margin:0}
.meta {color:var(--muted);font-size:13px;margin-top:3px}
svg {width:17px;height:17px;flex:none}
button,summary {display:flex;justify-content:center;align-items:center;gap:8px;min-height:44px;padding:0 10px;border-radius:10px;font-size:14px;font-weight:600;cursor:pointer}
button:not(.primary-button),summary {background:transparent;color:inherit;border:0}
button:not(.primary-button):enabled:hover,summary:hover {background:var(--surface-hover)}
button:disabled {cursor:default;opacity:.6}
:is(button,summary,input,textarea,select):focus-visible {outline:2px solid var(--accent-text);outline-offset:2px}
button.close {min-width:40px;min-height:40px;border:1px solid var(--line);border-radius:50%;padding:0;color:var(--muted)}
fieldset {min-width:0;margin:0;padding:0;border:0}
.customer {gap:12px;padding:17px 0;margin-top:16px;border-top:1px solid var(--line)}
.stamp {display:grid;place-items:center;flex:none;width:44px;height:44px;border-radius:13px;background:var(--surface-subtle);color:var(--muted)}
.stamp svg {width:22px;height:22px}
.approved {color:var(--success-text);font-size:13px;gap:5px;margin-top:3px}
.approved svg {width:15px;height:15px}
.methods,.files {display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.methods {border-radius:12px;background:var(--surface-subtle);padding:4px;gap:3px}
.email-method {display:flex;justify-content:center;align-items:center}
.email-method button:enabled {width:100%;height:100%}
.methods button {color:var(--muted);font-size:13px;min-height:38px;border-radius:9px;padding:0 3px;gap:6px}
.methods button[aria-pressed=true] {color:var(--text);background:var(--surface);box-shadow:0 1px 5px #0e162024}
.field {display:grid;gap:7px;min-width:0;font-size:13px;font-weight:600;margin-top:16px}
.field input,.field select,.field textarea,.entry input {
  min-width:0;width:100%;padding:11px 12px;border:1px solid var(--field-border);border-radius:10px;
  background:var(--surface);font-size:14px;font-weight:400;line-height:1.45;resize:vertical;min-height:44px;
}
.entry {display:flex;position:relative;align-items:center;color:var(--muted);margin-top:7px}
.entry span {position:absolute;left:13px;font-size:17px}
.entry input {padding-left:39px;font-size:16px;color:var(--text);border-color:var(--success-line)}
.entry.failed input,.entry input[aria-invalid=true] {border-color:var(--warning-line)}
.hint,.confirmation {align-items:flex-start;font-size:13px;margin-top:9px;color:var(--warning-text)}
.hint svg {margin-top:1px}
.hint.valid {color:var(--success-text)}
.confirmation {margin-bottom:7px;color:var(--text)}
.confirmation input {width:18px;height:18px;flex:none;accent-color:var(--accent)}
.dates {margin-top:18px;color:var(--muted);font-size:12.5px}
.dates span {white-space:nowrap}
.dates span::before {content:'· '}
.dates b {color:var(--text);font-variant-numeric:tabular-nums}
.files {gap:8px;margin-top:11px}
.files button {padding:9px 10px;border:1px solid var(--line);font-size:12px;gap:5px;min-width:0;justify-content:flex-start}
.files button span {font-size:11px;color:var(--muted)}
.files svg:last-child {margin-left:auto;color:var(--muted);width:15px}
details {margin-top:9px}
details[open] {margin-bottom:17px}
summary {list-style:none;padding:0 3px;justify-content:flex-start;color:var(--muted);font-size:13px}
summary::-webkit-details-marker {display:none}
summary svg:last-child {margin-left:auto}
details[open] summary svg:last-child {transform:rotate(180deg)}
footer {padding-top:15px;margin-top:8px;border-top:1px solid var(--line);display:grid;gap:4px}
button.quiet {width:100%;font-size:13px;color:var(--muted)}
.primary-button:disabled {background:var(--surface-hover);color:var(--muted);opacity:1;border:1px solid var(--line)}
.error-box {margin-top:12px}
.mail-content,.delivery,.select-box {display:contents}

/* Wide dialog. The delivery controls come first in the tab order, just as on mobile. */
.mail-dialog.wide {
  --gutter:clamp(18px,calc(4vw - 12px),24px);
  width:min(970px,calc(100vw - 40px)); padding:0;
}
.wide header {padding:17px var(--gutter);align-items:center;border-bottom:1px solid var(--line)}
.wide header > div {display:flex;align-items:center;gap:4px 14px;flex-wrap:wrap}
.wide header .meta {font-variant-numeric:tabular-nums}
.wide form > :is(.hint,.error-box) {margin:16px var(--gutter)}
.wide form {display:flex;flex-direction:column;max-height:calc(100dvh - 26px)}
.wide fieldset {display:contents}
.wide .mail-content {
  min-height:0;overflow:auto;overscroll-behavior:contain;
  display:grid;grid-template-columns:minmax(0,1.42fr) minmax(280px,1fr);
  grid-template-areas:'customer customer' 'letter delivery';
}
.wide .customer {grid-area:customer;margin:0;padding:17px var(--gutter);border:0;border-bottom:1px solid var(--line)}
.wide .customer > div {min-width:0}
.wide .date-pair {
  display:flex;align-items:center;gap:14px;flex:none;margin-left:auto;
  color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums;
}
.wide .date-pair b {display:block;margin-top:3px;color:var(--text);font-size:13px;font-weight:600}
.wide .letter,.wide .delivery {display:flex;flex-direction:column;min-width:0;padding:20px var(--gutter)}
.wide .letter {grid-area:letter;gap:12px;padding-bottom:12px}
.wide .letter .field {margin:0}
.wide .body-field {flex:1;grid-template-rows:auto 1fr}
.wide .body-field textarea {field-sizing:content;min-height:218px;max-height:max(320px,50dvh)}
.wide .internal {margin:0}
.wide .internal summary {padding:0;gap:6px;min-height:38px}
.wide .internal summary span {font-weight:400}
.wide .internal .action-comment-field {margin:0 0 6px}
.wide .internal :deep(textarea) {font-size:14px}
.wide .delivery {grid-area:delivery;background:var(--surface-subtle);border-left:1px solid var(--line)}
.wide .methods {background:var(--surface-hover)}
.wide .methods button {min-height:36px}
.wide .delivery .field {margin-top:14px}
.wide .select-box {display:grid;align-items:center}
.wide .select-box select {grid-area:1/1;appearance:none;padding-right:36px}
.wide .select-box svg {grid-area:1/1;justify-self:end;margin-right:12px;pointer-events:none;color:var(--muted)}
.delivery h3 {margin:0;padding-top:15px;font-family:inherit;font-size:13px;font-weight:600}
.wide .delivery h3 {margin-top:auto}
.wide .files {grid-template-columns:1fr;margin-top:7px;gap:7px}
.wide .files button {background:var(--surface);gap:7px;padding:8px 12px;font-size:13px;min-height:40px}
.wide .files button:enabled:hover {border-color:var(--field-border);background:var(--surface)}
.wide .files svg:first-child {color:var(--accent-text)}
.wide .confirmation,.wide .letter-error {margin:0;padding:16px var(--gutter);border-top:1px solid var(--line)}
.wide .letter-error {grid-column:1/-1}
.wide .confirmation,.wide header,.wide footer {flex:none}
.wide footer {
  display:flex;flex-direction:row-reverse;align-items:center;justify-content:space-between;
  margin:0;padding:14px var(--gutter);
}
.wide footer .quiet {width:auto;padding-inline:5px}
.wide footer .primary-button {padding-inline:17px;font-size:13px}
@media (max-width:820px) {
  .wide .methods button {font-size:12px;gap:4px}
  .wide .body-field textarea {min-height:244px}
}
@media (max-height:560px) {
  .wide form {max-height:none}
  .wide .mail-content {overflow:visible}
}
@media (max-width:440px) {
  .mail-dialog {padding:18px 16px 12px}
  h2 {font-size:23px}
  .files button {padding:7px;gap:4px}
  .files svg:first-child {display:none}
}
@media (max-width:392px) {
  .dates span {display:block}
  .dates span::before {content:none}
}
@media (max-width:360px) {
  .files button {padding:6px;gap:3px;font-size:11.5px}
  .files svg:last-child {width:13px}
  .methods button {gap:4px;font-size:12px}
}
@media (max-width:342px) {
  .files button {justify-content:center}
  .files svg:last-child {display:none}
}
@media (pointer:coarse) {
  .field input,.field select,.field textarea {font-size:16px}
  .methods button {min-height:44px}
  .wide .internal :deep(textarea) {font-size:16px}
  .wide .body-field textarea {min-height:280px}
  .wide .methods button,.wide .files button,.wide .internal summary,.wide button.close {min-height:44px}
  .wide button.close {min-width:44px}
}
</style>
