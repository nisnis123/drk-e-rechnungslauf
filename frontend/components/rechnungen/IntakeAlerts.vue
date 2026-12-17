<template>
  <div
    v-if="messages.length" ref="root" class="intake-alerts" :class="{ 'before-save': beforeSave, above }"
    @keydown.esc.stop="close(true)" @focusout="leave">
    <button
      ref="trigger" class="counter" type="button" :data-tone="tone"
      :aria-expanded="expanded" :aria-controls="panelId" @mousedown.left.prevent @click="toggle">
      <AppIcon :name="tone === 'info' ? 'info' : 'alert'" />
      <span>{{ caption }}<span v-if="duplicateStatus" class="previous-status"> · {{ duplicateStatus }}</span></span>
      <b>{{ messages.length }}</b><AppIcon name="chevron" />
    </button>
    <div v-if="expanded" :id="panelId" class="popover messages">
      <!-- WebKit otherwise focuses the enclosing form on mousedown. The resulting
           focusout would remove the action before its click event fires. -->
      <button
        v-for="item in messages" :key="item.action" type="button" class="message" :data-tone="item.severity"
        @mousedown.left.prevent @click="activate(item.action)">
        <AppIcon :name="item.severity === 'error' ? 'close' : item.severity === 'info' ? 'info' : 'alert'" />
        <strong>{{ item.title }}</strong><span class="detail">{{ item.detail }}</span>
        <span class="link">{{ item.link }} <AppIcon name="chevron" /></span>
      </button>
    </div>
  </div>
  <slot v-else />
</template>
<script setup lang="ts">
import { hitLabels } from '~/utils/invoiceDuplicates';
import { intakeMessages, type IntakeAction, type IntakeStatus } from '~/utils/intakeMessages';

const props = defineProps<{ state: IntakeStatus; beforeSave?: boolean }>();
const emit = defineEmits<{ activate: [action: IntakeAction]; opened: [] }>();
const root = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();
const expanded = ref(false);
const above = ref(false);
const panelId = useId();
const result = computed(() => intakeMessages(props.state, props.beforeSave));
const messages = computed(() => result.value.messages);
const duplicateStatus = computed(() => {
  const duplicate = props.state.duplicate;
  const first = duplicate?.report?.matches[0] ?? duplicate?.documents[0];
  return messages.value.length === 1 && messages.value[0]?.action === 'compare' && first ? hitLabels[first.status] : undefined;
});
const tone = computed(() => messages.value.some(m => m.severity === 'error') ? 'error'
  : messages.value.some(m => m.severity === 'warning') ? 'warning' : 'info');
const caption = computed(() => {
  const first = messages.value[0];
  if (messages.value.length === 1) return first?.title;
  return result.value.locked ? 'Speichern gesperrt' : 'Prüfhinweise';
});

