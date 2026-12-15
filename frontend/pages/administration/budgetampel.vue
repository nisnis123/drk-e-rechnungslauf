<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
interface Policy { enabled: boolean; yellow_enabled: boolean; orange_enabled: boolean; red_enabled: boolean; revision: number; yellow: string; orange: string; red: string; zero_limit: string }
interface Preview { affected: number; locked_before: number; locked_after: number }
const api = useApi(), form = ref<Policy | null>(null), reason = ref(''), preview = ref<Preview | null>(null), confirmed = ref(false), busy = ref(false), error = ref(''), notice = ref('');
const valid = computed(() => form.value && Number(form.value.yellow) > 0 && Number(form.value.yellow) < Number(form.value.orange) && Number(form.value.orange) < Number(form.value.red) && Number(form.value.zero_limit) > 0 && reason.value.trim().length >= 3);
async function load() {
  try { form.value = await api.get<Policy>('/api/v1/admin/budget-monitoring'); }
  catch (e) { error.value = (e as { message?: string }).message || 'Die Regeln konnten nicht geladen werden.'; }
}
watch([form, reason], () => { preview.value = null; confirmed.value = false; }, { deep: true });
async function run(activate = false) {
  if (!valid.value || busy.value || (activate && (!preview.value || !confirmed.value))) return;
  busy.value = true; error.value = ''; notice.value = '';
  const data = { ...form.value!, reason: reason.value.trim() };
  try {
    if (activate) {
      form.value = await api.put<Policy>('/api/v1/admin/budget-monitoring', data);
      reason.value = ''; preview.value = null; confirmed.value = false; notice.value = form.value.enabled ? 'Regeln gespeichert. Offene Budgets und Freigaben werden nach dieser Version geprüft.' : 'Budgetampel deaktiviert. Ampelwarnungen, Sperren und zusätzliche Vorstandsfreigaben entfallen.';
    } else preview.value = await api.post<Preview>('/api/v1/admin/budget-monitoring/preview', data);
  } catch (e) { error.value = (e as { message?: string }).message || 'Die Regeländerung konnte nicht gespeichert werden.'; }
  finally { busy.value = false; }
}
onMounted(load);
</script>
<template>
  <div class="workspace-page">
    <WorkspacePageHeader><div><p class="page-eyebrow">Administration · Abläufe</p><h1 class="page-title">Budgetampel</h1></div><template #description><p class="page-description">Vereinsweite Grenzen für Ausgabenbudgets. Administration und Kasse können die Regeln ändern.</p></template></WorkspacePageHeader>
    <p v-if="error" role="alert" class="error-box">{{ error }} <button class="secondary-button" @click="load">Neu laden</button></p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <form v-if="form" class="surface-card rule-editor" @submit.prevent="run(false)">
      <div class="rule-heading"><h2>Budgetampel</h2><span class="badge">Aktive Regelversion {{ form.revision }}</span></div>
      <label class="check global-switch"><input v-model="form.enabled" type="checkbox" role="switch" :disabled="busy"> Budgetampel vereinsweit aktiv</label>
      <p class="subtle">Ausgeschaltet entfallen Ampelwarnungen, Budgetsperren und die zusätzliche Vorstandsfreigabe. Die üblichen Rechnungsfreigaben gelten weiter. Grenzwerte und Stufenschalter bleiben gespeichert.</p>
      <h2>Budgets mit positivem Ausgabenplan</h2>
      <p class="subtle">Deaktivierte Stufen werden übersprungen; es gilt die höchste erreichte aktive Stufe. Sind alle Stufen aus, ist die Ampel deaktiviert.</p>
      <p class="subtle">Die jeweilige Stufe gilt einschließlich der Grenze. Belastung = bezahlte Ausgaben und offene Eingangsrechnungen.</p>
      <div class="threshold-grid">
        <div class="stage-setting"><label class="check"><input v-model="form.yellow_enabled" type="checkbox" role="switch" :disabled="busy || !form.enabled"> Gelb aktiv</label><label class="form-field">Gelb ab (%)<input v-model="form.yellow" type="number" min="0.01" step="0.01" required :disabled="busy || !form.enabled || !form.yellow_enabled"></label><small>Vorwarnung und Hinweis an den Vorstand.</small></div>
        <div class="stage-setting"><label class="check"><input v-model="form.orange_enabled" type="checkbox" role="switch" :disabled="busy || !form.enabled"> Orange aktiv</label><label class="form-field">Orange ab (%)<input v-model="form.orange" type="number" min="0.01" step="0.01" required :disabled="busy || !form.enabled || !form.orange_enabled"></label><small>Überschreitung und Meldung an den Vorstand.</small></div>
        <div class="stage-setting"><label class="check"><input v-model="form.red_enabled" type="checkbox" role="switch" :disabled="busy || !form.enabled"> Rot / Sperre aktiv</label><label class="form-field">Rot / Sperre ab (%)<input v-model="form.red" type="number" min="0.01" step="0.01" required :disabled="busy || !form.enabled || !form.red_enabled"></label><small>Budgetsperre und ausdrückliche Vorstandsfreigabe. Ausgeschaltet entfällt auch die absolute Sperre bei 0-EUR-Budgets.</small></div>
      </div>
      <hr><h2>Budgets mit 0 EUR Ausgabenplan</h2><p class="subtle">Eine absolute Grenze ersetzt die Prozentregel. Darunter gilt „Unter Freigabegrenze“, ab Erreichen wird gesperrt.</p>
      <label class="form-field absolute-field">Rot / Sperre ab Belastung (EUR)<input v-model="form.zero_limit" type="number" min="0.01" step="0.01" required :disabled="busy || !form.enabled || !form.red_enabled"><small>Standard: 100,00 EUR. Es wird keine Prozentzahl berechnet.</small></label>
      <hr><label class="form-field">Begründung der Änderung<textarea v-model="reason" rows="3" minlength="3" maxlength="1000" required :disabled="busy" /></label>
      <p class="subtle">Änderungen gelten auch für offene Vorgänge. Vorhandene Einzelfreigaben müssen unter einer neuen Regelversion erneut bestätigt werden. Abgeschlossene Rechnungen und ihre signierten Prozesse bleiben erhalten.</p>
      <div class="actions"><button class="secondary-button" type="submit" :disabled="!valid || busy">Auswirkungen prüfen</button></div>
      <div v-if="preview" class="activation" aria-live="polite"><p>{{ preview.affected }} Budgets wechseln die Ampelstufe. Gesperrte Budgets: {{ preview.locked_before }} → {{ preview.locked_after }}.</p><label class="check"><input v-model="confirmed" type="checkbox" :disabled="busy"> Ich habe die Auswirkungen geprüft und speichere diese Regelversion.</label><button class="primary-button" type="button" :disabled="busy || !confirmed" @click="run(true)">Regeln speichern</button></div>
    </form>
    <section class="surface-card rule-editor"><h2>Benachrichtigungen</h2><p>Gelbe und orange Hinweise erscheinen je Budget gebündelt in der nächsten Vorstandsmail, ansonsten zum eingestellten Informationstermin.</p><p>Eine neue Sperre wird sofort für Budgetverantwortung und Vorstand vorgemerkt. Diese Meldung kann persönlich nicht abbestellt werden. Die Zustellung erfolgt über den Benachrichtigungsdienst.</p></section>
  </div>
</template>
<style scoped>
.rule-editor{padding:26px;display:grid;gap:20px;margin-bottom:24px}.rule-heading{display:flex;justify-content:space-between;gap:15px;flex-wrap:wrap;align-items:center}h2{font-size:21px;margin:0}.threshold-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}.stage-setting{display:grid;align-content:start;gap:15px}.stage-setting small{font-size:12px;line-height:1.7;color:var(--muted)}.global-switch{font-weight:600}.absolute-field{max-width:350px}hr{width:100%;border:0;border-top:1px solid var(--line);margin:4px 0}.subtle,.form-field small{font-size:12px;line-height:1.7;color:var(--muted)}p{margin:0;font-size:13px;line-height:1.75}.activation{border-top:1px solid var(--line);padding-top:20px;display:grid;gap:16px}.check{display:flex;gap:10px;align-items:flex-start;font-size:13px}.check input{margin-top:4px;flex-shrink:0}.primary-button{justify-self:start}.notice{padding:16px;background:var(--success-bg);color:var(--success-text);border-radius:10px;margin-bottom:20px}@media(max-width:700px){.threshold-grid{grid-template-columns:1fr}.rule-editor{padding:20px 16px}}
</style>
