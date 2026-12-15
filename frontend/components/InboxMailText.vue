<template>
  <details v-if="mail" class="mail-text surface-card">
    <summary>Begleitende E-Mail anzeigen</summary>
    <p><strong>{{ mail.subject || '(Ohne Betreff)' }}</strong></p>
    <p class="subtle">{{ mail.sender || 'Absender unbekannt' }}</p>
    <pre>{{ mail.preview_text || 'Keine lesbare Textvorschau vorhanden.' }}</pre>
  </details>
  <p v-else-if="error" class="notice" role="status">Der begleitende Mailtext konnte nicht geladen werden. <button class="secondary-button" @click="load">Erneut laden</button></p>
</template>
<script setup lang="ts">
const props = defineProps<{ documentId?: string; invoiceId?: string }>();
const emit = defineEmits<{ sender: [value: string | null] }>();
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
    if (ticket === generation) { mail.value = result; emit('sender', result?.sender || null); }
  } catch (e) {
    if (ticket === generation) error.value = ![403, 404].includes((e as { statusCode?: number }).statusCode || 0);
  }
}
onMounted(load);
watch(endpoint, load);
onBeforeUnmount(() => { generation++; });
</script>
<style scoped>
.mail-text { padding: 18px; margin: 16px 0; overflow-wrap: anywhere; }
summary { cursor: pointer; font-weight: 600; }
p { margin-top: 12px; }
pre { margin-top: 12px; white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; max-height: 28rem; overflow: auto; }
</style>
