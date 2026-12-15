<template>
  <Teleport to="body">
    <dialog ref="dialog" class="action-dialog" :aria-labelledby="titleId" @cancel.prevent="!busy && emit('close')">
      <header><div><h2 :id="titleId">{{ title }}</h2><p v-if="invoiceNumber" class="subtle">Zur Rechnung {{ invoiceNumber }}</p></div><button type="button" class="secondary-button" aria-label="Schließen" :disabled="busy" @click="emit('close')"><AppIcon name="close" /></button></header>
      <slot />
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
defineProps<{ title: string; invoiceNumber: string; busy?: boolean }>();
const emit = defineEmits<{ close: [] }>();
const titleId = useId();
const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());
</script>
<style scoped>
.action-dialog{width:min(650px,calc(100vw - 24px));max-height:calc(100dvh - 24px);overflow:auto;border:1px solid var(--line);border-radius:16px;background:var(--surface);color:var(--text);padding:24px}.action-dialog::backdrop{background:#06132199}.action-dialog header{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:16px}.action-dialog h2{font-size:21px;margin:0}.action-dialog p{margin:4px 0 0}.action-dialog button svg{width:18px;height:18px}
@media(max-width:600px){.action-dialog{padding:16px}}
</style>
