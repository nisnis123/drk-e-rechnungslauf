<template>
  <section class="waiver" :class="{ pending }" aria-label="Verzicht auf Restbetrag">
    <div class="heading">
      <strong>{{ pending ? 'Restverzicht beantragt' : request.state === 'rejected' ? 'Restverzicht abgelehnt' : 'Antrag zurückgezogen' }}</strong>
      <strong>{{ invoiceMoney(request.amount, currency) }}</strong>
    </div>
    <WorkflowStepEvidence :entries="waiverEvidence(request.decisions, request.reason)" />
    <blockquote v-if="!request.decisions?.length">{{ request.reason }}</blockquote>
    <template v-if="pending">
      <p>{{ request.units.length ? 'Leitung · ' + request.units.join(', ') : 'Zuständige Leitung fehlt' }} · Kassengrenze {{ invoiceMoney(request.limit, currency) }}</p>
      <p>Bis zur Entscheidung bleibt der Rest offen. Mahnungen pausieren.</p>
      <div v-if="selection" class="decision">
        <p>{{ confirmation }}</p>
        <label v-if="selection === 'reject'" class="form-field">
          Begründung der Ablehnung (optional)
          <textarea v-model="rejectionReason" rows="3" maxlength="1000" :disabled="busy" />
          <small>Die Kasse sieht die Begründung im Prozessverlauf.</small>
        </label>
        <div class="buttons">
          <button type="button" class="secondary-button" :disabled="busy" @click="back">Zurück</button>
          <button type="button" class="primary-button" :disabled="busy" @click="decide">{{ busy ? 'Wird gespeichert …' : selection === 'reject' ? 'Ablehnung bestätigen' : 'Entscheidung bestätigen' }}</button>
        </div>
      </div>
      <div v-else class="buttons">
        <button v-if="request.can_withdraw" type="button" class="secondary-button" @click="selection = 'withdraw'">Antrag zurückziehen</button>
        <button v-if="request.can_review" type="button" class="secondary-button" @click="selection = 'reject'">Ablehnen</button>
        <button v-if="request.can_review" type="button" class="primary-button" @click="selection = 'approve'">Verzicht freigeben</button>
      </div>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    </template>
    <p v-else>Die Teilzahlung ist erfasst. Der Restbetrag bleibt offen.</p>
  </section>
</template>

<script setup lang="ts">
import type { WaiverRequest } from '~/types/invoiceCorrection';
import { invoiceMoney } from '~/utils/invoiceDisplay';
import { waiverEvidence } from '~/utils/workflowPresentation';
import WorkflowStepEvidence from './WorkflowStepEvidence.vue';

const props = defineProps<{ request: WaiverRequest; invoiceId: string; version: number; currency: string }>();
const emit = defineEmits<{ saved: [] }>();
const pending = computed(() => props.request.state === 'pending');
const selection = ref<'approve' | 'reject' | 'withdraw'>();
const rejectionReason = ref('');
const busy = ref(false);
const error = ref('');
const confirmation = computed(() => {
  if (selection.value === 'approve') return 'Nach allen erforderlichen Freigaben wird der Restbetrag erlassen und die Rechnung ausgeglichen.';
  return selection.value === 'reject' ? 'Den Verzicht ablehnen und den Rest weiter einfordern?' : 'Den Antrag zurückziehen und den Rest offen lassen?';
});
function back() {
  selection.value = undefined;
  rejectionReason.value = '';
  error.value = '';
}
async function decide() {
  if (busy.value || !selection.value) return;
  busy.value = true;
  error.value = '';
  const reason = selection.value === 'reject' ? rejectionReason.value.trim() : '';
  try {
    await $fetch(`/api/v1/invoice-corrections/invoice/${props.invoiceId}/waiver`, {
      method: 'POST', retry: 0, body: { expected_invoice_version: props.version, decision: selection.value, ...(reason ? { reason } : {}) },
    });
    emit('saved');
  } catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    error.value = typeof detail === 'string' ? detail : 'Entscheidung fehlgeschlagen. Bitte die Rechnung neu laden.';
  } finally { busy.value = false; }
}
</script>

<style scoped>
.waiver { margin:12px 16px 0; display:grid; gap:9px; padding:16px; border:1px solid var(--info-line); border-radius:12px; background:var(--info-bg); color:var(--info-text); font-size:14px; overflow-wrap:anywhere; }
.heading,.buttons { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.heading { justify-content:space-between; font-size:15px; font-variant-numeric:tabular-nums; }
.waiver p,.waiver blockquote { margin:0; }
.waiver:not(.pending) { background:var(--surface-subtle); color:var(--text); border-color:var(--line); }
.waiver blockquote { border-inline-start:3px solid var(--info-line); padding:4px 12px; font-weight:600; }
.decision { display:grid; gap:12px; border-top:1px solid var(--info-line); padding-top:10px; }
.decision .form-field { display:grid; gap:6px; min-width:0; }
.decision textarea { width:100%; min-width:0; resize:vertical; }
.decision small { font-weight:400; }
</style>
