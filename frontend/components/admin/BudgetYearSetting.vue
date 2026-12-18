<script setup lang="ts">
type Setting = { revision: number; enabled: boolean; current_year: number };
const api = useApi();
const url = '/api/v1/admin/budget-year';
const state = ref<Setting>();
const enabled = ref(false);
const busy = ref(false);
const error = ref('');
const success = ref(false);

async function sync(save = false) {
  busy.value = true;
  success.value = false;
  error.value = '';
  try {
    state.value = save && state.value
      ? await api.put<Setting>(url, { enabled: enabled.value, revision: state.value.revision })
      : await api.get<Setting>(url);
    enabled.value = state.value.enabled;
    success.value = save;
  } catch (issue) {
    error.value = (issue as Error).message || 'Die Einstellung konnte nicht aktualisiert werden.';
  } finally { busy.value = false; }
}
onMounted(() => sync());
</script>

<template>
  <section class="surface-card year-setting" aria-labelledby="year-title">
    <h2 id="year-title">Automatische, vorläufige Haushaltsführung bei Jahreswechsel</h2>
    <p class="subtle">Zum 1. Januar werden die aktiven Budgets des Vorjahres mit je 0 € für Ausgaben und Einnahmen übernommen. Bereits geplante Budgets bleiben erhalten.</p>
    <p class="subtle">Bis zur Budgetfreigabe können Verantwortliche Ausgangsrechnungen erstellen und Eingangsrechnungen bearbeiten. Für jede Eingangsrechnung muss der Vorstand zustimmen. Vorläufige Budgets erscheinen nicht in den Budgethinweisen.</p>
    <p class="subtle">Das Standardbudget für Spenden wird unabhängig von dieser Einstellung übernommen. Erkanntes Spendengeld kann die Kasse über den Bankimport verbuchen.</p>
    <form v-if="state" @submit.prevent="sync(true)">
      <label><input v-model="enabled" type="checkbox" :disabled="busy" @change="success = false"> Ab 1. Januar {{ state.current_year + 1 }} automatisch übernehmen</label>
      <button class="secondary-button" :disabled="busy || enabled === state.enabled">Speichern</button>
    </form>
    <p v-if="state?.enabled && !enabled" class="subtle">Beim Ausschalten werden die übrigen vorläufigen Budgets für neue Vorgänge gesperrt. Laufende Vorgänge bleiben erhalten.</p>
    <small v-else role="status">{{ success ? 'Gespeichert. ' : '' }}Diese Einstellung benötigt keine neue Prozesssignatur.</small>
    <p v-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="text-button" :disabled="busy" @click="sync()">Neu laden</button></p>
  </section>
</template>

<style scoped>
.year-setting{padding:22px;display:grid;gap:10px}.year-setting h2{font-size:17px}.year-setting :is(p,h2){margin:0}.year-setting form,.year-setting label{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.year-setting label{font-weight:600;gap:8px}.year-setting input{width:18px;height:18px;accent-color:var(--accent)}.year-setting small{color:var(--muted)}
</style>
