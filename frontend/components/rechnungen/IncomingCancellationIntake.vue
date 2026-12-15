<template>
  <section class="cancellation-intake">
    <h3>Eingehende Rechnungskorrektur</h3>
    <p>Ordnen Sie Stornorechnungen und Teilgutschriften der betroffenen Originalrechnung zu.</p>
    <template v-if="!caseId">
      <BudgetChoice v-if="file" v-model="budget" label="Budget für eine gegebenenfalls nötige manuelle Prüfung" />
      <button class="primary-button" type="button" :disabled="busy || disabled" @click="process">{{ busy ? 'Korrekturbeleg wird geprüft …' : 'Korrekturbeleg prüfen und zuordnen' }}</button>
    </template>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="caseId"><NuxtLink :to="'/rechnungen/stornos?case=' + caseId">Korrekturvorgang separat öffnen</NuxtLink></p>
    <RechnungenIncomingCancellationCase v-if="caseId" :case-id="caseId" @changed="emit('changed')" />
  </section>
</template>
<script setup lang="ts">
import type { IncomingCancellationCase } from '~/types/incomingCancellation';
const props = defineProps<{ file?: File | null; documentId?: string; version?: number; budgetId?: number | null; existingCaseId?: string; disabled?: boolean }>();
const emit = defineEmits<{ changed: [] }>();
const caseId = ref<string | null>(props.existingCaseId || null), budget = ref<number | null>(props.budgetId || null);
const busy = ref(false), error = ref('');
async function process() {
  busy.value = true; error.value = '';
  try {
    let result: IncomingCancellationCase;
    if (props.documentId) {
      result = await $fetch<IncomingCancellationCase>(`/api/v1/incoming-cancellations/inbox/${props.documentId}`, { method: 'POST', retry: 0, body: { version: props.version } });
    } else {
      if (!props.file) return;
      const form = new FormData(); form.append('datei', props.file); if (budget.value) form.append('budget_id', String(budget.value));
      result = await $fetch<IncomingCancellationCase>('/api/v1/incoming-cancellations/upload', { method: 'POST', retry: 0, body: form });
    }
    caseId.value = result.id;
    emit('changed');
  } catch (e) { const d = (e as { data?: { detail?: unknown } }).data?.detail; error.value = typeof d === 'string' ? d : 'Der Stornobeleg konnte nicht zugeordnet werden. Bitte erneut prüfen.'; }
  finally { busy.value = false; }
}
</script>
<style scoped>
.cancellation-intake{border:1px solid var(--line);padding:20px;border-radius:12px;margin:18px 0}.cancellation-intake h3{font-size:18px}.cancellation-intake p{line-height:1.65;margin:12px 0}.cancellation-intake>button{margin-top:18px}
</style>
