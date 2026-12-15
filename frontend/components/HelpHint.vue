<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId } from 'vue';

const props = withDefaults(defineProps<{ label: string; text: string; hover?: boolean; icon?: 'help' | 'info' }>(), { hover:false, icon:'help' });
const id = useId();
const trigger = ref<HTMLButtonElement | null>(null);
const content = ref<HTMLElement | null>(null);
const open = ref(false);
const position = ref({ left: '0px', top: '0px' });
function close() { content.value?.hidePopover(); }
function showOnHover() { if (props.hover && window.matchMedia('(hover: hover)').matches) content.value?.showPopover(); }
function closeOnHover() { if (props.hover && window.matchMedia('(hover: hover)').matches) close(); }
async function syncPopover(event: Event) {
  open.value = (event as ToggleEvent).newState === 'open';
  window.removeEventListener('scroll', close, true);
  window.removeEventListener('resize', close);
  if (!open.value) return;
  await nextTick();
  if (!content.value || !trigger.value || !open.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const box = content.value.getBoundingClientRect();
  position.value = {
    left: `${Math.max(12, Math.min(anchor.left, window.innerWidth - box.width - 12))}px`,
    top: `${anchor.bottom + box.height + 8 <= window.innerHeight - 12 ? anchor.bottom + 8 : Math.max(12, anchor.top - box.height - 8)}px`,
  };
  window.addEventListener('scroll', close, true);
  window.addEventListener('resize', close);
}
onBeforeUnmount(() => {
  window.removeEventListener('scroll', close, true);
  window.removeEventListener('resize', close);
});
</script>

<template>
  <span class="help-hint" :class="{ 'hover-help': hover }" @mouseenter="showOnHover" @mouseleave="closeOnHover">
    <button
      ref="trigger" type="button" class="help-trigger" :popovertarget="id"
      :aria-label="'Erklärung: ' + label" :aria-expanded="open" :aria-controls="id" :aria-describedby="open ? id : undefined" @focus="showOnHover" @blur="hover && close()"><AppIcon :name="icon" /></button>
    <span :id="id" ref="content" popover="auto" role="tooltip" class="help-content" :style="position" @toggle="syncPopover">{{ text }}</span>
  </span>
</template>

<style scoped>
.help-hint{display:inline-flex;flex-shrink:0;vertical-align:middle}.help-trigger{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;min-height:24px;padding:2px;border:0;border-radius:50%;background:transparent;color:var(--muted);cursor:help}.help-trigger svg{width:18px;height:18px}.help-trigger:hover,.help-trigger[aria-expanded=true]{background:var(--surface-hover);color:var(--text)}.help-trigger:focus-visible{outline:2px solid var(--accent-text);outline-offset:2px}
.help-content{position:fixed;inset:auto;margin:0;width:300px;max-width:calc(100vw - 24px);box-sizing:border-box;padding:14px 16px;border:1px solid var(--field-border);border-radius:12px;background:var(--surface);color:var(--text);box-shadow:0 8px 30px #0003;text-align:left;white-space:normal;overflow-wrap:anywhere;font-size:13px;line-height:1.6;font-weight:400}
@media(pointer:coarse){.hover-help .help-trigger{width:44px;height:44px;min-height:44px}}
</style>
