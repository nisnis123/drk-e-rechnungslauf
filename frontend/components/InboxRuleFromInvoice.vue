<script setup lang="ts">
import type { InboxMetadata } from '~/utils/inboxPreview';
import { usableReference } from '~/utils/inboxRules';

const props = defineProps<{ metadata?: InboxMetadata | null; budgetId: number | null; sender?: string | null; menu?: boolean }>();
const dialog = ref<HTMLDialogElement>();
const trigger = ref<HTMLButtonElement>();
const options = ref<HTMLElement>();
const expanded = ref(false);
const open = ref(false);
const pending = ref(false);
const usable = computed(() => usableReference(props.metadata?.bestellnummer) || usableReference(props.metadata?.kundennummer));
function collapse() {
  expanded.value = false;
  trigger.value?.focus();
}
function outside(event: Event) {
  if (expanded.value && event.target instanceof Node && !options.value?.contains(event.target)) expanded.value = false;
}
onMounted(() => {
  if (!props.menu) return;
  document.addEventListener('pointerdown', outside);
  document.addEventListener('focusin', outside);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside);
  document.removeEventListener('focusin', outside);
});
function start() {
  if (expanded.value) collapse();
  open.value = true;
  dialog.value?.showModal();
}
defineExpose({ start });
</script>
<template>
  <div :class="{ 'from-invoice': !menu }">
    <div v-if="menu" ref="options" class="options" @keydown.esc.stop="collapse">
      <button ref="trigger" class="trigger" type="button" aria-label="Weitere Zuordnungsaktionen" :aria-expanded="expanded" @click="expanded = !expanded"><AppIcon name="more" /></button>
      <div v-if="expanded" class="items">
        <button type="button" @click="start">Regel aus Rechnung erstellen</button>
        <NuxtLink to="/rechnungen/zuordnungsregeln">Zuordnungsregeln verwalten</NuxtLink>
      </div>
    </div>
    <button v-else-if="usable" type="button" class="secondary-button" @click="start"><AppIcon name="workflow" />Regel aus Rechnung erstellen</button>
    <p v-else class="subtle">Für eine Zuordnungsregel fehlt auf dieser Rechnung eine nutzbare Bestellnummer (BT-13) oder Käuferreferenz (BT-10).</p>
    <dialog ref="dialog" aria-label="Regel aus Rechnung erstellen" @cancel="pending && $event.preventDefault()" @close="open = false">
      <div v-if="open && !usable" class="manual">
        <p class="subtle">Diese Rechnung enthält keine nutzbare, geprüfte Referenz. Geben Sie die Angaben für künftige E-Rechnungen manuell ein.</p>
        <button type="button" class="secondary-button" aria-label="Schließen" :disabled="pending" @click="dialog?.close()"><AppIcon name="close" /></button>
      </div>
      <InboxRuleEditor
        v-if="open" from-invoice :source="usable && metadata ? metadata : undefined" :initial-budget="budgetId" :sender="sender"
        @pending="pending = $event" @close="dialog?.close()" />
    </dialog>
  </div>
</template>
<style scoped>
.from-invoice { margin-top:14px; }
.options { position:relative; margin:-8px -8px -8px 0; }
.trigger { display:grid; place-items:center; width:44px; height:44px; border-radius:8px; }
.trigger svg { width:24px; height:24px; stroke-width:3; }
.items { position:absolute; right:0; z-index:5; width:min(248px, 76vw); padding:4px; background:var(--surface); border:1px solid var(--line); border-radius:8px; box-shadow:0 6px 18px #10182822; }
.items :is(button,a) { display:flex; align-items:center; min-height:44px; padding:8px 12px; text-align:left; color:var(--text); border-radius:5px; width:100%; text-decoration:none; font-size:14px; }
.trigger:is(:hover,[aria-expanded=true]),.items :is(button,a):is(:hover,:focus-visible) { background:var(--surface-subtle); }
.manual { display:flex; gap:12px; align-items:center; margin-bottom:18px; }
dialog { padding:clamp(16px,3vw,26px); width:min(708px,calc(100vw - 24px)); max-height:90dvh; margin:auto; border:1px solid var(--line); border-radius:15px; }
dialog::backdrop { background:#17202eaa; }
</style>
