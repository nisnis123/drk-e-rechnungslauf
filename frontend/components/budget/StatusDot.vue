<script setup lang="ts">
import { budgetStatusText, budgetMeasure, type BudgetMonitoring } from '~/types/budgetMonitoring';
const boardName = useBoardName();
const props = defineProps<{ value: BudgetMonitoring }>();
const id = useId(), trigger = ref<HTMLButtonElement | null>(null), content = ref<HTMLElement | null>(null);
const open = ref(false), position = ref({ left: '0px', top: '0px' });
const icon = computed(() => ({ provisional: 'clock', carried: 'lock', red: 'lock', orange: 'arrow', yellow: 'alert', green: 'check', purple: 'minus', exempt: 'minus', unplanned: 'minus', archived: 'minus', disabled: 'minus' }[props.value.state]));
const description = computed(() => budgetStatusText(props.value) + ' · ' + budgetMeasure(props.value) +
  (props.value.state === 'carried' ? '. Für neue Vorgänge ist die Budgetfreigabe der Kasse erforderlich.' : props.value.state === 'disabled' ? '. Keine Ampelwarnungen oder zusätzlichen Sperrfreigaben; die üblichen Freigaben gelten.' : props.value.locked ? '. Weitere Ausgaben benötigen die Freigabe durch ' + boardName.value + '.' : !props.value.enabled ? '. Von der Ampelüberwachung ausgenommen; die üblichen Freigaben gelten.' : ' Belastung.'));
function close() { content.value?.hidePopover(); }
function show() { content.value?.showPopover(); }
async function sync(event: Event) {
  open.value = (event as ToggleEvent).newState === 'open';
  window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close);
  if (!open.value) return;
  await nextTick();
  if (!content.value || !trigger.value || !open.value) return;
  const anchor = trigger.value.getBoundingClientRect(), box = content.value.getBoundingClientRect();
  position.value = { left: Math.max(12, Math.min(anchor.left, window.innerWidth - box.width - 12)) + 'px',
    top: (anchor.bottom + box.height + 8 <= window.innerHeight - 12 ? anchor.bottom + 8 : Math.max(12, anchor.top - box.height - 8)) + 'px' };
  window.addEventListener('scroll', close, true); window.addEventListener('resize', close);
}
onBeforeUnmount(() => { window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close); });
</script>
<template>
  <span class="status-indicator">
    <button
      ref="trigger" type="button" class="status-dot" :data-state="value.state" :aria-label="description"
      :popovertarget="id" :aria-expanded="open" :aria-describedby="open ? id : undefined"
      @mouseenter="show" @mouseleave="close" @focus="show" @blur="close" @keydown.esc="close"><AppIcon :name="icon" /></button>
    <span :id="id" ref="content" popover="auto" role="tooltip" class="status-explanation" :style="position" @toggle="sync">{{ description }}</span>
  </span>
</template>
<style scoped>
.status-indicator{display:inline-flex;align-items:center;vertical-align:middle}.status-dot{display:inline-flex;align-items:center;justify-content:center;width:23px;height:23px;min-height:23px;padding:4px;border:0;border-radius:50%;background:var(--muted);color:var(--surface);cursor:help}.status-dot svg{width:15px;height:15px}.status-dot[data-state=red]{background:var(--danger-text);color:var(--danger-bg)}.status-dot[data-state=yellow]{background:light-dark(#e7bd38,#e8c464);color:#302400}.status-dot[data-state=orange]{background:light-dark(#ca651f,#f5a45e);color:light-dark(#fff,#321b07)}.status-dot[data-state=green]{background:var(--success-text);color:var(--success-bg)}.status-dot[data-state=purple]{background:var(--budget-purple-text);color:var(--budget-purple-bg)}.status-dot:focus-visible{outline:2px solid var(--accent-text);outline-offset:3px}.status-explanation{position:fixed;inset:auto;margin:0;width:300px;max-width:calc(100vw - 24px);padding:13px 15px;border:1px solid var(--field-border);border-radius:10px;background:var(--surface);color:var(--text);box-shadow:0 8px 24px #0003;font-size:12px;line-height:1.7;white-space:normal;text-align:left}
@media(pointer:coarse){.status-dot{width:30px;height:30px;min-height:30px}.status-indicator{min-height:44px}}
</style>
