<template>
  <div class="workspace-page provisioning-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Microsoft-Bereitstellung</h1>
      </div>
      <template #description><p class="page-description">Benutzer und Gruppen aus Microsoft Entra synchronisieren.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="perform(loadConfig)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="message" class="success" role="status">{{ message }}</p>
    <AdminEntraScimGuide v-if="config" :scim-url="config.scim_url" :provider-kind="config.provider_kind" :initial-open="config.provider_kind === 'microsoft' && !config.credentials.length" />
    <template v-if="config?.provider_kind === 'microsoft'">
      <section class="surface-card card">
        <h2 class="section-title">1. In Microsoft Entra verbinden</h2>
        <p class="subtle">In der Unternehmensanwendung die automatische Bereitstellung einrichten. Die Mandanten-URL und einen hier erzeugten geheimen Token hinterlegen.</p>
        <label class="form-field">Mandanten-URL für SCIM<input :value="config.scim_url + '?aadOptscim062020=true'" readonly @focus="($event.target as HTMLInputElement).select()"></label>
        <p class="subtle">Attributzuordnung: <strong>externalId ← objectId</strong> für Benutzer und Gruppen. Für Benutzer außerdem userName ← userPrincipalName, active, name.givenName, name.familyName und emails. Benutzer über externalId abgleichen; keine Rollen oder Passwörter synchronisieren.</p>
        <a href="https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups" target="_blank" rel="noopener noreferrer">Microsoft-Anleitung zur SCIM-Bereitstellung ↗</a>
      </section>
      <section id="scim-credentials" class="surface-card card">
        <h2 class="section-title">2. Zugangsschlüssel verwalten</h2>
        <p class="subtle">Ein Schlüssel gilt nur für den aktuell aktivierten Microsoft-Anmeldedienst. Bei einem Anbieterwechsel wird ein neuer Schlüssel benötigt. Zur Rotation einen neuen Schlüssel in Microsoft hinterlegen und danach den alten widerrufen.</p>
        <form class="credential-form" @submit.prevent="createCredential">
          <label class="form-field">Bezeichnung<input v-model="label" required maxlength="80" placeholder="Entra-Bereitstellung"></label>
          <label class="form-field">Gültigkeit<select v-model.number="days"><option :value="30">30 Tage</option><option :value="90">90 Tage</option><option :value="365">365 Tage</option></select></label>
          <button class="primary-button" :disabled="busy || !!newToken">Schlüssel erzeugen</button>
        </form>
        <div v-if="newToken" class="secret-box">
          <p><strong>Diesen Schlüssel jetzt übernehmen.</strong> Nach dem Schließen wird er nicht erneut angezeigt.</p>
          <label class="form-field">Geheimer Token<input :value="newToken" :type="reveal ? 'text' : 'password'" readonly autocomplete="off" spellcheck="false" @focus="($event.target as HTMLInputElement).select()"></label>
          <div class="actions"><button class="secondary-button" @click="copyToken">Kopieren</button><button class="secondary-button" @click="reveal = !reveal">{{ reveal ? 'Verbergen' : 'Anzeigen' }}</button><button class="secondary-button" @click="newToken = ''; reveal = false">Übernommen, schließen</button></div>
        </div>
        <p v-if="!config.credentials.length" class="subtle">Noch keine Schlüssel vorhanden.</p>
        <article v-for="credential in config.credentials" :key="credential.id" class="credential">
          <div><strong>{{ credential.label }}</strong><p class="subtle">Gültig bis {{ date(credential.expires_at) }} · Zuletzt verwendet: {{ date(credential.last_used_at) }}</p></div>
          <span v-if="credential.revoked_at || credential.expired" class="badge">{{ credential.revoked_at ? 'Widerrufen' : 'Abgelaufen' }}</span>
          <template v-else>
            <button v-if="revoking !== credential.id" class="secondary-button" :disabled="busy" @click="revoking = credential.id">Widerrufen</button>
            <div v-else class="actions"><span class="subtle">Synchronisierung mit diesem Schlüssel beenden?</span><button class="primary-button" :disabled="busy" @click="revoke(credential.id)">Jetzt widerrufen</button><button class="secondary-button" @click="revoking = null">Abbrechen</button></div>
          </template>
        </article>
      </section>
      <section id="scim-groups" class="surface-card card">
        <h2 class="section-title">Synchronisierte Gruppen</h2>
        <NuxtLink to="/administration/gruppen">Gruppen und Rollen verwalten →</NuxtLink>
      </section>
    </template>
    <section v-else-if="config" class="surface-card card">
      <h2 class="section-title">Keycloak ist aktiv</h2>
      <p>Benutzer und zentrale Rollen werden in Keycloak verwaltet. Microsoft-SCIM steht nach der geprüften Aktivierung von Microsoft Entra als Anmeldedienst zur Verfügung.</p>
      <NuxtLink class="secondary-button" to="/administration/identitaet">Anmeldedienst verwalten</NuxtLink>
    </section>
    <p v-else-if="busy" class="loading-state" role="status">Bereitstellung wird geladen …</p>
    <div class="actions"><NuxtLink to="/administration/benutzer">Benutzer & Rechte →</NuxtLink><NuxtLink to="/administration/ereignisse">Sicherheitsereignisse →</NuxtLink></div>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth', 'admin'] });
const { config, busy, error, message, base, loadConfig, perform, date } = useProvisioningAdmin();
const label = ref('Entra-Bereitstellung'); const days = ref(90);
const newToken = ref(''); const reveal = ref(false); const revoking = ref<string | null>(null);
async function createCredential() {
  await perform(async () => {
    const result = await $fetch<{ token: string }>(base + '/credentials', {
      method: 'POST', body: { revision: config.value!.revision, label: label.value, expires_days: days.value },
    });
    newToken.value = result.token; reveal.value = false; await loadConfig();
    message.value = 'Zugangsschlüssel erzeugt. Jetzt in der Microsoft-Bereitstellung hinterlegen.';
  });
}
async function copyToken() {
  try { await navigator.clipboard.writeText(newToken.value); message.value = 'Schlüssel in die Zwischenablage kopiert.'; }
  catch { error.value = 'Kopieren nicht verfügbar. Schlüssel im Feld auswählen und manuell kopieren.'; }
}
async function revoke(id: string) {
  await perform(async () => {
    await $fetch(base + '/credentials/' + id, { method: 'DELETE', body: { revision: config.value!.revision } });
    revoking.value = null; await loadConfig(); message.value = 'Zugangsschlüssel widerrufen.';
  });
}
onMounted(() => perform(loadConfig));
onBeforeUnmount(() => { newToken.value = ''; });
</script>
<style scoped>
.provisioning-page { display:grid; gap:22px; }.page-heading { margin:0; }.card { padding:26px; display:grid; gap:18px; }
.credential-form { display:grid; grid-template-columns:minmax(0,1fr) 140px auto; gap:14px; align-items:end; }.actions { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
.secret-box { background:var(--surface-subtle); border:1px solid var(--warning-line); border-radius:10px; padding:18px; display:grid; gap:14px; }
.credential { border-top:1px solid var(--line); padding-top:18px; display:grid; gap:14px; }.credential>button { justify-self:start; }
.success { padding:16px; background:var(--surface-subtle); border-radius:10px; }h3 { font-weight:650; }.subtle,h3,strong { overflow-wrap:anywhere; }
@media(max-width:650px) { .card { padding:18px; }.credential-form { grid-template-columns:1fr; }.actions>button { flex:1; } }
</style>
