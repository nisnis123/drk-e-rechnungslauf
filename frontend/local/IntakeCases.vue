<template>
  <div class="workspace-page sample-page">
    <section class="chooser" aria-label="Lokale Testfälle">
      <label class="form-field">Lokaler Testfall
        <select :value="selected" @change="selectCase">
          <option v-for="(label, key) in cases" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <button type="button" class="secondary-button" @click="reset">Zurücksetzen</button>
      <NuxtLink class="secondary-button" to="/rechnungen/EingangErfassen">Zur echten Erfassung</NuxtLink>
    </section>
    <p class="subtle">Simulation mit Beispieldaten. Änderungen bleiben auf dieser Seite. Rechnungen und lokale Entwürfe bleiben unberührt.</p>
    <RechnungenIntakeHeader
      :key="revision" ref="header" v-model="decision" :state="state" @focus="focusField"
      @retry="state.duplicate = undefined" @rules="state.missingRules = false; state.version = 2"
      @discard="state.draft = { dirty: false, restored: false, savingFile: false, error: '' }" />
    <div class="sample-grid">
      <section class="surface-card">
        <h2 class="section-title">1. Belegoriginal</h2>
        <button v-if="state.missingFile" id="sample-file" type="button" class="secondary-button" @click="state.missingFile = false">Testoriginal wiederherstellen</button>
        <div v-else class="sample-paper">
          <strong>Nordlicht GmbH</strong>
          <h3>Rechnung RE-2026-184</h3>
          <p>14.12.2026</p>
          <p>Gesamtbetrag <b>129,00 €</b></p>
        </div>
      </section>
      <section class="surface-card">
        <h2 class="section-title">2. Angaben mit dem Original abgleichen</h2>
        <label class="form-field">Fällig am *
          <input id="sample-due_date" v-model="values.due_date" type="date" @input="delete state.fields.due_date">
          <small v-if="state.fields.due_date">{{ state.fields.due_date }}</small>
        </label>
        <label class="form-field">Beschreibung *
          <input id="sample-description" v-model="values.description" @input="delete state.fields.description">
          <small v-if="state.fields.description">{{ state.fields.description }}</small>
        </label>
        <label class="form-field">IBAN
          <input id="sample-iban" v-model="values.iban" autocomplete="off">
          <small v-if="state.bankWarning">{{ state.bankWarning }}</small>
        </label>
        <label class="form-field">Budget *
          <select id="sample-budget_id" v-model="values.budget" @change="state.budgetConflict = !values.budget">
            <option value="">Budget auswählen</option><option>Testbudget A</option><option>Testbudget B</option>
          </select>
        </label>
        <div class="sample-actions">
          <RechnungenIntakeAlerts :state="state" before-save @activate="header?.activate($event)" />
          <button type="button" class="primary-button" :disabled="intakeMessages(state).locked" @click="saved = true">Speichern simulieren</button>
          <span v-if="saved" role="status">Simulation abgeschlossen. Es wurden keine Daten gespeichert.</span>
        </div>
      </section>
    </div>
  </div>
</template>
<script setup lang="ts">
import { duplicateBlocked, type DuplicateDecision } from '~/utils/invoiceDuplicates';
import { intakeMessages, type IntakeHeaderHandle } from '~/utils/intakeMessages';
import { cases, intakeCase, type CaseKey } from './intakeCases';
definePageMeta({ middleware: ['auth'] });
const router = useRouter();
const route = useRoute();
const selected = computed<CaseKey>(() => {
  const key = route.query.fall;
  return typeof key === 'string' && Object.hasOwn(cases, key) ? key as CaseKey : 'alle';
});
const header = ref<IntakeHeaderHandle>();
const saved = ref(false);
const decision = ref<DuplicateDecision | null>(null);
const state = ref(intakeCase(selected.value));
const revision = ref(0);
const values = reactive({ due_date: '', description: '', iban: '', budget: '' });
function selectCase(event: Event) {
  void router.replace({ query: { fall: (event.target as HTMLSelectElement).value } });
}
async function reset() {
  saved.value = false;
  revision.value++;
  decision.value = null;
  state.value = intakeCase(selected.value);
  Object.assign(values, {
    due_date: state.value.fields.due_date ? '' : '2026-12-28',
    description: state.value.fields.description ? '' : 'Material für die Ausbildung',
    iban: '', budget: state.value.budgetConflict ? '' : 'Testbudget A',
  });
  await nextTick();
  if (selected.value === 'alle') header.value?.showErrors(false);
}
function focusField(field: string) {
  document.getElementById('sample-' + field)?.focus();
}
onMounted(reset);
watch(selected, reset);
watch(decision, value => {
  if (value && state.value.duplicate) state.value.duplicate.blocked = duplicateBlocked(state.value.duplicate.report, value);
});
</script>
<style scoped>
.sample-page { padding-top:24px; }
.chooser { display:flex; flex-wrap:wrap; gap:12px; align-items:end; }
.chooser label { width:min(380px,100%); }
.sample-page .subtle { margin:12px 0 20px; }
.sample-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr)); gap:18px; margin-top:16px; }
.sample-grid section { padding:clamp(16px,2vw,28px); display:grid; align-content:start; gap:18px; }
.sample-grid small { color:var(--danger-text); }
.sample-actions { display:grid; grid-template-columns:minmax(0,1fr); gap:12px; }
.sample-paper { display:grid; gap:18px; padding:24px; border:1px solid var(--line); border-radius:6px; min-height:310px; align-content:start; }
.sample-paper strong { text-align:right; color:var(--accent-text); }
.sample-paper h3 { margin-top:32px; }
.sample-paper p:last-child { padding-top:16px; border-top:1px solid var(--line); display:flex; justify-content:space-between; flex-wrap:wrap; }
</style>
