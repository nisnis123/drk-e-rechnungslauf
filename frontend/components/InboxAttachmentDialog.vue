<template>
  <dialog
    ref="dialog" class="folder-dialog" :class="{ 'is-dragging': dragging }" aria-labelledby="folder-title" @cancel.prevent="dismiss(true)"
    @pointermove="track" @pointerup="drop" @pointercancel="endDrag" @lostpointercapture="endDrag">
    <header class="dialog-top">
      <span class="mail-icon"><AppIcon name="mail" /></span>
      <div>
        <h2 id="folder-title">{{ preview ? 'Dateivorschau' : 'Vorgänge zusammenstellen' }}</h2>
        <p>{{ sender || 'Posteingang' }} · {{ view.total }} Anhänge</p>
      </div>
      <button type="button" class="plain" :aria-label="preview ? 'Vorschau schließen' : 'Schließen'" :disabled="busy" @click="dismiss"><AppIcon name="close" /></button>
    </header>
    <template v-if="preview">
      <div class="content">
        <button ref="back" type="button" class="secondary-button" @click="dismiss"><AppIcon name="undo" />Zurück zu den Mappen</button>
        <slot name="preview" :file="preview">
          <InboxAttachmentPreview :key="preview.id" :file="preview" />
        </slot>
      </div>
    </template>
    <template v-else>
      <div ref="list" class="content">
        <p class="intro">Jede Mappe ist ein eigener Vorgang. Ziehen Sie PDFs in die passende Mappe oder wählen Sie „Verschieben“.</p>
        <section
          v-for="group in view.groups" :key="group.id" class="folder"
          :class="{ unassigned: !group.main, over: over === group.id, accepts: accepts(group.id) }"
          :data-folder="group.id">
          <div class="folder-title">
            <AppIcon :name="group.main ? 'folder' : 'inbox'" />
            <h3>{{ group.main ? folderLabel(group.main) : 'Noch offen' }}</h3>
            <span v-if="group.main && group.main.metadata?.gesamtbetrag_brutto != null" class="amount">
              {{ invoiceMoney(String(group.main.metadata.gesamtbetrag_brutto), String(group.main.metadata.waehrung || 'EUR')) }}
            </span>
            <span v-else>{{ group.items.length }} {{ group.items.length === 1 ? 'Datei' : 'Dateien' }}</span>
          </div>
          <article
            v-for="file in group.items" :key="file.id" class="file"
            :class="{ nested: file.related_to || (group.main && group.id !== file.id), dragging: dragging === file.id,
                      over: !group.main && over === file.id, accepts: !group.main && accepts(file.id) }"
            :data-folder="!group.main && dragging !== file.id ? file.id : undefined">
            <div class="file-info" :class="{ movable: movable(file) }" @pointerdown="startDrag($event, file)">
              <span class="sheet" aria-hidden="true">{{ file.media_type === 'application/pdf' ? 'PDF' : 'XML' }}</span>
              <div class="file-name">
                <strong>{{ file.filename }}</strong>
                <span>{{ description(file, group.id) }}</span>
              </div>
              <AppIcon v-if="movable(file)" class="grip" name="grip" />
            </div>
            <div class="actions">
              <button type="button" class="plain" :disabled="busy" :aria-label="'Vorschau von ' + file.filename" @click="showFile(file, $event)">
                <AppIcon name="eye" />
              </button>
              <button
                v-if="movable(file)" type="button" class="secondary-button" :data-file="file.id"
                :aria-expanded="moving === file.id" :aria-controls="moving === file.id ? 'choices-' + file.id : undefined"
                :disabled="busy" @click="moving = moving === file.id ? '' : file.id">
                <AppIcon name="swap" />{{ moving === file.id ? 'Schließen' : group.main ? 'Verschieben' : 'Zuordnen' }}
              </button>
            </div>
            <p v-if="file.assignment_warning" class="warning">{{ file.assignment_warning }}</p>
            <label v-if="group.main && budgetChanges[file.id]" class="warning confirm-change">
              <input v-model="confirmed" type="checkbox" :value="file.id" :disabled="busy">
              <span v-if="group.main.budget_id">Ich bestätige den Wechsel von Budget B{{ file.budget_id }} zu B{{ group.main.budget_id }}.</span>
              <span v-else>Ich bestätige, dass die Zuordnung zu B{{ file.budget_id }} entfällt. Diese Mappe hat noch kein Budget.</span>
            </label>
            <p v-if="pdfaOnly(file.validation_report)" class="pdf-info">
              <AppIcon name="info" /> Die Rechnungs-XML ist gültig. Das PDF erfüllt die PDF/A-Vorgaben nicht.
            </p>
            <p v-else-if="file.kind === 'uncertain'" class="warning">
              <template v-if="file.can_retry">Technische Prüfung fehlgeschlagen. Prüfen Sie die Datei erneut, bevor Sie sie als Anlage verwenden.</template>
              <template v-else-if="file.validation_report?.xml_valid && file.validation_report.pdfa_valid === false">Die Rechnungs-XML ist gültig. Das PDF erfüllt die PDF/A-Vorgaben nicht. Bitte Rechnung prüfen.</template>
              <template v-else>Rechnungsdaten bitte prüfen. Diese Datei bleibt ein eigener Vorgang.</template>
            </p>
            <div v-if="file.can_retry" class="choices">
              <button type="button" class="secondary-button" :disabled="busy" @click="emit('retry', file.id, file.version)">Erneut prüfen</button>
              <button type="button" class="secondary-button" :disabled="busy" :aria-pressed="plan[file.id] === file.id" @click="move(file.id, file.id)">
                <AppIcon v-if="plan[file.id] === file.id" name="check" />Eigener Vorgang
              </button>
            </div>
            <div v-if="moving === file.id" :id="'choices-' + file.id" class="choices" role="group" :aria-label="'Ziel für ' + file.filename">
              <button
                v-for="target in destinations(files, plan, file.id)" :key="target.id" type="button" class="secondary-button"
                :aria-pressed="plan[file.id] === target.id" :disabled="busy" @click="move(file.id, target.id)">
                <AppIcon v-if="plan[file.id] === target.id" name="check" />Anlage zu {{ folderLabel(target) }}
              </button>
              <button type="button" class="secondary-button" :aria-pressed="plan[file.id] === file.id" :disabled="busy" @click="move(file.id, file.id)">
                <AppIcon v-if="plan[file.id] === file.id" name="check" />Eigener Vorgang
              </button>
            </div>
          </article>
        </section>
      </div>
      <div
        v-if="files.pending.some(movable)" class="separate" data-separate
        :class="{ over: !!dragging && over === dragging, accepts: accepts(dragging) }">
        <AppIcon name="plus" />Für einen eigenen Vorgang PDF hier ablegen
      </div>
      <div v-if="dragging" aria-hidden="true" class="drag-label" :style="{ left: pointer.x + 'px', top: pointer.y + 'px' }">
        {{ files.pending.find(item => item.id === dragging)?.filename }}
      </div>
      <div v-if="error" role="alert" class="error-box">{{ error }} <button type="button" class="secondary-button" :disabled="busy" @click="emit('close')">Zurück zum Posteingang</button></div>
      <footer>
        <div class="summary" :class="{ pending: view.remaining || needsConfirmation }" role="status">
          <AppIcon :name="view.remaining || needsConfirmation ? 'info' : 'checked'" />
          <span v-if="busy">{{ progress }}</span>
          <span v-else-if="view.remaining">{{ view.remaining }} {{ view.remaining === 1 ? 'Zuordnung offen' : 'Zuordnungen offen' }}</span>
          <span v-else-if="needsConfirmation">Budgetänderung bei der Anlage bestätigen</span>
          <span v-else>{{ view.count }} {{ view.count === 1 ? 'Vorgang' : 'Vorgänge' }} · {{ view.attachments }} {{ view.attachments === 1 ? 'Anlage' : 'Anlagen' }}</span>
        </div>
        <button type="button" class="plain" :disabled="busy" @click="dismiss">Später</button>
        <button type="button" class="primary-button" :disabled="busy || !!view.remaining || needsConfirmation" @click="submit">Übernehmen<AppIcon name="arrow" /></button>
      </footer>
    </template>
  </dialog>
