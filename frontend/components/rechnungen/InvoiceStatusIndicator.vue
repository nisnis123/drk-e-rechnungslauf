<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';
import { invoiceStatus } from '~/utils/invoiceStatus';
import InvoiceStatusSymbol from './InvoiceStatusSymbol.vue';

const props = defineProps<{ status: string; archived?: boolean }>();
const detail = computed(() => invoiceStatus(props.status, props.archived));
const id = useId();
const trigger = ref<HTMLButtonElement | null>(null);
const tooltip = ref<HTMLElement | null>(null);
const open = ref(false);
const pinned = ref(false);
const position = ref({ left: '0px', top: '0px' });
let closeTimer: ReturnType<typeof setTimeout> | undefined;

function cancelClose() { clearTimeout(closeTimer); }
function close() {
  cancelClose();
  pinned.value = false;
  open.value = false;
  tooltip.value?.hidePopover();
}
async function show() {
  cancelClose();
  if (!tooltip.value || !trigger.value) return;
  open.value = true;
  tooltip.value.showPopover();
  await nextTick();
  if (!open.value || !tooltip.value || !trigger.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const box = tooltip.value.getBoundingClientRect();
  const left = Math.max(12, Math.min(anchor.left + (anchor.width - box.width) / 2, window.innerWidth - box.width - 12));
  const top = anchor.bottom + box.height + 8 <= window.innerHeight - 12 ? anchor.bottom + 8 : Math.max(12, anchor.top - box.height - 8);
  position.value = { left: `${left}px`, top: `${top}px` };
}
function leave() {
  cancelClose();
  closeTimer = setTimeout(() => {
    if (!pinned.value && document.activeElement !== trigger.value) close();
  }, 160);
}
function togglePinned() {
  if (pinned.value) close();
  else { pinned.value = true; void show(); }
}
function syncPopover(event: Event) {
  if ((event as ToggleEvent).newState === 'closed') { open.value = false; pinned.value = false; }
}
function removeListeners() {
  window.removeEventListener('scroll', close, true);
  window.removeEventListener('resize', close);
}
watch(open, value => {
  removeListeners();
  if (value) {
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
  }
});
watch(detail, close);
onBeforeUnmount(() => { cancelClose(); removeListeners(); });
</script>

<template>
  <span class="invoice-status">
    <button
      ref="trigger" type="button" class="status-trigger" :aria-label="'Status: ' + detail.label + '. Erklärung anzeigen.'" :aria-describedby="open ? id : undefined" :aria-expanded="open" :aria-controls="id"
      @pointerenter="event => { if (event.pointerType === 'mouse') show(); }" @pointerleave="leave" @focus="show" @blur="leave" @click.stop="togglePinned" @keydown.esc.stop.prevent="close">
      <InvoiceStatusSymbol :group="detail.group" />
    </button>
    <span :id="id" ref="tooltip" popover="auto" role="tooltip" class="status-tooltip" :style="position" @toggle="syncPopover" @pointerenter="cancelClose" @pointerleave="leave" @click.stop>
      <strong>{{ detail.label }}</strong>
      <span>{{ detail.description }}</span>
    </span>
    <span class="print-status">{{ detail.label }}</span>
  </span>
</template>

<style scoped>
.invoice-status{display:inline-flex;vertical-align:middle;flex-shrink:0}
.status-trigger{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;min-height:44px;padding:0;border:0;border-radius:50%;background:transparent;cursor:help}
.status-trigger:hover,.status-trigger[aria-expanded=true]{background:var(--surface-hover)}
.status-trigger:focus-visible{outline:2px solid var(--accent-text);outline-offset:1px}
.status-tooltip{position:fixed;inset:auto;margin:0;padding:14px 16px;width:max-content;max-width:min(290px,calc(100vw - 24px));box-sizing:border-box;border:1px solid var(--field-border);border-radius:12px;background:var(--surface);color:var(--text);box-shadow:0 8px 30px #0003;text-align:left;white-space:normal;overflow-wrap:anywhere;font-size:13px;line-height:1.5;font-weight:400}
.status-tooltip strong{display:block;margin-bottom:5px;color:var(--heading);font-weight:650}
.status-tooltip>span{display:block;color:var(--muted)}
.print-status{display:none}
@media print{.status-trigger,.status-tooltip{display:none}.print-status{display:inline;font-size:11px}}
</style>
