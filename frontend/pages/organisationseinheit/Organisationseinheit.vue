<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Verein</p><h1 class="page-title">Organisation</h1></div>
      <template #description><p class="page-description">Einheiten und Zuständigkeiten Ihres Vereins. {{ can('organization.manage') ? 'Sie können die Struktur bearbeiten.' : 'Sie haben Lesezugriff auf die sichtbaren Einheiten.' }}</p></template>
      <template #actions><button v-if="can('organization.manage')" class="primary-button" type="button" @click="openEditor()"><AppIcon name="plus" /> Einheit anlegen</button></template>
    </WorkspacePageHeader>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <section class="surface-card org-tree-panel" aria-label="Organisationsstruktur">
      <div class="org-toolbar">
        <label class="form-field search-field"><span class="sr-only">Organisation suchen</span><SearchInput v-model="search" type="search" placeholder="Einheit suchen …" :options="searchOptions" /></label>
        <label class="archive-filter"><input v-model="includeArchived" type="checkbox" > Archivierte anzeigen</label>
        <span class="subtle" role="status">{{ searching ? `${matchCount} Treffer · ` : '' }}{{ total }} {{ total === 1 ? 'Einheit' : 'Einheiten' }}</span>
      </div>
      <div v-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="secondary-button" @click="load">Erneut versuchen</button></div>
      <div v-else-if="loading" role="status" class="loading-state">Organisation wird geladen …</div>
      <div v-else-if="!filteredTree.length" class="empty-state">{{ searching ? 'Keine Einheiten für diese Suche gefunden.' : 'Noch keine Organisationseinheiten sichtbar.' }}</div>
      <template v-else>
        <div class="tree-controls">
          <p class="subtle">{{ searching ? 'Treffer sind hervorgehoben. Übergeordnete Einheiten zeigen die Zugehörigkeit.' : 'Untereinheiten stehen eingerückt unter ihrer übergeordneten Einheit.' }}</p>
          <div><button type="button" class="secondary-button" :disabled="!canExpand" @click="setCollapsed(new Set())">Alles aufklappen</button><button type="button" class="secondary-button" :disabled="!canCollapse" @click="setCollapsed(new Set(branchIds))">Alles einklappen</button></div>
        </div>
        <p v-if="hasArchivedContext" class="tree-context subtle">Archivierte übergeordnete Einheiten bleiben zur Einordnung sichtbar.</p>
        <ul class="org-tree" aria-label="Hierarchie der sichtbaren Organisationseinheiten">
          <OrgUnitTreeItem v-for="unit in filteredTree" :key="unit.id" :node="unit" :depth="0" :collapsed="activeCollapsed" :can-manage="can('organization.manage')" :saving="saving" :searching="searching" @toggle="toggleBranch" @members="showMembers" @edit="openEditor" @archive="archive" />
        </ul>
      </template>
    </section>
    <dialog ref="editor" class="org-dialog" aria-labelledby="org-editor-title">
      <form @submit.prevent="save">
        <div class="dialog-heading"><h2 id="org-editor-title" class="section-title">{{ editingId ? 'Einheit bearbeiten' : 'Neue Einheit' }}</h2><button class="icon-button" type="button" aria-label="Schließen" :disabled="saving" @click="editor?.close()"><AppIcon name="close" /></button></div>
        <p v-if="formError" role="alert" class="error-box">{{ formError }}</p>
        <div class="form-grid">
          <label class="form-field">Name<input v-model.trim="form.name" required maxlength="100" ></label>
          <label class="form-field">Übergeordnete Einheit<select v-model="form.parent_id"><option :value="null">Keine – oberste Ebene</option><option v-for="unit in parentOptions" :key="unit.id" :value="unit.id" :disabled="excludedParents.has(unit.id) || unit.is_archived">{{ unit.full_path }}</option></select></label>
          <label class="form-field full-width">Beschreibung<textarea v-model.trim="form.description" rows="2" maxlength="500" /></label>
          <label class="form-field full-width">Interne Notizen<textarea v-model.trim="form.notes" rows="3" maxlength="10000" /></label>
          <label class="archive-filter full-width"><input v-model="form.voted" type="checkbox" > Gewähltes Gremium (relevant für zusätzliche Freigaben)</label>
        </div>
        <p class="subtle">Benutzer und Verantwortlichkeiten werden unter „Zuständigkeiten“ separat zugewiesen.</p>
        <div class="dialog-footer"><button class="secondary-button" type="button" :disabled="saving" @click="editor?.close()">Abbrechen</button><button class="primary-button" :disabled="saving">{{ saving ? 'Wird gespeichert …' : 'Speichern' }}</button></div>
      </form>
    </dialog>
    <dialog ref="membersDialog" class="org-dialog" aria-labelledby="members-title">
      <div class="dialog-heading"><div><h2 id="members-title" class="section-title">Zuständigkeiten</h2><p class="subtle">{{ selectedUnit?.name }}</p></div><button class="icon-button" type="button" aria-label="Schließen" @click="membersDialog?.close()"><AppIcon name="close" /></button></div>
      <p v-if="memberError" role="alert" class="error-box">{{ memberError }}</p>
      <p v-if="membersLoading" role="status" class="loading-state">Zuständigkeiten werden geladen …</p>
      <ul v-else class="member-list" aria-label="Direkt zugewiesene Benutzer">
        <li v-for="member in members" :key="member.user_id">
          <span>{{ member.first_name }} {{ member.last_name }}<small>{{ member.responsible ? 'Verantwortlich · Zugriff auf Untereinheiten' : 'Mitglied · Zugriff auf diese Einheit' }}</small><small v-if="member.valid_from">Vertretung vom {{ member.valid_from.split('-').reverse().join('.') }} bis {{ member.valid_until?.split('-').reverse().join('.') }}</small></span>
          <button v-if="can('organization.members.manage')" type="button" class="text-button" :disabled="saving" @click="removeMember(member.user_id)">Entfernen</button>
        </li>
        <li v-if="!members.length" class="subtle">Noch keine Benutzer zugeordnet.</li>
      </ul>
      <h3 class="section-title group-heading">Gruppen</h3>
      <p class="subtle">Mitgliedschaften werden über SCIM aktuell gehalten. Eine Gruppenzuordnung gilt für alle aktiven Mitglieder; zusätzliche direkte Zuordnungen bleiben unabhängig davon bestehen.</p>
      <ul class="member-list" aria-label="Zugewiesene Gruppen">
        <li v-for="group in groups" :key="group.group_id">
          <div class="group-summary"><strong>{{ group.name }}</strong><small>{{ group.active ? `${group.member_count} aktive Mitglieder · ${group.responsible ? 'Verantwortlich · Zugriff auf Untereinheiten' : 'Mitglieder · Zugriff auf diese Einheit'}` : 'Inaktiv · Gruppe gelöscht oder Anmeldedienst gewechselt · kein Zugriff über diese Gruppe' }}</small><GroupMembers v-if="group.active" :members="group.members" /></div>
          <div v-if="can('organization.members.manage')" class="group-actions"><button v-if="group.active" class="text-button" type="button" :disabled="saving" @click="setGroup(group.group_id, !group.responsible)">{{ group.responsible ? 'Als Mitglieder' : 'Als Verantwortliche' }}</button><button class="text-button" type="button" :disabled="saving" @click="removeGroup(group.group_id)">Entfernen</button></div>
        </li>
        <li v-if="!membersLoading && !groups.length" class="subtle">Noch keine Gruppen zugeordnet.</li>
      </ul>
      <form v-if="can('organization.members.manage')" class="member-form" @submit.prevent="addGroup">
        <h3 class="section-title">Gruppe zuweisen</h3>
        <AutocompleteChoice v-model="newGroupId" label="SCIM-Gruppe" required endpoint="/api/v1/org-units/assignment-groups/available" placeholder="Zum Beispiel Bereitschaftsleitung …" />
        <label class="archive-filter"><input v-model="groupResponsible" type="checkbox" > Mitglieder sind verantwortlich für diese Einheit und Untereinheiten</label>
        <p class="subtle">Die Gruppe muss zuvor über Microsoft SCIM bereitgestellt worden sein. Die Rolle als Verantwortlicher ist auf diese Organisationseinheit und ihre Untereinheiten begrenzt.</p>
        <button class="primary-button" :disabled="saving || !newGroupId">{{ saving ? 'Wird gespeichert …' : 'Gruppe zuordnen' }}</button>
      </form>
      <form v-if="can('organization.members.manage')" class="member-form" @submit.prevent="addMember">
        <h3 class="section-title">Benutzer zuweisen</h3>
        <AutocompleteChoice v-model="newMemberId" label="Benutzer zuweisen" required endpoint="/api/v1/users/" kind="user" :query="{ limit: 25 }" placeholder="Name oder Benutzername eingeben …" />
        <label class="archive-filter"><input v-model="responsible" type="checkbox" > Verantwortlich für diese Einheit und Untereinheiten</label>
        <label v-if="responsible" class="archive-filter"><input v-model="temporary" type="checkbox"> Befristete Vertretung</label>
        <div v-if="responsible && temporary" class="term-dates">
          <label>Von <input v-model="validFrom" required type="date"></label>
          <label>Bis einschließlich <input v-model="validUntil" required type="date" :min="validFrom"></label>
        </div>
        <p class="subtle">Die Zuordnung gewährt Zugriff auf Rechnungen und Budgets. Verantwortliche können außerdem die zugehörigen Freigabeschritte übernehmen.</p>
        <button class="primary-button" :disabled="saving || !newMemberId">{{ saving ? 'Wird gespeichert …' : 'Zuordnung speichern' }}</button>
      </form>
    </dialog>
  </div>