</template>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { pdfaOnly } from '~/utils/eInvoiceGuidance';
import { originalLabel, type BundleOriginal } from '~/types/inboxBundle';
import { destinations, folderLabel, folders, initialPlan, moveFile, type AttachmentFiles, type AttachmentPlan } from '~/utils/inboxFolders';
import { invoiceMoney } from '~/utils/invoiceDisplay';

const props = defineProps<{ files: AttachmentFiles; sender?: string | null; busy?: boolean; progress?: string; error?: string }>();
const emit = defineEmits<{ close: []; resolve: [plan: AttachmentPlan, budgetChanges?: AttachmentPlan]; retry: [id: string, version: number] }>();
const dialog = ref<HTMLDialogElement>();
const list = ref<HTMLElement>();
const preview = ref<BundleOriginal>();
const back = ref<HTMLButtonElement>();
const moving = ref('');
const dragging = ref('');
const over = ref<string | null>(null);
const plan = ref(initialPlan(props.files));
const view = computed(() => folders(props.files, plan.value));
const confirmed = ref<string[]>([]);
const budgetChanges = computed(() => {
  const changes: AttachmentPlan = {};
  for (const file of props.files.pending) {
    const target = props.files.targets.find(t => t.id === plan.value[file.id]);
    if (target && file.budget_id && file.budget_id !== target.budget_id) changes[file.id] = target.id;
  }
  return changes;
});
const needsConfirmation = computed(() => Object.keys(budgetChanges.value).some(id => !confirmed.value.includes(id)));
const manual = new Set<string>();
let previewTrigger: HTMLButtonElement | undefined;

