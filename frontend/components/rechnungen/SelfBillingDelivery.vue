<script setup lang="ts">
import { invoiceDate } from '~/utils/invoiceDisplay';
import { documentError } from '~/services/outgoingDocument';

const props = defineProps<{ invoiceId: string; version: number; invoiceNumber: string; pdfName?: string; xmlName?: string; embedded?: boolean }>();
const emit = defineEmits<{ changed: [] }>();
type Delivery = {
  version: number; mail?: { subject: string; body: string } | null;
  agreement_date: string | null; agreement_reference: string | null; can_deliver: boolean; can_email: boolean;
  reason: string; recipient: string | null; delivery_at: string | null;
  method: 'manual' | 'email' | null; evidence: string | null; mail_state: string | null;
  document_label?: string;
  attachment_options: import('~/utils/invoiceDispatch').AttachmentOptions;
};
const api = useApi();
const endpoint = computed(() => `/api/v1/self-billing/invoices/${props.invoiceId}/delivery`);
const delivery = ref<Delivery>();
const evidence = ref('');
const busy = ref(false);
const error = ref('');
const preview = ref<'read' | 'send'>();
const documentLabel = computed(() => delivery.value?.document_label || 'Gutschrift');
const fileBase = computed(() => `/api/v1/invoices/${props.invoiceId}`);

let poll: ReturnType<typeof setTimeout> | undefined;
let disposed = false;
onBeforeUnmount(() => { disposed = true; clearTimeout(poll); });

async function load() {
  clearTimeout(poll);
  busy.value = true; error.value = '';
  try {
    const updated = await api.get<Delivery>(endpoint.value);
    if (disposed) return;
    if (updated.version !== props.version) { emit('changed'); return; }
    if (['queued', 'sending'].includes(updated.mail_state || '')) poll = setTimeout(load, 6000);
    delivery.value = updated;
  } catch (issue) { error.value = documentError(issue); }
  finally { busy.value = false; }
}
async function confirm(method: 'manual' | 'email') {
  busy.value = true; error.value = '';
  try {
    await api.post(endpoint.value, { version: props.version, method,
      ...(method === 'manual' ? { evidence: evidence.value } : {
        include_additional_file: delivery.value?.attachment_options.include_additional_file,
      }),
    });
    preview.value = undefined;
    emit('changed');
  } catch (issue) { error.value = documentError(issue); }
  finally { busy.value = false; }
}
onMounted(load);
</script>

<template>
  <section class="delivery" :class="{ 'surface-card': !embedded, embedded }" aria-label="Zustellung">
    <h2 v-if="!embedded">Zustellung</h2>
    <p v-if="error && !preview" class="error-box" role="alert">{{ error }}</p>
    <button v-if="pdfName" class="secondary-button" type="button" @click="preview = 'read'">PDF ansehen</button>
    <button v-if="!delivery && error" class="secondary-button" :disabled="busy" @click="load">Erneut laden</button>
    <p v-else-if="!delivery" class="subtle" role="status">Zustellung wird geladen …</p>
    <template v-if="delivery">
      <p v-if="delivery.agreement_date && delivery.agreement_reference" class="subtle">Vereinbart am {{ invoiceDate(delivery.agreement_date) }} · {{ delivery.agreement_reference }}</p>
      <template v-if="delivery.delivery_at">
        <p><strong>{{ delivery.method === 'email' ? 'Versand bestätigt' : 'Zustellung dokumentiert' }} am {{ invoiceDate(delivery.delivery_at) }}</strong></p>
        <p v-if="delivery.evidence">{{ delivery.evidence }}</p>
      </template>
      <template v-else-if="delivery.mail_state">
        <p v-if="['queued', 'sending'].includes(delivery.mail_state)">E-Mail-Versand läuft.</p>
        <p v-else>Versandstatus bitte im Postausgang prüfen.</p>
        <button class="secondary-button" :disabled="busy" @click="load">Versandstatus aktualisieren</button>
      </template>
      <template v-else-if="delivery.can_deliver">
        <p v-if="delivery.can_email">Empfänger · {{ delivery.recipient }}</p>
        <p v-else class="notice">{{ delivery.recipient ? 'Für den E-Mail-Versand fehlt ein aktives Postfach.' : 'Für den E-Mail-Versand fehlt eine Empfängeradresse.' }} Bitte den Beleg extern zustellen und die Zustellung dokumentieren.</p>
        <button v-if="delivery.can_email" type="button" class="primary-button" :disabled="busy" @click="preview = 'send'"><AppIcon name="send" /> Beleg prüfen und versenden</button>
        <p class="subtle">Erst nach bestätigter Zustellung kann die Kasse die Auszahlung erfassen.</p>
        <details>
          <summary>Externe Zustellung dokumentieren</summary>
          <form @submit.prevent="confirm('manual')">
            <label class="form-field">Nachweis<textarea v-model.trim="evidence" required minlength="10" maxlength="500" rows="2" placeholder="Datum, Versandweg und empfangende Stelle" /></label>
            <button class="secondary-button" :disabled="busy || evidence.length < 10">Zustellung bestätigen</button>
          </form>
        </details>
      </template>
      <p v-else class="subtle">{{ delivery.reason || (embedded ? 'Nach der Freigabe versendet die Kasse oder die Budgetverantwortung den Beleg.' : 'Die Zustellung wird von der Kasse dokumentiert.') }}</p>
    </template>
  </section>
  <RechnungenInvoicePreviewDialog
    v-if="preview" :title="`${documentLabel} ${invoiceNumber}`" :pdf-url="`${fileBase}/file`"
    :pdf-name="pdfName" :xml-url="xmlName ? `${fileBase}/xml` : undefined" :xml-name="xmlName"
    :busy="busy" close-label="Schließen" @close="preview = undefined">
    <template v-if="preview === 'send' && delivery">
      <p>Versand an {{ delivery.recipient }}</p>
      <template v-if="delivery.mail">
        <strong>{{ delivery.mail.subject }}</strong>
        <p class="multiline">{{ delivery.mail.body }}</p>
      </template>
      <RechnungenMailAttachments
        v-model="delivery.attachment_options.include_additional_file"
        :options="delivery.attachment_options" :disabled="busy" />
    </template>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <template v-if="preview === 'send'" #actions="{ loading }">
      <button type="button" class="primary-button" :disabled="busy || loading" @click="confirm('email')">E-Mail senden</button>
    </template>
  </RechnungenInvoicePreviewDialog>
</template>

<style scoped>
.delivery{display:grid;gap:12px;padding:20px;overflow-wrap:anywhere}.delivery.embedded{padding:8px 0;gap:8px;font-size:14px;min-width:0}.multiline{white-space:pre-wrap;overflow-wrap:anywhere}.delivery button{max-width:100%;white-space:normal}.delivery h2{font-size:17px;margin:0}.delivery p{margin:0}.delivery button{justify-self:start}.delivery details>summary{cursor:pointer;font-weight:600}.delivery form{display:grid;gap:8px;margin-top:8px}.delivery .form-field{margin:0}.mail-confirm{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.mail-confirm p{flex-basis:100%}
</style>
