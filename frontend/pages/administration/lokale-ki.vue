<template>
  <div class="workspace-page ai-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Lokale KI (experimentell)</h1></div>
      <template #description><p class="page-description">Die lokale KI kann Rechnungsdaten auslesen und den Posteingang nach Budgets vorsortieren. Beide Funktionen sind experimentell und verarbeiten Ihre Daten auf dem eigenen Server.</p></template>
    </WorkspacePageHeader>
    <p v-if="!can('system.manage')" class="error-box">Diese Einstellungen sind der Administration vorbehalten.</p>
    <template v-else>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
      <p v-if="!state && busy" role="status">Einstellungen werden geladen …</p>
      <button v-if="!state && !busy" class="secondary-button" @click="perform(load)">Erneut laden</button>
      <section v-if="state" class="surface-card settings">
        <div class="item-heading"><h2 class="section-title">Assistenzfunktionen</h2><span class="badge">{{ state.settings.extraction_enabled || state.settings.assignment_enabled ? 'Aktiv' : 'Ausgeschaltet' }}</span></div>
        <p>Beide Funktionen sind bei einer neuen Installation ausgeschaltet. Sie benötigen einen lokal installierten Ollama-Dienst und ein geprüftes Modell.</p>
        <label class="form-field">Modell<select v-model="form.model" :disabled="busy"><option v-for="model in state.models" :key="model" :value="model">{{ model }}{{ model.endsWith(':2b') ? ' · wenig Arbeitsspeicher' : model.endsWith(':4b') ? ' · mehr Modellkapazität' : ' · hoher Speicherbedarf' }}</option></select></label>
        <div class="actions"><button class="secondary-button" :disabled="busy" @click="test">{{ busy ? 'Bitte warten …' : 'Lokales Modell testen' }}</button><button class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></div>
        <p v-if="state.test" class="subtle">Zuletzt erfolgreich getestet: {{ state.test.model }} · {{ new Date(state.test.tested_at + 'Z').toLocaleString('de-DE') }}</p>
        <p v-else class="subtle">Noch kein erfolgreicher Modelltest. Der Test nutzt ausschließlich Beispieldaten.</p>
        <form @submit.prevent="save">
          <label class="feature"><input v-model="form.extraction_enabled" type="checkbox" :disabled="busy"><span><strong>Rechnungsdaten mit KI auslesen</strong><small>Die KI schlägt anhand des erkannten Textes Rechnungsdaten vor. Vergleichen Sie die Angaben vor der Übernahme mit dem Original.</small></span></label>
          <label class="feature"><input v-model="form.assignment_enabled" type="checkbox" :disabled="busy"><span><strong>Eingehende Rechnungen automatisch Budgets zuordnen</strong><small>Gilt für neue PDF- und XML-Anhänge aus dem Rechnungspostfach. Exakte Zuordnungsregeln haben Vorrang. Unklare Fälle bleiben beim Sekretariat. Budgetverantwortliche können Fehlzuordnungen korrigieren.</small></span></label>
          <p class="notice">Die KI gibt keine Rechnungen frei und löst keine Zahlungen aus. Budgetnamen und aussagekräftige Beschreibungen helfen bei der Zuordnung. Auch plausible KI-Ergebnisse können falsch sein.</p>
          <button class="primary-button" :disabled="busy">Einstellungen speichern</button>
        </form>
        <details><summary>Modell und Betrieb</summary><p>Auf einem mit dem Installer eingerichteten Server installieren Sie das kleinste Modell mit <code>sudo /opt/drk-rechnungen/rechnungen llm-install --model qwen3.5:2b</code>. Größere Modelle benötigen entsprechend mehr Speicher im Ollama-Dienst. Die Anwendung lädt selbst keine Modelle nach und verwendet keine Cloud-Modelle.</p><p>Bevor Sie ein Modell aktivieren oder wechseln, müssen Sie es erfolgreich testen. Das Ergebnis gilt 24 Stunden. Ausschalten wirkt auf neue Aufträge und verhindert die Übernahme noch laufender Zuordnungen. Bereits zugeordnete Dokumente bleiben erhalten.</p><p>Promptversion: <code>{{ state.prompt_version }}</code></p><p v-if="state.settings.digest">Geprüfter Modell-Hash: <code>{{ state.settings.digest }}</code></p></details>
      </section>
    </template>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
const { can } = useAccess();
interface AIState { revision: number; models: string[]; prompt_version: string; settings: { model: string; extraction_enabled: boolean; assignment_enabled: boolean; digest?: string }; test?: { model: string; tested_at: string } }
const state = ref<AIState | null>(null); const busy = ref(false); const error = ref(''); const notice = ref('');
const form = reactive({ model: 'qwen3.5:2b', extraction_enabled: false, assignment_enabled: false }); const base = '/api/v1/admin/local-ai';
function set(value: AIState) { state.value = value; Object.assign(form, { model: value.settings.model, extraction_enabled: value.settings.extraction_enabled, assignment_enabled: value.settings.assignment_enabled }); }
async function load() { set(await $fetch<AIState>(base)); }
async function perform(work: () => Promise<void>) { busy.value = true; error.value = ''; notice.value = ''; try { await work(); } catch (e) { const detail = (e as { data?: { detail?: unknown } }).data?.detail; error.value = typeof detail === 'string' ? detail : 'Die Anfrage konnte nicht abgeschlossen werden. Bitte Betrieb prüfen und neu laden.'; } finally { busy.value = false; } }
function test() { return perform(async () => { const selected = form.model; try { const result = await $fetch<AIState>(base + '/test', { method: 'POST', retry: 0, timeout: 150000, body: { revision: state.value!.revision, model: selected } }); state.value = result; notice.value = 'Lokaler Funktionstest erfolgreich. Die gewünschten Funktionen können jetzt gespeichert werden.'; } finally { const result = await $fetch<AIState>(base); state.value = result; } }); }
function save() { return perform(async () => { set(await $fetch<AIState>(base, { method: 'PUT', body: { revision: state.value!.revision, ...form } })); notice.value = 'KI-Einstellungen gespeichert.'; }); }
onMounted(() => { if (can('system.manage')) perform(load); });
</script>
<style scoped>
.settings { padding: clamp(18px, 4vw, 32px); }.settings p { margin: 14px 0; line-height: 1.6; }.item-heading, .actions { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }.actions { justify-content: start; margin: 16px 0; }.feature { display: flex; gap: 14px; margin: 24px 0; align-items: start; }.feature input { margin-top: 5px; width: 20px; height: 20px; flex-shrink: 0; }.feature small { display: block; margin-top: 6px; font-size: .93rem; color: var(--muted); line-height: 1.6; }.notice { background: var(--surface-subtle); color: var(--success-text); border-radius: 10px; padding: 16px; }details { border-top: 1px solid var(--line); margin-top: 26px; padding-top: 18px; }summary { cursor: pointer; font-weight: 700; }code { overflow-wrap: anywhere; }.form-field { max-width: 100%; }@media(max-width: 600px) { .actions > *, form > button { width: 100%; } }
</style>