</template>
<script setup lang="ts">
import { useOrgUnitService, type OrgUnit, type OrgUnitTree, type UserIdResponsible } from '~/services/orgUnitService';
import OrgUnitTreeItem from '~/components/orgunit/OrgUnitTreeItem.vue';
import { flattenOrgTree, visibleOrgTree } from '~/utils/organizationTree';
import type { GroupMember } from '~/types/groupMember';
definePageMeta({ middleware: ['auth'] });
const { can, load: refreshAccess } = useAccess();
const auth = useAuth();
const service = useOrgUnitService();
const tree = ref<OrgUnitTree[]>([]);
const loading = ref(true), saving = ref(false), includeArchived = ref(false);
const search = ref(''), error = ref(''), notice = ref(''), formError = ref(''), memberError = ref('');
const collapsed = ref(new Set<number>()), searchCollapsed = ref(new Set<number>());
const searching = computed(() => Boolean(search.value.trim()));
const eligibleUnits = computed(() => flattenOrgTree(tree.value).filter(unit => includeArchived.value || !unit.is_archived));
const searchOptions = computed(() => eligibleUnits.value.map(unit => unit.name));
const total = computed(() => eligibleUnits.value.length);
const filteredTree = computed(() => visibleOrgTree(tree.value, search.value, includeArchived.value));
const displayedUnits = computed(() => flattenOrgTree(filteredTree.value));
const matchCount = computed(() => displayedUnits.value.filter(unit => unit.matched).length);
const hasArchivedContext = computed(() => displayedUnits.value.some(unit => unit.is_archived && unit.contextOnly));
const branchIds = computed(() => displayedUnits.value.filter(unit => unit.children.length).map(unit => unit.id));
const activeCollapsed = computed(() => searching.value ? searchCollapsed.value : collapsed.value);
const canExpand = computed(() => branchIds.value.some(id => activeCollapsed.value.has(id)));
const canCollapse = computed(() => branchIds.value.some(id => !activeCollapsed.value.has(id)));
function setCollapsed(value: Set<number>) { if (searching.value) searchCollapsed.value = value; else collapsed.value = value; }
function toggleBranch(id: number) { const value = new Set(activeCollapsed.value); if (value.has(id)) value.delete(id); else value.add(id); setCollapsed(value); }
const editor = ref<HTMLDialogElement>(), membersDialog = ref<HTMLDialogElement>();
const editingId = ref<number | null>(null), selectedUnit = ref<OrgUnit | null>(null);
const parentOptions = ref<OrgUnit[]>([]);
const excludedParents = ref(new Set<number>());
const blankForm = () => ({ name: '', description: '', notes: '', parent_id: null as number | null, voted: false });
const form = ref(blankForm());
let loadSequence = 0;
const message = (e: unknown) => {
  if (e && typeof e === 'object') {
    if ('data' in e && e.data && typeof e.data === 'object' && 'detail' in e.data && typeof e.data.detail === 'string') return e.data.detail;
    if ('message' in e) return String(e.message);
  }
  return 'Die Aktion konnte nicht abgeschlossen werden.';
};
const load = async () => {
  const sequence = ++loadSequence; loading.value = true; error.value = '';
  try {
    const result = await service.getOrgUnitsTree(true);
    if (sequence !== loadSequence) return;
    tree.value = result;
  } catch (e) { if (sequence === loadSequence) error.value = message(e); }
  finally { if (sequence === loadSequence) loading.value = false; }
};
const openEditor = async (unit?: OrgUnit) => {
  editingId.value = unit?.id || null;
  form.value = unit ? { name: unit.name, description: unit.description || '', notes: unit.notes || '', parent_id: unit.parent_id || null, voted: !!unit.voted } : blankForm();
  formError.value = ''; parentOptions.value = []; excludedParents.value = new Set(); editor.value?.showModal();
  try {
    const options = flattenOrgTree(visibleOrgTree(await service.getOrgUnitsTree(true), '', true));
    parentOptions.value = options;
    const current = options.find(node => node.id === editingId.value);
    excludedParents.value = new Set(current ? flattenOrgTree([current]).map(node => node.id) : []);
  } catch (e) { formError.value = message(e); }
};
const save = async () => {
  saving.value = true; formError.value = ''; notice.value = '';
  try {
    if (editingId.value) await service.updateOrgUnit(editingId.value, form.value);
    else await service.createOrgUnit(form.value);
    editor.value?.close(); notice.value = 'Die Organisationseinheit wurde gespeichert.'; await load(); await refreshAccess();
  } catch (e) { formError.value = message(e); }
  finally { saving.value = false; }
};
const archive = async (unit: OrgUnit) => {
  saving.value = true; error.value = ''; notice.value = '';
  try { await service.archiveOrgUnit(unit.id, !unit.is_archived); notice.value = unit.is_archived ? 'Einheit reaktiviert.' : 'Einheit archiviert.'; await load(); await refreshAccess(); }
  catch (e) { error.value = message(e); }
  finally { saving.value = false; }
};
const members = ref<UserIdResponsible[]>([]), membersLoading = ref(false);
interface GroupAssignment { group_id: string; name: string; responsible: boolean; active: boolean; member_count: number; members: GroupMember[] }
const groups = ref<GroupAssignment[]>([]), newGroupId = ref<string | null>(null), groupResponsible = ref(true);
const temporary=ref(false), validFrom=ref(''), validUntil=ref('');
const newMemberId = ref<number | null>(null), responsible = ref(false);
const loadMembers = async () => {
  if (!selectedUnit.value) return;
  membersLoading.value = true;
  const unitId = selectedUnit.value.id;
  try {
    const [users, assigned] = await Promise.all([service.getUserAssignments(unitId), $fetch<GroupAssignment[]>(`/api/v1/org-units/${unitId}/group-assignments`)]);
    if (selectedUnit.value?.id === unitId) { members.value = users; groups.value = assigned; }
  }
  catch (e) { memberError.value = message(e); }
  finally { membersLoading.value = false; }
};
const showMembers = async (unit: OrgUnit) => {
  temporary.value=false; validFrom.value=''; validUntil.value='';
  selectedUnit.value = unit; memberError.value = ''; newMemberId.value = null; responsible.value = false;
  members.value = []; groups.value = []; newGroupId.value = null; groupResponsible.value = true; membersDialog.value?.showModal();
  await loadMembers();
};
const addMember = async () => {
  if (!newMemberId.value || !selectedUnit.value) return;
  saving.value = true; memberError.value = '';
  try { await service.addUsersToOrgUnit(selectedUnit.value.id, { assignments: [{ user_id: newMemberId.value, responsible: responsible.value,
    ...(temporary.value && responsible.value ? {valid_from:validFrom.value,valid_until:validUntil.value} : {}) }] }); await auth.initAuth(true); await loadMembers(); newMemberId.value = null; }
  catch (e) { memberError.value = message(e); }
  finally { saving.value = false; }
};
const removeMember = async (userId: number) => {
  if (!selectedUnit.value) return;
  saving.value = true; memberError.value = '';
  try { await service.removeUsersFromOrgUnit(selectedUnit.value.id, { user_ids: [userId] }); await auth.initAuth(true); await loadMembers(); }
  catch (e) { memberError.value = message(e); }
  finally { saving.value = false; }
};
const setGroup = async (groupId: string, isResponsible: boolean) => {
  if (!selectedUnit.value) return;
  saving.value = true; memberError.value = '';
  try {
    await $fetch(`/api/v1/org-units/${selectedUnit.value.id}/group-assignments`, { method: 'PUT', body: { group_id: groupId, responsible: isResponsible } });
    await auth.initAuth(true);
    await loadMembers(); newGroupId.value = null;
  } catch (e) { memberError.value = message(e); }
  finally { saving.value = false; }
};
const addGroup = () => { if (newGroupId.value) return setGroup(newGroupId.value, groupResponsible.value); };
const removeGroup = async (groupId: string) => {
  if (!selectedUnit.value) return;
  saving.value = true; memberError.value = '';
  try {
    await $fetch(`/api/v1/org-units/${selectedUnit.value.id}/group-assignments/${groupId}`, { method: 'DELETE' });
    await auth.initAuth(true);
    await loadMembers();
  } catch (e) { memberError.value = message(e); }
  finally { saving.value = false; }
};
watch(search, () => { searchCollapsed.value = new Set(); });
onMounted(load);
onUnmounted(() => { loadSequence++; });
</script>
<style scoped>
.term-dates {display:flex;flex-wrap:wrap;gap:12px}
.term-dates label {display:grid;gap:6px}
.term-dates input {padding:8px;color:var(--text);background:var(--surface);border:1px solid var(--field-border);border-radius:8px}
.org-tree-panel{container:organization-tree / inline-size;min-width:0}
.group-heading{margin-top:24px}.member-list>li>span,.group-summary{min-width:0;overflow-wrap:anywhere}.group-summary{flex:1}.group-actions{display:flex;flex-wrap:wrap;justify-content:flex-end;flex-shrink:0;max-width:160px}
.org-tree{list-style:none;margin:0;padding:0 20px 20px}
.tree-controls{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;padding:20px}
.tree-controls p{margin:0;max-width:480px}.tree-controls>div{display:flex;flex-wrap:wrap;gap:8px}
.tree-context{margin:0 20px 16px}

