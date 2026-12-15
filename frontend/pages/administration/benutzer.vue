<template>
  <div class="workspace-page admin-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Benutzer & Rechte</h1>
        </div>
      <template #description><p class="page-description">Zugänge zuordnen, zusätzliche Rollen vergeben und Konten sperren. Frühere Rechnungen und Freigaben bleiben dabei erhalten.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" role="alert" class="error-box">{{ error }}</p>
    <p v-if="message" role="status" class="success">{{ message }}</p>
    <template v-if="config">
      <section class="surface-card card">
        <h2 class="section-title">Anmeldung über {{ config.provider_label }}</h2>
        <p class="subtle">Ohne zusätzliche Rolle gelten die zugewiesenen Organisationseinheiten. Direkte Rollen, Gruppenrollen und gegebenenfalls Keycloak-Client-Rollen ergänzen sich.</p>
        <p v-if="config.provider_kind === 'keycloak'" class="subtle">Neue Konten entstehen bei der ersten Keycloak-Anmeldung. Zentrale Rollen und Kontosperren pflegen Sie in Keycloak; die lokale Sperre wirkt zusätzlich.</p>
        <NuxtLink v-else class="secondary-button" to="/administration/bereitstellung">Microsoft-Bereitstellung</NuxtLink>
        <NuxtLink to="/organisationseinheit/Organisationseinheit">Organisationseinheiten und Mitglieder verwalten →</NuxtLink>
      </section>
      <AdminDirectoryLayout label="Benutzerliste" :entries="entries" :selected="selectedId" @select="select">
        <template #search>
          <form @submit.prevent="reloadSearch">
            <label class="form-field">Name, Benutzername oder E-Mail<input v-model="search" type="search" maxlength="100" placeholder="Benutzer suchen"></label>
          </form>
        </template>
        <template #footer>
          <p class="subtle" role="status">{{ busy ? 'Benutzer werden geladen …' : total ? `${total} Benutzer` : 'Keine passenden Benutzer gefunden.' }}</p>
          <nav v-if="total > 25" aria-label="Benutzerseiten" class="actions">
            <button class="secondary-button" :disabled="busy || skip === 0" @click="skip -= 25; perform(load)">Zurück</button>
            <span class="subtle">Seite {{ Math.floor(skip / 25) + 1 }}</span>
            <button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; perform(load)">Weiter</button>
          </nav>
        </template>
        <article v-if="user" :key="user.id" class="surface-card card">
          <div class="user-heading"><div><h2 class="section-title">{{ user.name || user.username }}</h2>
            <p class="subtle">{{ user.username }}<span v-if="user.email"> · {{ user.email }}</span></p></div>
            <span class="badge" :class="{ suspended: user.suspended }">{{ user.suspended ? 'Lokal gesperrt' : 'Lokal freigegeben' }}</span>
          </div>
          <div v-for="identity in user.identities" :key="identity.id" class="identity">
            <p class="subtle">Externe Identität: <code>{{ identity.subject }}</code></p>
            <p v-if="!identity.active" class="error-box">Beim Anmeldedienst bzw. durch SCIM deaktiviert. Eine lokale Freigabe hebt diese Sperre nicht auf.</p>
            <p><strong>Direkte Rollen:</strong> {{ identity.local_roles.map(roleName).join(', ') || 'Keine' }}</p>
            <p v-if="identity.group_roles.length"><strong>Aus Microsoft-Gruppen:</strong> {{ identity.group_roles.map(roleName).join(', ') }}</p>
            <AdminRoleEditor
            v-if="editing === identity.id" :key="identity.id" :roles="identity.local_roles" :busy="busy"
              @save="value => saveRoles(identity.id, value)" @cancel="editing = null" />
            <button v-else class="secondary-button" :disabled="busy" @click="editing = identity.id; binding = null">Direkte Rollen bearbeiten</button>
          </div>
          <template v-if="!user.identities.length">
            <p class="subtle">Noch keine Zuordnung zum aktiven Anmeldedienst. Bei einem Anbieterwechsel bleibt durch eine ausdrückliche Zuordnung die bisherige Benutzerhistorie erhalten.</p>
            <form v-if="binding === user.id" class="binding-form" @submit.prevent="bind(user.id)">
              <label class="form-field">{{ config.provider_kind === 'microsoft' ? 'Microsoft-Objekt-ID des Benutzers' : 'Keycloak-Subject-ID' }}
                <input v-model="subject" required :maxlength="config.provider_kind === 'microsoft' ? 36 : 255" autocapitalize="off" autocomplete="off"></label>
              <p class="subtle">Die ID direkt aus dem Verzeichnis übernehmen. Prüfen Sie die Person sorgfältig; die Zuordnung ermöglicht den Zugriff auf ihre bestehenden Daten.</p>
              <div class="actions"><button class="primary-button" :disabled="busy">Identität diesem Benutzer zuordnen</button><button type="button" class="secondary-button" @click="binding = null">Abbrechen</button></div>
            </form>
            <button v-else class="secondary-button" :disabled="busy" @click="binding = user.id; subject = ''; editing = null">Bestehende Identität zuordnen</button>
          </template>
          <template v-if="user.id !== config.current_user_id">
            <p v-if="suspending === user.id" class="error-box">Die Sperre beendet alle App-Sitzungen dieser Person. Ihre Rechnungen und Freigaben bleiben erhalten.</p>
            <div class="actions">
              <button v-if="suspending === user.id" class="primary-button" :disabled="busy" @click="suspend(user, true)">Jetzt sperren</button>
              <button v-if="suspending === user.id" class="secondary-button" @click="suspending = null">Abbrechen</button>
              <button v-else class="secondary-button" :disabled="busy" @click="user.suspended ? suspend(user, false) : suspending = user.id">{{ user.suspended ? 'Lokale Sperre aufheben' : 'Konto lokal sperren' }}</button>
            </div>
          </template>
        </article>
        <section v-else class="surface-card card"><h2 class="section-title">Benutzer auswählen</h2></section>
      </AdminDirectoryLayout>
      <NuxtLink to="/administration/ereignisse">Sicherheitsereignisse ansehen →</NuxtLink>
    </template>
    <p v-else-if="busy" class="loading-state" role="status">Benutzerverwaltung wird geladen …</p>
  </div>
