<template>
  <section v-if="allowed" class="routing">
    <details>
      <summary><AppIcon name="wallet" /><span>{{ label }}</span><AppIcon name="chevron" class="routing-chevron" /></summary>
      <p>Die Rechnung kann an ein anderes aktives Budget oder zurück ans Sekretariat übergeben werden. Nach der Übergabe kann Ihr Zugriff auf die Rechnung entfallen.</p>
      <p v-if="invoiceId" class="notice">Bisherige Freigaben werden mit Begründung im Verlauf erhalten und für das neue Budget neu angefordert. Ohne Budget sind Freigabe und Zahlung gesperrt.</p>
      <form @submit.prevent="save">
        <LoadingState v-if="busy" label="Budgetzuordnung wird gespeichert …" />
        <label v-if="budgetId" class="return-to-office">
          <input v-model="sendToOffice" type="checkbox" :disabled="busy"> An das Sekretariat zurückgeben
        </label>
        <BudgetChoice
          v-if="!sendToOffice" v-model="destination" :targets="items" :disabled="busy"
          label="Neues Budget / zuständiges Referat" required />
        <label class="form-field">Begründung<textarea v-model="reason" required minlength="5" maxlength="500" rows="3" :disabled="busy" placeholder="Warum passt das bisherige Budget nicht?" /></label>
        <button class="secondary-button" :disabled="!canSubmit">{{ busy ? 'Wird übergeben …' : 'Zuordnung ändern' }}</button>
      </form>
    </details>
  </section>
  <p v-if="error" class="error-box" role="alert">{{ error }}</p>
</template>
<script setup lang="ts">
const props = withDefaults(defineProps<{ invoiceId?: string; documentId?: string; budgetId: number | null; version: number; label?: string }>(), { label: 'Budget ändern', invoiceId: undefined, documentId: undefined });
const emit = defineEmits<{ done: [] }>();
const base = computed(() => props.invoiceId ? '/api/v1/invoices/' + props.invoiceId : '/api/v1/inbox/documents/' + props.documentId);
const items = ref<{ id: number; name: string; organization: string }[]>([]);
const allowed = ref(false); const busy = ref(false); const error = ref(''); const reason = ref(''); const destination = ref(props.budgetId);
const sendToOffice = ref(false);
const newBudget = computed(() => sendToOffice.value ? null : destination.value);
const canSubmit = computed(() => !busy.value && reason.value.trim().length >= 5
  && newBudget.value !== props.budgetId
  && (sendToOffice.value ? !!props.budgetId : items.value.some(item => item.id === destination.value)));
async function save() {
  if (!canSubmit.value) return;
  busy.value = true; error.value = '';
  try {
    await $fetch(base.value + '/assignment', { method: 'PUT', retry: 0,
      headers: props.invoiceId ? { 'If-Match': String(props.version) } : {},
      body: { budget_id: newBudget.value, reason: reason.value.trim(), ...(!props.invoiceId ? { version: props.version } : {}) } });
    emit('done');
  } catch (e) { const detail = (e as { data?: { detail?: unknown } }).data?.detail; error.value = typeof detail === 'string' ? detail : 'Die Zuordnung konnte nicht gespeichert werden. Bitte neu laden.'; }
  finally { busy.value = false; }
}
onMounted(async () => {
  try {
    const result = await $fetch<{ can_reassign?: boolean; items: typeof items.value }>(base.value + (props.invoiceId ? '/assignment' : '/assignment-targets'));
    allowed.value = result.can_reassign !== false; items.value = result.items;
  } catch { error.value = 'Die Möglichkeiten zur Zuordnung konnten nicht geladen werden.'; }
});
</script>
<style scoped>
.routing { margin: 12px 0; min-width: 0; border:1px solid var(--line); border-radius:10px; background:var(--surface); }
summary { cursor:pointer; font-weight:600; font-size:.875rem; display:flex; align-items:center; gap:10px; min-height:44px; padding:10px 14px; list-style:none; color:var(--accent-text); }summary::-webkit-details-marker{display:none}summary:hover{background:var(--surface-subtle);border-radius:10px}summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:10px}summary svg{width:18px;height:18px;flex-shrink:0}.routing-chevron{margin-left:auto}details[open] .routing-chevron{transform:rotate(180deg)}details[open]{padding-bottom:16px}details>p,form{margin:14px 16px 0}p { line-height:1.55; font-size:.85rem; }form { display:grid; gap:14px; }.return-to-office { display:flex; gap:8px; align-items:center; font-size:.875rem; }textarea { width:100%; min-width:0; }button { white-space:normal; justify-self:start; }.notice { background:var(--surface-subtle); padding:12px; border-radius:8px; }
</style>
