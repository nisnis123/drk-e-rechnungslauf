<template>
  <div class="identity-settings" :class="{ 'workspace-page': !setup }">
    <WorkspacePageHeader class="identity-heading" :show-branding="!setup">
      <div class="identity-copy">
      <p class="page-eyebrow">{{ setup ? 'Erste Installation' : 'Administration' }}</p>
      <h1 class="page-title">{{ setup ? 'Den Verein sicher anmelden.' : 'Anmeldung & Identität' }}</h1>
    </div>
      <template #description><p class="page-description">Wählen Sie Keycloak oder Microsoft Entra ID als Anmeldedienst für diese Installation.</p></template>
    </WorkspacePageHeader>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <form v-if="setup && !config" class="surface-card settings-card" @submit.prevent="load">
      <h2>Einrichtung freischalten</h2>
      <p>Den Einrichtungsschlüssel finden Sie in der geschützten Serverkonfiguration. Nach der Testanmeldung geben Sie ihn hier erneut ein.</p>
      <label class="form-field">Einrichtungsschlüssel<input v-model="setupToken" type="password" autocomplete="off" required maxlength="256"></label>
      <button class="primary-button" :disabled="busy">Weiter</button>
      <NuxtLink to="/login">Zur Anmeldung</NuxtLink>
    </form>
    <template v-if="config">
      <section class="surface-card settings-card">
        <h2>{{ config.active ? 'Aktuell aktiv' : 'Noch kein Anmeldedienst aktiv' }}</h2>
        <p v-if="config.active"><strong>{{ config.active.label }}</strong> · {{ config.active.kind === 'microsoft' ? 'Microsoft Entra ID' : 'Keycloak' }}</p>
        <p v-if="config.active" class="subtle">Ein neuer Anbieter wird erst nach einer erfolgreichen Testanmeldung und Ihrer ausdrücklichen Aktivierung verwendet.</p>
        <p v-else>Das bei der Testanmeldung ausgewählte Konto wird zum ersten Administrator.</p>
        <label class="form-field">Weiterleitungsadresse beim Anbieter<input :value="config.redirect_uri" readonly @focus="($event.target as HTMLInputElement).select()"></label>
        <p class="hint">Bei Microsoft als Plattform „Web“ registrieren. Die Anwendung benötigt OpenID Connect und einen Refresh-Token. Bei Keycloak muss der Client außerdem seine Rollen und sich selbst als Audience im Zugriffstoken ausgeben.</p>
      </section>
      <AdminEntraSsoGuide :redirect-uri="config.redirect_uri" :setup="setup" :initial-open="form.kind === 'microsoft' && !config.active" />
      <form class="surface-card settings-card" @submit.prevent="save">
        <h2>1. Verbindung vorbereiten</h2>
        <fieldset :disabled="busy">
          <legend>Anmeldedienst</legend>
          <div class="provider-options">
            <label class="form-field"><input v-model="form.kind" type="radio" value="keycloak"> Keycloak</label>
            <label class="form-field"><input v-model="form.kind" type="radio" value="microsoft"> Microsoft Entra ID</label>
          </div>
          <label class="form-field">Name auf der Anmeldeseite<input v-model="form.label" required maxlength="80" placeholder="Vereinsanmeldung"></label>
          <label v-if="form.kind === 'keycloak'">Keycloak-Realm-Adresse<input v-model="form.issuer" type="url" required placeholder="https://login.example.org/realms/verein" maxlength="512"></label>
          <label v-else>Verzeichnis-ID (Tenant-ID)<input v-model="form.tenant_id" required placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" maxlength="36" autocapitalize="off"></label>
          <label class="form-field">{{ form.kind === 'microsoft' ? 'Anwendungs-ID (Client-ID)' : 'Client-ID' }}<input v-model="form.client_id" required maxlength="128" autocapitalize="off"></label>
          <label class="form-field">Client-Geheimnis<input v-model="form.client_secret" type="password" autocomplete="new-password" maxlength="4096" :placeholder="config.candidate?.client_secret_configured || config.active?.client_secret_configured ? 'Gespeichertes Geheimnis beibehalten' : 'Geheimnis eingeben'"></label>
          <p class="hint">Für Microsoft erforderlich. Ein leeres Feld behält das Geheimnis nur bei unverändertem Anbieter und Client. Geheimnisse werden verschlüsselt gespeichert und nicht zurück an den Browser übertragen.</p>
          <button class="primary-button" :disabled="busy">{{ busy ? 'Bitte warten …' : 'Verbindung prüfen und vorbereiten' }}</button>
        </fieldset>
      </form>
      <section v-if="config.candidate" class="surface-card settings-card">
        <h2>2. Anmeldung testen</h2>
        <p>Geplant: <strong>{{ config.candidate.label }}</strong> · {{ config.candidate.kind === 'microsoft' ? 'Microsoft Entra ID' : 'Keycloak' }}</p>
        <p>Wählen Sie das Konto, mit dem Sie diese Installation administrieren werden. Ein bestehendes lokales Administratorkonto bleibt beim Anbieterwechsel erhalten.</p>
        <button class="secondary-button" :disabled="busy" @click="testLogin">Testanmeldung öffnen</button>
        <button class="secondary-button" :disabled="busy" @click="discard">Entwurf verwerfen</button>
      </section>
      <section v-if="config.verified" class="surface-card settings-card activation">
        <h2>3. Geprüften Anbieter aktivieren</h2>
        <p>Anmeldung erfolgreich als <strong>{{ config.verified.username }}</strong>.</p>
        <p>Dieses Konto erhält Administratorrechte. Mit der Aktivierung enden alle bestehenden App-Sitzungen. Weitere Microsoft-Benutzer müssen vor ihrer Anmeldung bereitgestellt werden.</p>
        <button class="primary-button" :disabled="busy" @click="activate">Anbieter aktivieren und fortfahren</button>
      </section>
    </template>
  </div>