</template>
<script setup lang="ts">
import { roleName } from '~/utils/roles';
definePageMeta({ middleware: ['auth', 'admin'] });
interface Identity { id: string; subject: string; active: boolean; local_roles: string[]; group_roles: string[]; provisioned: boolean }
interface LocalUser { id: number; username: string; email: string | null; name: string; suspended: boolean; identities: Identity[] }
const { config, busy, error, message, base, loadConfig, perform } = useProvisioningAdmin();
const users = ref<LocalUser[]>([]);
const selectedId = ref<number | null>(null);
const user = computed(() => users.value.find(row => row.id === selectedId.value));
const entries = computed(() => users.value.map(row => ({
  id: row.id, name: row.name || row.username, detail: row.email || row.username,
  status: row.suspended ? 'Gesperrt' : 'Freigegeben', suspended: row.suspended,
})));
const search = ref(''); const skip = ref(0); const total = ref(0);
const editing = ref<string | null>(null); const binding = ref<number | null>(null);
const subject = ref(''); const suspending = ref<number | null>(null);
let searchRun = 0;
function select(id: number | null) {
  if (id !== selectedId.value) {
    editing.value = null;
    binding.value = null;
    suspending.value = null;
  }
  selectedId.value = id;
}
async function load() {
  const run = ++searchRun;
  await loadConfig();
  const result = await $fetch<{ total: number; items: LocalUser[] }>(base + '/users', { query: { skip: skip.value, search: search.value } });
  if (run !== searchRun) return;
  users.value = result.items;
  total.value = result.total;
  if (!user.value) select(result.items[0]?.id ?? null);
}
async function saveRoles(id: string, value: { roles: string[]; confirm_admin: boolean }) {
  await perform(async () => {
    await $fetch(base + '/identities/' + id + '/roles', { method: 'PUT', body: { revision: config.value!.revision, ...value } });
    editing.value = null; await load(); await useAuth().initAuth(true); message.value = 'Direkte Rollen gespeichert.';
  });
}
async function bind(id: number) {
  await perform(async () => {
    await $fetch(base + '/users/' + id + '/binding', { method: 'POST', body: { revision: config.value!.revision, subject: subject.value } });
    binding.value = null; subject.value = ''; await load(); message.value = 'Identität zugeordnet. Zusätzliche Rollen können jetzt vergeben werden.';
  });
}
async function suspend(user: LocalUser, suspended: boolean) {
  await perform(async () => {
    await $fetch(base + '/users/' + user.id + '/suspension', { method: 'PUT', body: { revision: config.value!.revision, suspended } });
    suspending.value = null; await load(); message.value = suspended ? 'Konto gesperrt; App-Sitzungen wurden beendet.' : 'Lokale Sperre aufgehoben.';
  });
}
let searchTimer: ReturnType<typeof setTimeout>;
function reloadSearch() {
  clearTimeout(searchTimer);
  skip.value = 0;
  void perform(load);
}
watch(search, () => { searchRun++; clearTimeout(searchTimer); searchTimer = setTimeout(reloadSearch, 250); });
onBeforeUnmount(() => { clearTimeout(searchTimer); searchRun++; });
onMounted(() => perform(load));
</script>
<style scoped>
.admin-page { display:grid; gap:22px; }.page-heading { margin:0; }.card { padding:24px; display:grid; gap:16px; }
.user-heading,.actions { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }.actions { justify-content:flex-start; }
.user-heading>div { min-width:0; }
.identity,.binding-form { display:grid; gap:12px; border-top:1px solid var(--line); padding-top:16px; }.identity>p { font-size:13px; }
code,.subtle,.section-title { overflow-wrap:anywhere; }.identity>button,.card>a { justify-self:start; }.success { padding:16px; background:var(--surface-subtle); border-radius:10px; }
.suspended { background:var(--surface-subtle); color:var(--accent-text); }@media(max-width:600px) { .card { padding:18px; }.actions>button { flex:1; } }
</style>
