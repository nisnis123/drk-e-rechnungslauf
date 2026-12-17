<template>
  <template v-if="toolbar">
    <button
      v-if="mail || error" type="button" class="mail-trigger" aria-label="Begleitende E-Mail anzeigen"
      title="Begleitende E-Mail anzeigen" aria-haspopup="dialog" @click="emit('open'); visible = true">
      <AppIcon name="mail" /><span>E-Mail</span>
    </button>
    <RechnungenInvoiceWorkflowDialog v-if="visible" title="Begleitende E-Mail" invoice-number="" @close="visible = false">
      <div v-if="mail" class="mail-content">
        <strong>{{ mail.subject || '(Ohne Betreff)' }}</strong>
        <p class="subtle">{{ mail.sender || 'Absender unbekannt' }}</p>
        <pre>{{ mail.preview_text || 'Keine lesbare Textvorschau vorhanden.' }}</pre>
      </div>
      <p v-else-if="error" role="alert">Der begleitende Mailtext konnte nicht geladen werden. <button class="secondary-button" @click="load">Erneut laden</button></p>
      <p v-else role="status">Die E-Mail wird geladen …</p>
    </RechnungenInvoiceWorkflowDialog>
  </template>
  <details v-else-if="mail" class="mail-text surface-card">
    <summary>Begleitende E-Mail anzeigen</summary>
    <p><strong>{{ mail.subject || '(Ohne Betreff)' }}</strong></p>
    <p class="subtle">{{ mail.sender || 'Absender unbekannt' }}</p>
    <pre>{{ mail.preview_text || 'Keine lesbare Textvorschau vorhanden.' }}</pre>
  </details>
  <p v-else-if="error" class="notice" role="status">Der begleitende Mailtext konnte nicht geladen werden. <button class="secondary-button" @click="load">Erneut laden</button></p>
</template>
<script setup lang="ts">
const props = defineProps<{ documentId?: string; invoiceId?: string; toolbar?: boolean }>();
const emit = defineEmits<{ sender: [value: string | null]; open: [] }>();
const visible = ref(false);
interface MailText { subject: string; sender: string | null; preview_text: string | null }
const mail = ref<MailText | null>(null);
const error = ref(false);
const endpoint = computed(() => props.documentId ? '/api/v1/inbox/documents/' + props.documentId + '/message-text'
  : '/api/v1/inbox/invoices/' + props.invoiceId + '/message-text');
let generation = 0;
async function load() {
  const ticket = ++generation;
  emit('sender', null);
  mail.value = null; error.value = false;
  try {
    const result = await $fetch<MailText | null>(endpoint.value);
    if (ticket === generation) { mail.value = result; if (!result) visible.value = false; emit('sender', result?.sender || null); }
  } catch (e) {
    if (ticket === generation) {
      error.value = ![403, 404].includes((e as { statusCode?: number }).statusCode || 0);
      if (!error.value) visible.value = false;
    }
  }
}
onMounted(load);
watch(endpoint, load);
onBeforeUnmount(() => { generation++; });
</script>
<style scoped>
.mail-text { padding: 18px; margin: 16px 0; overflow-wrap: anywhere; }
.mail-content { overflow-wrap:anywhere; line-height:1.55; }
.mail-trigger { display:inline-flex; align-items:center; justify-content:center; gap:7px; color:var(--muted); font-weight:550; padding:7px 9px; min-height:36px; border-radius:7px; cursor:pointer; flex:none; }
.mail-trigger:hover { background:var(--surface-hover); }
.mail-trigger svg { width:17px; height:17px; }
@container (max-width:460px) { .mail-trigger span { display:none; } }
@media(pointer:coarse) { .mail-trigger { min-height:44px; min-width:44px; } }
summary { cursor: pointer; font-weight: 600; }
p { margin-top: 12px; }
pre { margin-top: 12px; white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; max-height: 28rem; overflow: auto; }
</style>
