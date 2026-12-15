<template>
  <div class="workspace-page appearance-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Erscheinungsbild</h1></div>
      <template #description><p class="page-description">Logo, Farben und Anmeldung Ihres Vereins gestalten. Der Arbeitsbereich folgt automatisch dem Hell-/Dunkelmodus des Geräts. Die Anmeldung lässt sich unabhängig davon gestalten.</p></template>
      <template #actions><NuxtLink to="/login" class="secondary-button">Anmeldeseite ansehen</NuxtLink></template>
    </WorkspacePageHeader>
    <p v-if="loading" role="status">Einstellungen werden geladen …</p>
    <div v-if="error" class="error-box" role="alert"><p>{{ error }}</p><button type="button" class="secondary-button" :disabled="working" @click="load">Einstellungen neu laden</button></div>
    <p v-if="message" class="saved-message" role="status">{{ message }}</p>
    <template v-if="config">
      <div class="appearance-settings">
        <form class="surface-card settings-card" @submit.prevent="saveBranding">
          <h2 class="section-title">Logo und Vereinsauftritt</h2>
          <label class="toggle-field"><input v-model="draft.drk_branding" type="checkbox" :disabled="working" ><span>DRK Branding aktivieren<small>Verwendet das offizielle DRK-Kompaktlogo: schwarze Schrift auf hellen und weiße Schrift auf dunklen Flächen.</small></span></label>
          <fieldset class="organization-fields" :disabled="working" aria-describedby="organization-help">
            <legend>Organisationszusatz am Logo</legend>
            <p id="organization-help" class="subtle">Zeilen bewusst aufteilen: zuerst der Verband, dann der Ort, optional ein Zusatz. Leere Zeilen entfallen. In Navigation und Anmeldung wird daraus ein zusammenhängender Name.</p>
            <label class="form-field">Zeile 1 – Verband<input v-model="draft.organization_line_1" maxlength="100" placeholder="DRK-Ortsverein" ></label>
            <label class="form-field">Zeile 2 – Ort<input v-model="draft.organization_line_2" maxlength="100" placeholder="Musterstadt e.V." ></label>
            <label class="form-field">Zeile 3 – Zusatz (optional)<input v-model="draft.organization_line_3" maxlength="100" placeholder="z. B. Bereitschaft" ></label>
          </fieldset>
          <label class="toggle-field"><input v-model="draft.show_organization_name" type="checkbox" :disabled="working" ><span>Organisationszusatz am Logo sowie den Namen in Navigation und Anmeldung anzeigen</span></label>
          <div v-if="draft.drk_branding || config.logo_light_url || config.logo_dark_url" class="sender-previews" aria-label="Vorschau des Logos mit Organisationszusatz">
            <div v-for="mode in ['light', 'dark'] as const" :key="mode" class="theme-surface sender-preview" :data-preview-theme="mode">
              <small>{{ mode === 'light' ? 'Heller Seitenkopf' : 'Dunkler Seitenkopf' }}</small>
              <OrganizationBrand :drk-branding="draft.drk_branding" :lines="draft.show_organization_name ? draftLines : []" :light-url="config.logo_light_url" :dark-url="config.logo_dark_url" />
            </div>
          </div>
          <div class="form-field" role="group" aria-label="Akzentfarbe">Akzentfarbe<div class="color-field"><input v-model="draft.accent_color" type="color" aria-label="Akzentfarbe wählen" :disabled="working" ><input v-model="draft.accent_color" aria-label="Akzentfarbe als Hex-Wert" maxlength="7" pattern="#[0-9a-fA-F]{6}" required :disabled="working" spellcheck="false" ><button type="button" class="secondary-button" :disabled="working" @click="draft.accent_color = '#e60005'">DRK-Rot</button></div></div>
          <p v-if="!validColor" class="error-box" role="alert">Bitte eine Farbe im Format #RRGGBB eingeben, z. B. #e60005.</p>
          <p class="subtle">Schriftfarben werden für einen lesbaren Kontrast automatisch angepasst. Die Logo-Farben bleiben unverändert. Überschriften verwenden Merriweather.</p>
          <h2 class="section-title">Darstellung der Anmeldung</h2>
          <label class="form-field">Farbschema der Anmeldung<select v-model="draft.login_theme" :disabled="working"><option value="dark">Dunkel (Standard)</option><option value="light">Hell</option><option value="system">Wie das Gerät</option></select></label>
          <label class="toggle-field"><input v-model="draft.login_tint" type="checkbox" :disabled="working"><span>Hintergrundbild tönen<small>Hellt das Foto im hellen Design auf und dunkelt es im dunklen Design ab. Ausgeschaltet bleiben die Bildfarben unverändert.</small></span></label>
          <p class="subtle">Ein dunkles Logo erscheint ohne Rahmen. Fehlt es, erhält das helle Logo eine weiße Schutzfläche. Der Arbeitsbereich folgt weiterhin dem Systemdesign.</p>
          <button type="submit" class="primary-button" :disabled="working || !dirty || !validColor">Branding speichern</button>
        </form>
        <AdminBrandImageUpload title="Hintergrund der Anmeldeseite" kind="background" :revision="config.revision" :custom="config.custom_background" :disabled="working" @busy="working = $event" @changed="apply" />
      </div>
      <section v-if="!draft.drk_branding" class="custom-logos">
        <h2 class="section-title">Eigene Logos</h2><p class="subtle">Die beiden Varianten wechseln automatisch mit dem Systemdesign. Fehlt eine Variante, wird das vorhandene Logo auf einer passenden hellen oder dunklen Schutzfläche gezeigt. Die Logo-Uploads werden jeweils sofort gespeichert; den DRK-Schalter anschließend mit „Branding speichern“ übernehmen.</p>
        <div class="appearance-settings">
          <AdminBrandImageUpload title="Logo für helle Darstellung" kind="light" :revision="config.revision" :image-url="config.logo_light_url" :custom="!!config.logo_light_url" :disabled="working" @busy="working = $event" @changed="apply" />
          <AdminBrandImageUpload title="Logo für dunkle Darstellung" kind="dark" :revision="config.revision" :image-url="config.logo_dark_url" :custom="!!config.logo_dark_url" :disabled="working" @busy="working = $event" @changed="apply" />
        </div>
      </section>
      <section class="surface-card settings-card keycloak-export">
        <h2 class="section-title">Keycloak-Anmeldeseite</h2>
        <p class="subtle">Auch Keycloak unterstützt Hell/Dunkel, beide Logos und die Akzentfarbe. Exportieren Sie die gespeicherten Einstellungen und lassen Sie die Datei von der Serveradministration einspielen. Nach jeder Änderung erneut exportieren und Keycloak neu starten.</p>
        <a href="/api/v1/admin/branding/keycloak.css" download="appearance.css" class="secondary-button">Gespeichertes Design für Keycloak herunterladen</a>
        <p v-if="dirty" class="subtle">Für den Export zunächst die noch offenen Branding-Änderungen speichern.</p>
      </section>
      <section aria-label="Vorschau in heller und dunkler Darstellung">
        <h2 class="section-title">Anmeldung: Hell und Dunkel im Vergleich</h2>
        <p class="preview-hint subtle">{{ dirty ? 'Die Vorschau enthält Ihre noch nicht gespeicherten Farben und Texte.' : 'Die Vorschau zeigt die gespeicherten Einstellungen.' }} Hochgeladene Bilder erscheinen nach ihrer Verarbeitung.</p>
        <div class="theme-previews">
          <div v-for="mode in ['light', 'dark'] as const" :key="mode" class="theme-surface theme-preview" :data-preview-theme="mode" :style="brandStyle(draft.accent_color)">
            <div class="preview-caption"><strong>{{ mode === 'light' ? 'Helle Darstellung' : 'Dunkle Darstellung' }}</strong><button type="button" class="primary-button">Beispiel-Aktion</button></div>
            <LoginScene :drk-branding="draft.drk_branding" :background-url="config.background_url" :light-logo-url="config.logo_light_url" :dark-logo-url="config.logo_dark_url" :login-theme="mode" :login-tint="draft.login_tint" :organization-name="draft.show_organization_name ? draftName || 'Gemeinsam im Verein.' : 'Gemeinsam im Verein.'" preview>
              <button type="button" class="login-button login-button-primary" disabled>Anmelden <AppIcon name="arrow" /></button>
              <p class="login-note">Die Anmeldung erfolgt über den Anmeldedienst Ihres Vereins.</p>
            </LoginScene>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>
