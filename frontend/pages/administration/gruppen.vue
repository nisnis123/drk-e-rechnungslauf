<template>
  <div class="workspace-page groups-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Gruppen</h1></div>
      <template #description><p class="page-description">Mitglieder synchronisierter Gruppen ansehen und Anwendungsrollen zuordnen.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="message" class="success-box" role="status">{{ message }}</p>
    <AdminDirectoryLayout v-if="config?.provider_kind === 'microsoft'" label="Gruppenliste" :entries="entries" :selected="selectedId" @select="select">
      <template #search>
        <form @submit.prevent="reloadSearch">
          <label class="form-field">Gruppe suchen<input v-model="search" type="search" maxlength="100" placeholder="Gruppenname"></label>
        </form>
      </template>
      <template #footer>
        <p class="subtle" role="status">{{ busy ? 'Gruppen werden geladen …' : total ? `${total} Gruppen` : 'Keine Gruppen gefunden.' }}</p>
        <nav v-if="total > 25" class="actions" aria-label="Gruppenseiten">
          <button class="secondary-button" :disabled="busy || skip === 0" @click="skip -= 25; perform(load)">Zurück</button>
          <span class="subtle">Seite {{ Math.floor(skip / 25) + 1 }}</span>
          <button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; perform(load)">Weiter</button>
        </nav>
      </template>
      <section v-if="selected" :key="selected.id" class="surface-card card">
        <h2 class="section-title">{{ selected.display_name }}</h2>
        <GroupMembers :members="selected.members" />
        <div class="roles">
          <h3>Gruppenrollen</h3>
          <p>{{ selected.roles.map(roleName).join(', ') || 'Keine zusätzlichen Rollen' }}</p>
          <p class="subtle">Zugewiesene Rollen gelten für alle aktuellen Mitglieder.</p>
          <AdminRoleEditor v-if="editing" :roles="selected.roles" :busy="busy" @save="saveRoles" @cancel="editing = false" />
          <button v-else class="secondary-button" :disabled="busy" @click="editing = true">Gruppenrollen bearbeiten</button>
        </div>
      </section>
      <section v-else class="surface-card card">
        <h2 class="section-title">Gruppe auswählen</h2>
        <p v-if="!search.trim() && !total && !busy">Sobald Microsoft Entra Gruppen synchronisiert hat, werden sie hier angezeigt.</p>
      </section>
    </AdminDirectoryLayout>
    <section v-else-if="config" class="surface-card card">
      <h2 class="section-title">Keycloak ist aktiv</h2>
      <p>Gruppen und zentrale Rollen werden in Keycloak gepflegt.</p>
    </section>
    <p v-else-if="busy" role="status">Gruppen werden geladen …</p>
  </div>
</template>

<script setup lang="ts">
import type { GroupMember } from '~/types/groupMember';
import { roleName } from '~/utils/roles';

definePageMeta({ middleware: ['auth', 'admin'] });
interface Group { id: string; display_name: string; roles: string[]; version: number; member_count: number; members: GroupMember[] }
const { config, busy, error, message, base, loadConfig, perform } = useProvisioningAdmin();
const groups = ref<Group[]>([]);
const total = ref(0), skip = ref(0), search = ref('');
const selectedId = ref<string | null>(null), editing = ref(false);
const selected = computed(() => groups.value.find(group => group.id === selectedId.value));
const entries = computed(() => groups.value.map(group => ({
  id: group.id, name: group.display_name, detail: group.member_count === 1 ? '1 Mitglied' : `${group.member_count} Mitglieder`,
  status: group.roles.length ? `${group.roles.length} ${group.roles.length === 1 ? 'Rolle' : 'Rollen'}` : undefined,
})));

function select(id: string | null) {
  if (id !== selectedId.value) editing.value = false;
  selectedId.value = id;
}

let generation = 0, timer: ReturnType<typeof setTimeout> | undefined;
async function load() {
  const run = ++generation;
  await loadConfig();
  if (config.value?.provider_kind !== 'microsoft') return;
  const result = await $fetch<{ total: number; items: Group[] }>(base + '/groups', { query: { skip: skip.value, search: search.value } });
  if (run !== generation) return;
  groups.value = result.items;
  total.value = result.total;
  if (!selected.value) select(result.items[0]?.id ?? null);
}

function reloadSearch() {
  clearTimeout(timer);
  skip.value = 0;
  void perform(load);
}

async function saveRoles(value: { roles: string[]; confirm_admin: boolean }) {
  const group = selected.value;
  if (!group || !config.value) return;
  const revision = config.value.revision;
  await perform(async () => {
    await $fetch(base + '/groups/' + group.id + '/roles', {
      method: 'PUT', body: { revision, version: group.version, ...value },
    });
    editing.value = false;
    await load();
    await useAuth().initAuth(true);
    message.value = 'Gruppenrollen gespeichert.';
  });
}

watch(search, () => { generation++; clearTimeout(timer); timer = setTimeout(reloadSearch, 250); });
onBeforeUnmount(() => { clearTimeout(timer); generation++; });
onMounted(() => perform(load));
</script>

<style scoped>
.groups-page, .card, .roles { display: grid; gap: 16px; }
.card { padding: clamp(16px, 3vw, 28px); overflow-wrap: anywhere; }
.roles { padding-top: 16px; border-top: 1px solid var(--line); }
.roles > button { justify-self: start; }
.actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
</style>