</template>
<script setup lang="ts">
interface Provider {
  kind: 'keycloak' | 'microsoft'; label: string; issuer?: string; tenant_id?: string;
  client_id: string; revision: string; client_secret_configured: boolean;
}
interface Configuration {
  revision: number; active: Provider | null; candidate: Provider | null;
  verified: { username: string } | null; redirect_uri: string;
}
const props = defineProps<{ setup?: boolean }>();
const auth = useAuth();
const config = ref<Configuration | null>(null);
const setupToken = ref('');
const busy = ref(false);
const error = ref(useRoute().query.error ? 'Die Testanmeldung ist fehlgeschlagen. Bitte die Anbieter-Konfiguration prüfen und den Test wiederholen.' : '');
const message = ref('');
const form = reactive({ kind: 'keycloak' as 'keycloak' | 'microsoft', label: 'Vereinsanmeldung', issuer: '', tenant_id: '', client_id: '', client_secret: '' });
const headers = () => props.setup ? { 'X-Setup-Token': setupToken.value } : undefined;
function explain(e: unknown) {
  const detail = (e as { data?: { detail?: unknown } }).data?.detail;
  error.value = typeof detail === 'string' ? detail : 'Die Eingaben konnten nicht verarbeitet werden. Bitte prüfen und erneut versuchen.';
}
async function load() {
  busy.value = true;
  try {
    config.value = await $fetch<Configuration>('/api/v1/admin/identity', { headers: headers() });
    const provider = config.value.candidate || config.value.active;
    if (provider) Object.assign(form, { kind: provider.kind, label: provider.label, issuer: provider.issuer || '', tenant_id: provider.tenant_id || '', client_id: provider.client_id, client_secret: '' });
  } catch (e) { explain(e); }
  finally { busy.value = false; }
}
async function save() {
  if (!config.value) return;
  busy.value = true; error.value = ''; message.value = '';
  try {
    await $fetch('/api/v1/admin/identity/proposal', { method: 'POST', headers: headers(),
      body: { revision: config.value.revision, provider: { ...form, tenant_id: form.kind === 'microsoft' ? form.tenant_id : null, client_secret: form.client_secret || null } } });
    form.client_secret = '';
    await load();
    message.value = 'Verbindung vorbereitet. Testen Sie jetzt die Anmeldung mit Ihrem Administratorkonto.';
  } catch (e) { explain(e); }
  finally { busy.value = false; }
}
async function testLogin() {
  if (!config.value?.candidate) return;
  busy.value = true; error.value = '';
  try {
    const result = await $fetch<{ url: string }>('/api/v1/auth/begin', { method: 'POST', headers: headers(),
      body: { purpose: props.setup ? 'setup' : 'switch', provider_revision: config.value.candidate.revision } });
    window.location.assign(result.url);
  } catch (e) { explain(e); busy.value = false; }
}
async function activate() {
  if (!config.value?.verified) return;
  busy.value = true; error.value = '';
  try {
    await $fetch('/api/v1/admin/identity/activate', { method: 'POST', headers: headers(), body: { revision: config.value.revision } });
    setupToken.value = '';
    await auth.initAuth(true);
    await navigateTo('/startseite');
  } catch (e) { explain(e); }
  finally { busy.value = false; }
}
async function discard() {
  if (!config.value) return;
  busy.value = true; error.value = ''; message.value = '';
  try {
    await $fetch('/api/v1/admin/identity/proposal', { method: 'DELETE', headers: headers(),
      body: { revision: config.value.revision } });
    await load();
    message.value = 'Der vorbereitete Anbieter wurde verworfen.';
  } catch (e) { explain(e); }
  finally { busy.value = false; }
}
onMounted(async () => {
  if (props.setup) {
    const status = await $fetch<{ configured: boolean }>('/api/v1/auth/status').catch(() => null);
    if (status?.configured) await navigateTo('/login', { replace: true });
  } else await load();
});
</script>
<style scoped>
.identity-heading { margin:0; }.notice { padding:16px; background:var(--surface-subtle); border-radius:10px; }.notice.error { background:var(--surface-subtle); color:var(--danger-text); }.identity-settings { display:grid; gap:24px; min-width:0; }.identity-settings:not(.workspace-page) { max-width:880px; margin:0 auto; }.settings-card { padding:28px; display:grid; gap:16px; }
h2 { font-size:1.2rem; font-weight:650; }label { display:grid; gap:7px; font-weight:550; }input:not([type=radio]) { width:100%; min-width:0; font-weight:400; }
fieldset { display:grid; gap:18px; min-width:0; }.provider-options { display:flex; gap:12px; flex-wrap:wrap; }.provider-options label { display:flex; flex-direction:row; align-items:center; gap:9px; padding:12px; border:1px solid var(--line); border-radius:10px; }
.hint { font-size:.85rem; color:var(--muted); }.activation { border-color:var(--line); background:var(--surface-subtle); }
@media(max-width:600px) { .settings-card { padding:20px; }.primary-button,.secondary-button { width:100%; justify-content:center; } }
</style>
