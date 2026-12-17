<template>
  <header ref="header" class="intake-header" @keydown.esc="closePanel(true)" @focusout="leaveHeader">
    <div class="bar">
      <button v-if="state.inbox" type="button" class="tool back" :disabled="!!progress" aria-label="Zurück zum Posteingang" title="Zurück zum Posteingang" @click="emit('back')"><AppIcon name="arrow" /></button>
      <NuxtLink v-else class="tool back" to="/rechnungen/Rechnungseingang" aria-label="Zur Übersicht" title="Zur Übersicht"><AppIcon name="arrow" /></NuxtLink>
      <h1>{{ editing ? 'Eingangsbeleg bearbeiten' : 'Eingang erfassen' }}</h1>
      <button type="button" class="tool" aria-label="Hilfe zur Erfassung" title="Hilfe zur Erfassung" @click="show('help')"><AppIcon name="help" /></button>
      <div class="status" aria-live="polite">
        <span v-if="progress" class="progress" :title="progress"><AppIcon name="clock" />{{ progress }}</span>
        <RechnungenIntakeAlerts v-else ref="alerts" :state="state" @activate="activate" @opened="closePanel()">
          <button v-if="check" type="button" class="report" @click="show('validation')">
            <AppIcon :name="check.passed ? 'checked' : 'document'" />
            {{ check.plainPdf ? 'PDF manuell prüfen' : check.shortTitle }}
            <AppIcon name="chevron" />
          </button>
          <button v-if="state.draft?.dirty" type="button" class="saved" :aria-label="draftLabel" :title="draftLabel" @click="show('draft')">
            <AppIcon :name="state.draft.savingFile ? 'clock' : 'check'" />
            <span class="draft-long">{{ draftLabel }}</span>
            <span class="draft-short">{{ state.draft.savingFile ? 'Sicherung …' : state.draft.restored ? 'Fortgesetzt' : 'Gesichert' }}</span>
          </button>
        </RechnungenIntakeAlerts>
        <slot name="context" :close="closePanel" />
      </div>
      <button
        ref="more" type="button" class="tool" aria-label="Weitere Optionen" title="Weitere Optionen"
        :aria-expanded="menuOpen" :aria-controls="panelId" @click="menuOpen = !menuOpen"><AppIcon name="more" /></button>
    </div>

    <div v-if="menuOpen" :id="panelId" class="popover menu" @mousedown.left.prevent>
      <button v-if="check" type="button" @click="show('validation')"><AppIcon name="document" /> Technischer Prüfbericht</button>
      <button type="button" @click="show('help')"><AppIcon name="help" /> Erfassungsregeln und Hilfe</button>
      <button v-if="state.draft" type="button" @click="show('draft')"><AppIcon name="journal" /> {{ draftLabel }}</button>
      <button v-if="state.draft?.dirty" type="button" class="discard" :disabled="!!progress || state.draft.savingFile" @click="discard"><AppIcon name="trash" /> Entwurf verwerfen</button>
      <button v-if="state.inbox?.hasOriginal" type="button" @click="focus('original')"><AppIcon name="document" /> 1. Original ansehen</button>
      <button v-if="state.inbox?.hasOriginal" type="button" @click="focus('data')"><AppIcon name="wallet" /> 2. Angaben &amp; Budget prüfen</button>
      <button v-if="state.inbox?.hasForm" type="button" @click="focus('confirm')"><AppIcon name="checked" /> 3. Zur Freigabe erfassen</button>
    </div>

    <RechnungenInvoiceWorkflowDialog v-if="dialog" :title="titles[dialog]" invoice-number="" @close="dialog = null">
      <div class="explanation">
        <template v-if="dialog === 'help'">
          <p>Original prüfen, einem Budget zuordnen und gemeinsam zur Freigabe speichern. Zwei verschiedene Personen erteilen die Freigabe.</p>
          <p>* Pflichtfelder sind mit einem Stern markiert.<template v-if="state.version"> Es gelten die Regeln der signierten Prozessversion {{ state.version }}.</template></p>
          <p v-if="state.inbox">Prüfen Sie bei mehreren Anhängen, welche Dateien zu einem Vorgang gehören. Das Original bleibt im Posteingang. Änderungen an den Angaben werden erst beim Erfassen gespeichert.</p>
          <p v-else>PDF oder XML bis 10 MiB. Das Original wird lokal im Entwurf und erst zusammen mit der Rechnung auf dem Server gespeichert.</p>
          <p v-if="state.inbox?.structured">Die Kerndaten stammen aus dem geprüften Original. Vergleichen Sie die übernommenen Angaben vor der Freigabe.</p>
          <p>Die Dublettenprüfung läuft im Hintergrund. Offene Treffer müssen vor dem Speichern geklärt werden.</p>
        </template>
        <template v-else-if="dialog === 'draft' && state.draft">
          <p v-if="state.draft.error" class="error-box" role="alert">{{ state.draft.error }}</p>
          <p v-else-if="state.draft.restored">Der lokale Entwurf wurde wiederhergestellt.</p>
          <p>Ihre Eingaben und das Original werden automatisch in diesem Browser gesichert. Prüfen Sie beim Fortsetzen alle Angaben am Original.</p>
          <button v-if="state.draft.dirty" type="button" class="secondary-button discard" :disabled="!!progress || state.draft.savingFile" @click="discard">Entwurf verwerfen</button>
        </template>
        <template v-else-if="dialog === 'validation' && state.validation">
          <p v-if="state.pdfSuggestions">Vorschläge aus dem PDF-Text am Original prüfen.</p>
          <EInvoiceValidationReport :report="state.validation" />
        </template>
        <RechnungenDuplicateNotice
          v-else-if="dialog === 'compare' && state.duplicate" v-model="decision"
          :current="current" :report="state.duplicate.report" :documents="state.duplicate.documents" :can-ignore="state.inbox?.canIgnore"
          :can-request="state.inbox?.canRequest" initially-expanded @refresh="retry"
          @ignore="ignore" @request="reason => { dialog = null; emit('request', reason) }" />
        <template v-else-if="dialog === 'clarification' && state.inbox?.request">
          <p><strong>{{ state.inbox.request.actor }}</strong> hat um Klärung gebeten.</p>
          <p v-if="state.inbox.request.reason">{{ state.inbox.request.reason }}</p>
          <p v-if="!state.inbox.request.can_resolve">Bis zur Klärung durch das Sekretariat oder die Kasse bleibt die Erfassung gesperrt.</p>
          <button v-if="intakeMessages(state).messages.some(item => item.action === 'compare')" type="button" class="secondary-button" @click="show('compare')">Dubletten vergleichen</button>
        </template>
        <template v-else-if="dialog === 'login'">
          <p>Ihre Eingaben und das Original bleiben in diesem Tab. Nach der Anmeldung hier erneut prüfen oder speichern.</p>
          <NuxtLink class="primary-button" to="/login" target="_blank" rel="noopener">In einem neuen Tab erneut anmelden</NuxtLink>
        </template>
        <template v-else-if="dialog === 'fields'">
          <button v-for="(message, field) in state.fields" :key="field" class="field-link" type="button" @click="focus(String(field))">{{ message }}</button>
        </template>
        <p v-else-if="dialog === 'error'" class="error-box" role="alert">{{ state.error }}</p>
      </div>
    </RechnungenInvoiceWorkflowDialog>
  </header>