<script setup lang="ts">
import { FetchError } from 'ofetch';
import type { BrandingSettings } from '~/composables/useBranding';
import { brandStyle } from '~/utils/brandColors';
definePageMeta({ middleware: ['auth', 'admin'] });
const branding = useBranding();
const config = ref<BrandingSettings | null>(null);
const draft = reactive({ drk_branding: true, organization_line_1: '', organization_line_2: '', organization_line_3: '', show_organization_name: true, accent_color: '#e60005', login_theme: 'dark' as 'dark' | 'light' | 'system', login_tint: false });
const draftLines = computed(() => [draft.organization_line_1.trim(), draft.organization_line_2.trim(), draft.organization_line_3.trim()]);
const draftName = computed(() => draftLines.value.filter(Boolean).join(' '));
const loading = ref(false); const working = ref(false); const error = ref(''); const message = ref('');
const validColor = computed(() => draft.accent_color.length === 7 && /^#[0-9a-f]{6}$/i.test(draft.accent_color));
const dirty = computed(() => config.value && Object.entries(draft).some(([key, value]) => config.value![key as keyof typeof draft] !== value));
function apply(value: BrandingSettings) { config.value = value; branding.apply(value); }
function explain(cause: unknown) { error.value = cause instanceof FetchError && typeof cause.data?.detail === 'string' ? cause.data.detail : 'Die Einstellungen konnten nicht gespeichert werden. Bitte Eingaben prüfen oder neu laden.'; }
async function load() {
  loading.value = true; error.value = ''; message.value = '';
  try { const value = await $fetch<BrandingSettings>('/api/v1/admin/branding'); apply(value); for (const key of Object.keys(draft)) Object.assign(draft, { [key]: value[key as keyof typeof draft] }); }
  catch (cause) { explain(cause); } finally { loading.value = false; }
}
async function saveBranding() {
  if (!config.value || working.value || !validColor.value) return;
  working.value = true; error.value = ''; message.value = '';
  try { const value = await $fetch<BrandingSettings>('/api/v1/admin/branding', { method: 'PUT', body: { revision: config.value.revision, ...draft } }); apply(value); for (const key of Object.keys(draft)) Object.assign(draft, { [key]: value[key as keyof typeof draft] }); message.value = 'Das Branding und die Darstellung der Anmeldung wurden gespeichert.'; }
  catch (cause) { explain(cause); } finally { working.value = false; }
}
onMounted(load);
</script>
<style scoped>
.organization-fields{border:0;margin:0;padding:0;min-width:0;width:100%;display:grid;gap:14px}
.organization-fields legend{font-weight:700;margin-bottom:12px}
.organization-fields p{margin:0}
.sender-previews{display:grid;gap:12px;width:100%;min-width:0}
.sender-preview{border:1px solid var(--line);border-radius:12px;background:var(--surface);color:var(--text);padding:12px;min-width:0}
.sender-preview>small{display:block;color:var(--muted);margin-bottom:8px}
.appearance-settings,.theme-previews { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:24px; margin-bottom:32px; }.settings-card { display:flex; flex-direction:column; align-items:flex-start; gap:20px; padding:24px; min-width:0; }.settings-card .form-field { width:100%; }.toggle-field { display:flex; align-items:flex-start; gap:12px; font-size:14px; font-weight:600; line-height:1.6; }.toggle-field input { flex-shrink:0; margin-top:4px; }.toggle-field small { display:block; margin-top:8px; color:var(--muted); font-size:13px; font-weight:400; }.color-field { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }.color-field input[type=color] { width:56px; padding:4px; }.color-field input:not([type=color]) { width:120px; }.saved-message { margin:0 0 20px; padding:16px; border-radius:10px; background:var(--success-bg); color:var(--success-text); }.error-box { margin-bottom:20px; }.error-box button { margin-top:12px; }.custom-logos>.subtle,.preview-hint { margin:12px 0 20px; }.keycloak-export { margin-bottom:32px; }.theme-preview { min-width:0; overflow:hidden; background:var(--surface); color:var(--text); border:1px solid var(--line); border-radius:16px; }.preview-caption { padding:18px; display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap; }.theme-preview :deep(.login-preview) { border-radius:0; }.theme-preview :deep(.login-wordmark) { flex-direction:column; }
@media(max-width:1000px) { .appearance-settings,.theme-previews { grid-template-columns:minmax(0,1fr); }.settings-card { padding:20px; } }
</style>