function close(restore = false) {
  expanded.value = false;
  if (restore) trigger.value?.focus({ preventScroll: true });
}
function showErrors(focusTrigger = true) {
  if (!messages.value.length) return;
  if (props.beforeSave && trigger.value) {
    const rect = trigger.value.getBoundingClientRect();
    const headerBottom = root.value?.closest('.workspace-page')?.querySelector('.intake-header')?.getBoundingClientRect().bottom ?? 0;
    const roomAbove = rect.top - headerBottom;
    const roomBelow = window.innerHeight - rect.bottom;
    above.value = roomAbove >= roomBelow;
    root.value?.style.setProperty('--room', Math.max(100, Math.max(roomAbove, roomBelow) - 16) + 'px');
  }
  emit('opened');
  expanded.value = true;
  if (focusTrigger) trigger.value?.focus({ preventScroll: true });
}
function toggle() {
  if (expanded.value) close();
  else showErrors();
}
function activate(action: IntakeAction) {
  close(true);
  emit('activate', action);
}
function outside(event: Event) {
  if (event.target instanceof Node && !root.value?.contains(event.target)) close();
}
function leave(event: FocusEvent) {
  if (event.relatedTarget instanceof Node && !root.value?.contains(event.relatedTarget)) close();
}
watch(expanded, (open, _, cleanup) => {
  if (!open) return;
  document.addEventListener('pointerdown', outside);
  cleanup(() => document.removeEventListener('pointerdown', outside));
});
watch(messages, items => { if (!items.length) close(); });
defineExpose({ showErrors });
</script>
<style scoped>
.intake-alerts { min-width:0; font-size:13px; }
.before-save { position:relative; container-type:inline-size; }
.counter,.message { border:0; cursor:pointer; font:inherit; color:inherit; }
.counter { display:flex; align-items:center; gap:7px; padding:7px 9px; min-height:36px; border-radius:7px; text-align:left; max-width:100%; }
.counter svg,.message svg { width:17px; height:17px; flex:none; }
[data-tone=error] { --ink:var(--danger-text); --tint:var(--danger-bg); }
[data-tone=warning] { --ink:var(--warning-text); --tint:var(--warning-bg); }
[data-tone=info] { --ink:var(--info-text); --tint:var(--info-bg); }
.counter { color:var(--ink); background:var(--tint); font-weight:650; }
.before-save .counter { width:100%; min-height:44px; padding:10px 14px; gap:9px; }
.before-save .counter > span { min-width:0; overflow-wrap:anywhere; }
.before-save .counter b { margin-left:auto; }
.counter:hover,.counter[aria-expanded=true] { background:color-mix(in srgb,var(--ink) 8%,var(--tint)); }
.counter b { display:grid; place-items:center; padding:0 4px; border-radius:10px; height:19px; min-width:19px; background:var(--ink); color:var(--tint); font-size:11px; }
.counter svg:first-child,.message>svg { border:1px solid currentColor; border-radius:50%; width:15px; height:15px; }
.counter svg:last-child { width:14px; }
.counter[aria-expanded=true] svg:last-child { transform:rotate(180deg); }
.popover {
  position:absolute; top:calc(100% + 5px); right:0; width:100%; overflow:auto; overscroll-behavior:contain;
  max-height: min(60dvh,520px); padding:4px 12px; background:var(--surface); border-radius:12px;
  border:1px solid var(--line); box-shadow:0 10px 24px #0002;
}
.before-save .popover { z-index:12; max-height:min(520px,60dvh,var(--room)); }
.before-save.above .popover { top:auto; bottom:calc(100% + 5px); }
.above .counter[aria-expanded=true] svg:last-child { transform:none; }
.message {
  background:transparent; display:grid; grid-template-columns:16px minmax(160px, .7fr) minmax(0, 1.8fr) max-content;
  gap:12px; align-items:center; padding:10px 8px; width:100%; text-align:left; line-height:1.45; overflow-wrap:anywhere; border-radius:0;
}
.message + .message { border-top:1px solid var(--line); }
.message>svg { color:var(--ink); }
.detail { color:var(--muted); }
.link { display:flex; align-items:center; gap:9px; font-weight:600; color:var(--accent-text); }
.link svg { width:14px; transform:rotate(-90deg); }
.message:hover { background:var(--surface-hover); }
@container (max-width:760px) {
  .counter { font-size:12px; padding-inline:6px; }
  .message { grid-template-columns:16px minmax(0,1fr) max-content; gap:3px 8px; }
  .detail { grid-column:2; }
  .link { grid-column:3; grid-row:1/3; }
}
@container (max-width:460px) {
  .intake-alerts:not(.before-save) .previous-status { display:none; }
  .counter { gap:4px; padding:3px; font-size:11.5px; line-height:1.4; }
  .message { grid-template-columns:16px minmax(0,1fr); }
  .link { grid-column:2; grid-row:auto; }
}
@media(max-width:767px) {
  .popover { max-height:max(100px,calc(100dvh - 220px)); }
}
@media(pointer:coarse) {
  .counter,.message { min-height:44px; min-width:44px; }
}
</style>