</template>
<script setup lang="ts">
import { validationOverview } from '~/utils/eInvoiceGuidance';
import { intakeMessages, type IntakeAction, type IntakeStatus } from '~/utils/intakeMessages';
import type { Comparison, DuplicateDecision } from '~/utils/invoiceDuplicates';

const props = defineProps<{ state: IntakeStatus; current?: Comparison; editing?: boolean; progress?: string }>();
const emit = defineEmits<{ discard: []; retry: []; rules: []; focus: [field: string]; back: []; ignore: []; request: [reason: string] }>();
const decision = defineModel<DuplicateDecision | null>({ default: null });
const header = ref<HTMLElement>();
const alerts = ref<{ showErrors: (focusTrigger?: boolean) => void }>();
const more = ref<HTMLButtonElement>();
const menuOpen = ref(false);
const panelId = useId();
const titles = {
  draft: 'Lokaler Entwurf', help: 'Erfassung und Freigabe', validation: 'Prüfbericht',
  compare: 'Dublettenprüfung', login: 'Sitzung abgelaufen', fields: 'Angaben korrigieren', error: 'Erfassung fehlgeschlagen',
  clarification: 'Klärung angefordert',
};
const dialog = ref<keyof typeof titles | null>(null);
const check = computed(() => props.state.validation && validationOverview(props.state.validation));
const draftLabel = computed(() => {
  const draft = props.state.draft;
  if (!draft) return '';
  if (draft.error) return 'Entwurf ungesichert';
  if (draft.savingFile) return 'Wird gesichert …';
  if (draft.restored) return 'Entwurf wiederhergestellt';
  return draft.dirty ? 'Lokal gespeichert' : 'Lokaler Entwurf';
});