watch(() => props.files, files => {
  // A recheck can create a new source or merge two originals. Preserve explicit
  // choices only where the new set of files still permits the same assignment.
  let next = initialPlan(files);
  for (const id of manual) {
    const target = plan.value[id];
    if (target && id === target) next = moveFile(files, next, id, id);
  }
  for (const id of manual) {
    const target = plan.value[id];
    if (target && target !== id) next = moveFile(files, next, id, target);
  }
  plan.value = next;
  confirmed.value = [];
  moving.value = '';
  endDrag();
});
function movable(file: BundleOriginal) {
  return !props.busy && file.kind === 'pdf' && !file.can_retry && Object.hasOwn(plan.value, file.id);
}
function description(file: BundleOriginal, group: string) {
  if (file.role === 'alternative') return 'Gleiche Rechnung · weitere Quelle';
  if (file.role === 'supporting') return 'Anlage';
  if (!group) return 'Zuordnung offen';
  if (file.id !== group) return 'Anlage';
  if (file.kind === 'pdf') return 'Hauptdokument';
  return originalLabel(file.kind, file.validation_report);
}
function showFile(file: BundleOriginal, event: Event) {
  previewTrigger = event.currentTarget as HTMLButtonElement;
  preview.value = file;
  nextTick(() => back.value?.focus());
}
function dismiss(escape: boolean | MouseEvent = false) {
  if (props.busy) return;
  if (dragging.value) endDrag();
  else if (preview.value) {
    preview.value = undefined;
    nextTick(() => previewTrigger?.focus());
  } else if (escape === true && moving.value) {
    focusMove(moving.value);
    moving.value = '';
  } else emit('close');
}
function focusMove(id: string) {
  nextTick(() => Array.from(dialog.value?.querySelectorAll<HTMLButtonElement>('[data-file]') || [])
    .find(button => button.dataset.file === id)?.focus());
}
function move(id: string, target: string) {
  if (props.busy) return;
  const next = moveFile(props.files, plan.value, id, target);
  for (const key of Object.keys(next)) if (next[key] !== plan.value[key]) manual.add(key);
  manual.add(id);
  confirmed.value = confirmed.value.filter(key => next[key] === plan.value[key]);
  plan.value = next;
  moving.value = '';
  focusMove(id);
}
const pointer = ref({ x: 0, y: 0 });
let press: { pointerId: number; file: string; x: number; y: number } | undefined;
let frame = 0;
function startDrag(event: PointerEvent, file: BundleOriginal) {
  if (press || !event.isPrimary || event.button !== 0 || !movable(file)) return;
  if (event.pointerType === 'touch' && !(event.target as Element).closest('.grip')) return;
  // WebKit can start a text selection in adjacent rows before the drag threshold.
  event.preventDefault();
  dialog.value?.setPointerCapture(event.pointerId);
  press = { pointerId: event.pointerId, file: file.id, x: event.clientX, y: event.clientY };
}
function accepts(target: string) {
  const id = dragging.value;
  return !!id && !props.busy && !!target && target !== plan.value[id] &&
    (target === id || destinations(props.files, plan.value, id).some(t => t.id === target));
}
function hit(x: number, y: number) {
  const owner = dialog.value;
  const zone = owner?.ownerDocument.elementFromPoint(x, y)?.closest<HTMLElement>('[data-folder],[data-separate]');
  if (!zone || !owner?.contains(zone)) return null;
  const target = zone.dataset.folder ?? dragging.value;
  return accepts(target) ? target : null;
}
function scrollList() {
  frame = 0;
  if (!list.value || !dragging.value) return;
  const { top, bottom, left, right } = list.value.getBoundingClientRect();
  const { x, y } = pointer.value;
  if (x < left || x > right || y < top || y > bottom) return;
  const step = y < top + 42 ? -9 : y > bottom - 42 ? 9 : 0;
  const previous = list.value.scrollTop;
  if (step) list.value.scrollTop += step;
  if (previous !== list.value.scrollTop) {
    over.value = hit(x, y);
    frame = requestAnimationFrame(scrollList);
  }
}
function track(event: PointerEvent) {
  if (!press || event.pointerId !== press.pointerId) return;
  const { clientX: x, clientY: y } = event;
  if (!dragging.value && Math.hypot(x - press.x, y - press.y) < 5) return;
  dragging.value = press.file;
  pointer.value = { x, y };
  over.value = hit(x, y);
  if (!frame) frame = requestAnimationFrame(scrollList);
}
function drop(event: PointerEvent) {
  if (!press || event.pointerId !== press.pointerId) return;
  const target = dragging.value && hit(event.clientX, event.clientY);
  if (target) move(dragging.value, target);
  endDrag();
}
function endDrag() {
  if (frame) cancelAnimationFrame(frame);
  frame = 0;
  press = undefined;
  dragging.value = '';
  over.value = null;
}
function submit() {
  if (props.busy || view.value.remaining || needsConfirmation.value) return;
  if (Object.keys(budgetChanges.value).length) emit('resolve', { ...plan.value }, budgetChanges.value);
  else emit('resolve', { ...plan.value });
}
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => { endDrag(); dialog.value?.close(); });
</script>
<style scoped>
.folder-dialog {
  --pad:24px;
  width:min(704px,calc(100vw - 24px)); max-width:none; max-height:calc(100dvh - 32px);
  margin:auto; padding:0; border:1px solid var(--line); border-radius:17px;
  box-shadow:0 20px 70px #06132138; color:var(--text); font-size:14px; line-height:1.45;
  overflow-wrap:anywhere; overscroll-behavior:contain;
}
.folder-dialog[open] { display:flex; flex-direction:column; }
.folder-dialog::backdrop { background:#09132488; }
.folder-dialog :is(h2,h3,p) { margin:0; }
.dialog-top, footer, .folder-title, .file-info, .actions, .summary, .separate, .choices, .plain {
  display:flex; align-items:center; gap:10px; min-width:0;
}
.folder-dialog svg { width:18px; height:18px; flex:none; }
.dialog-top { padding:20px var(--pad) 17px; gap:13px; border-bottom:1px solid var(--line); }
.dialog-top > div { flex:1; min-width:0; }
.mail-icon { display:grid; place-items:center; flex:none; width:42px; height:42px; background:var(--accent-soft); color:var(--accent-text); border-radius:12px; }
.mail-icon svg { width:22px; height:22px; }
h2 { color:var(--heading); font-size:21px; line-height:1.35; letter-spacing:-.02em; }
.dialog-top p, .intro, .summary, .separate { color:var(--muted); font-size:13px; }
.dialog-top p { margin-top:4px; }
.plain { border:none; background:transparent; color:var(--muted); border-radius:8px; padding:8px; min-width:36px; min-height:36px; justify-content:center; font-size:13px; font-weight:600; }
.plain:hover { color:var(--heading); background:var(--surface-hover); }
.content { overflow:auto; min-height:100px; padding:18px var(--pad); overscroll-behavior:contain; }
.content > * + * { margin-top:14px; }
.folder { border:1px solid var(--line); border-radius:12px; }
.folder-title { padding:11px 15px; border-radius:11px 11px 0 0; background:var(--surface-subtle); border-bottom:1px solid var(--line); }
.folder-title h3 { font:inherit; font-weight:650; flex:1; color:var(--heading); }
.folder-title svg { color:var(--accent-text); }
.folder-title span { font-size:13px; color:var(--muted); font-variant-numeric:tabular-nums; }
.unassigned .folder-title { background:var(--warning-bg); }
.unassigned .folder-title :is(h3,svg,span), .pending { color:var(--warning-text); }
.file {
  --sheet:32px; --gap:11px;
  position:relative; margin:0 15px; padding:12px 0;
  display:grid; grid-template-columns:var(--sheet) minmax(0,1fr) auto; gap:10px var(--gap); align-items:center;
  scroll-margin-block:14px;
}
.file + .file { border-top:1px solid var(--line); }
.file.nested { margin-left:47px; }
.file.nested::before { content:''; position:absolute; left:-24px; top:0; height:30px; width:15px; border:solid var(--line); border-width:0 0 2px 2px; border-radius:0 0 0 7px; }
.file-info { grid-column:1 / 3; gap:var(--gap); }
.file-info.movable { cursor:grab; }
.file-info.movable, .folder-dialog.is-dragging { -webkit-user-select:none; user-select:none; }
.file-info.movable:active { cursor:grabbing; }
.file-info .grip { stroke-width:3.2px; color:var(--muted); touch-action:none; }
.drag-label {
  pointer-events:none; position:fixed; z-index:1; transform:translate(-50%,calc(-100% - 14px));
  background:var(--surface); color:var(--heading); padding:8px 12px; border:1px solid var(--accent-line);
  border-radius:8px; max-width:55vw; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
  box-shadow:0 6px 20px #06132138; font-weight:600; font-size:13px;
}
.sheet { flex:none; position:relative; width:var(--sheet); height:39px; border:1px solid var(--field-border); border-radius:5px; background:var(--surface); color:var(--accent-text); display:grid; place-items:end center; font-size:10px; font-weight:750; padding-bottom:3px; }
.sheet::before { content:''; position:absolute; inset:8px 6px auto; height:7px; border-block:1.5px solid var(--line); }
.file-name { flex:1; min-width:0; }
.file-name strong { font-weight:650; color:var(--heading); }
.file-name span { display:block; font-size:12px; color:var(--muted); margin-top:3px; }
.actions { gap:6px; justify-self:end; }
.pdf-info { display:flex; gap:6px; align-items:center; grid-column:2 / -1; color:var(--info-text); font-size:12.5px; }
.pdf-info svg { flex:none; width:16px; height:16px; }
.choices,.warning { grid-column:2 / -1; }
.warning { color:var(--warning-text); font-size:12.5px; }
.confirm-change { display:flex; align-items:flex-start; gap:8px; cursor:pointer; font-weight:600; }
.confirm-change input { flex:none; margin-top:2px; }
.choices { flex-wrap:wrap; gap:8px; }
.file .secondary-button { min-height:36px; padding:7px 10px; gap:6px; font-size:12.5px; max-width:100%; overflow-wrap:anywhere; }
.choices button[aria-pressed=true] { color:var(--accent-text); border-color:var(--accent-line); background:var(--accent-soft); }
.separate { border:1px dashed var(--field-border); border-radius:10px; padding:12px; margin:0 var(--pad) 16px; justify-content:center; }
.dragging { opacity:.5; }
.accepts { outline:1px dashed var(--accent-line); outline-offset:2px; border-radius:9px; }
.over { outline:2px solid var(--accent); background:var(--accent-soft); }
.primary-button:disabled { opacity:.55; }
.folder.over .folder-title { background:var(--accent-soft); }
.error-box { margin:0 var(--pad) 12px; }
footer { border-top:1px solid var(--line); padding:15px var(--pad); flex-wrap:wrap; }
.summary { flex:1; gap:7px; font-weight:500; }
.summary svg { color:var(--success-text); }
.pending svg { color:inherit; }
footer .primary-button { font-size:13px; }
@media(max-width:600px) {
  .folder-dialog { --pad:14px; max-height:calc(100dvh - 16px); }
  .dialog-top { padding-block:14px; gap:6px; }
  h2 { font-size:18px; }
  .mail-icon { display:none; }
  .folder-title { padding:10px; }
  .file { margin-inline:10px; --gap:8px; --sheet:28px; gap:7px var(--gap); }
  .file.nested { margin-left:26px; }
  .file.nested::before { left:-14px; width:9px; }
  .file-info { grid-column:1/-1; }
  .actions { grid-column:2/-1; justify-self:start; flex-wrap:wrap; }
  .summary { flex-basis:100%; }
  footer { justify-content:space-between; padding-block:11px; }
  .separate { margin-bottom:10px; padding:9px; font-size:12px; }
}
@media(pointer:coarse) {
  .file .secondary-button,.plain { min-height:44px; min-width:44px; }
  .file-info .grip { width:44px; height:44px; padding:10px; }
}
</style>