.org-toolbar{display:flex;align-items:center;gap:18px;padding:20px;border-bottom:1px solid var(--line);flex-wrap:wrap}.search-field{flex:1;min-width:180px}.archive-filter{display:flex;align-items:center;gap:9px;font-size:12px;font-weight:400;color:var(--muted)}.text-button{background:none;border:0;color:var(--accent-text);font-size:12px;padding:8px}.org-dialog{padding:26px;border:1px solid var(--line);border-radius:15px;max-width:650px;width:calc(100% - 32px);max-height:90dvh;overflow-y:auto;color:var(--heading)}.org-dialog::backdrop{background:#10182888}.dialog-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:20px}.dialog-heading p{margin:6px 0 0}.dialog-footer{display:flex;justify-content:flex-end;gap:10px;margin-top:24px}.full-width{grid-column:1/-1}.notice{background:var(--surface-subtle);border:1px solid var(--line);padding:14px;border-radius:8px;color:var(--success-text);font-size:13px}.member-list{list-style:none;margin:0;padding:0}.member-list>li{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 0;border-bottom:1px solid var(--line);font-size:13px}.member-list small{display:block;color:var(--muted);font-size:11px;margin-top:5px}.member-form{display:grid;gap:14px;margin-top:25px}.member-form p{margin:0}.org-dialog .error-box{margin-bottom:16px}
@media(max-width:600px){.org-toolbar{gap:12px}.org-toolbar>.subtle{margin-left:auto}.org-dialog{padding:20px}.org-tree{padding:0 12px 16px}.tree-controls{padding:16px 12px}.tree-context{margin-inline:12px}.member-list>li:has(.group-summary){flex-wrap:wrap}.group-summary{flex-basis:100%}.group-actions{max-width:none;margin-left:auto}}
</style>