function closePanel(restore = false) {
  if (restore && menuOpen.value) more.value?.focus({ preventScroll: true });
  menuOpen.value = false;
}
function show(name: keyof typeof titles) {
  closePanel(true);
  dialog.value = name;
}
function discard() {
  dialog.value = null;
  closePanel();
  emit('discard');
}
function retry() {
  dialog.value = null;
  closePanel();
  emit('retry');
}
async function ignore() {
  dialog.value = null;
  await nextTick();
  emit('ignore');
}
async function focus(field: string) {
  dialog.value = null;
  closePanel();
  await nextTick();
  emit('focus', field);
}
function activate(action: IntakeAction) {
  if (action === 'retry') return retry();
  if (action === 'rules') { closePanel(); emit('rules'); return; }
  if (action === 'file') return focus('file');
  if (action === 'bank') return focus('iban');
  if (action === 'budget') return focus('budget_id');
  if (action === 'attachments') return focus('attachments');
  show(action);
}
function leaveHeader(event: FocusEvent) {
  if (event.relatedTarget instanceof Node && !header.value?.contains(event.relatedTarget)) closePanel();
}
function outside(event: Event) {
  if (event.target instanceof Node && !header.value?.contains(event.target)) closePanel();
}
onMounted(() => document.addEventListener('pointerdown', outside));
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside));
watch([decision, () => props.state.duplicate?.pending], () => {
  if (dialog.value === 'compare') dialog.value = null;
});
defineExpose({
  activate,
  showErrors(focusTrigger = true) { alerts.value?.showErrors(focusTrigger); },
});
</script>
<style scoped>
.intake-header {
  position:sticky; top:8px; z-index:18; container-type:inline-size;
  background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:12px;
  box-shadow:0 2px 6px #00000006; font-size:13px;
}
.bar,.status,.tool,.bar button,.menu button { display:flex; align-items:center; }
.bar { min-height:58px; padding:6px 12px; gap:4px; }
.bar h1 { font-size:22px; font-weight:700; letter-spacing:-.03em; color:var(--heading); line-height:1.2; margin:0; }
.tool,.bar button,.menu button { border:0; background:transparent; color:inherit; border-radius:7px; cursor:pointer; }
.tool,.bar button { padding:7px 9px; gap:7px; min-height:36px; justify-content:center; font-weight:550; }
.bar .tool { min-width:36px; color:var(--muted); }
.back svg { transform:rotate(180deg); }
.bar .back:disabled { cursor:wait; }
.bar svg,.popover svg { width:17px; height:17px; flex:none; }
.tool:hover,.bar button:hover,.bar button[aria-expanded=true],.popover button:hover { background:var(--surface-hover); }
.status { gap:8px; margin-left:auto; min-width:0; }
.bar .report,.field-link { color:var(--accent-text); }
.bar .saved,.progress { color:var(--muted); font-weight:450; }
.saved svg { color:var(--success-text); }
.draft-short { display:none; }
.progress { white-space:nowrap; text-overflow:ellipsis; overflow:hidden; }
.progress svg { display:inline-block; margin-right:6px; vertical-align:middle; }
.report svg:last-child { width:14px; }
.popover {
  position:absolute; top:calc(100% + 5px); right:0; width:100%; overflow:auto; overscroll-behavior:contain;
  max-height: min(60dvh,520px); padding:4px 12px; background:var(--surface); border-radius:12px;
  border:1px solid var(--line); box-shadow:0 10px 24px #0002;
}
.menu { width:min(310px,100%); padding:6px; }
.menu button { width:100%; padding:11px 12px; gap:10px; text-align:left; }
.menu .discard,.discard { color:var(--danger-text); }
.explanation { display:grid; gap:12px; line-height:1.55; overflow-wrap:anywhere; font-size:14px; }
.explanation>* { min-width:0; }
.field-link { text-align:left; text-decoration:underline; text-underline-offset:3px; padding:8px 0; }
@container (max-width:760px) {
  .bar { flex-wrap:wrap; padding:6px 9px; }
  .bar h1 { flex:1; font-size:19px; }
  .status { order:1; flex:1 0 100%; justify-content:space-between; min-height:40px; }
  .status:empty { display:none; }
  .bar .status button { font-size:12px; padding-inline:6px; text-align:left; }
}
@container (max-width:460px) {
  .bar { gap:2px; padding-inline:6px; }
  .bar .tool { padding-inline:4px; }
  .bar h1 { font-size:17px; }
  .status { gap:2px; }
  .bar .saved .draft-long,.report svg:last-child { display:none; }
  .bar .saved .draft-short { display:inline; }
  .bar .status button { gap:4px; padding:3px; font-size:11.5px; line-height:1.4; }
}
@media(max-width:767px) {
  .intake-header { top:85px; }
  .popover { max-height:max(100px,calc(100dvh - 220px)); }
}
@media(pointer:coarse) {
  .bar button,.bar .tool { min-height:44px; min-width:44px; }
}
</style>
