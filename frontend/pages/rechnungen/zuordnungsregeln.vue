<script setup lang="ts">
import { filterRules, type InboxRule } from '~/utils/inboxRules';

definePageMeta({ middleware: ['auth'] });
const rows = ref<InboxRule[]>([]);
const search = ref('');
const selectedId = ref<string | null>(null);
const selected = computed(() => rows.value.find(r => r.id === selectedId.value));
const loading = ref(true);
const pending = ref(false);
const busy = computed(() => loading.value || pending.value);
const error = ref('');
const message = ref('');
const revision = ref(0);
const panel = ref<HTMLElement>();
const editor = ref<{ changed: boolean }>();
const allowDiscard = () => !editor.value?.changed || window.confirm('Ungespeicherte Änderungen verwerfen?');
onBeforeRouteLeave(allowDiscard);
const entries = computed(() => filterRules(rows.value, search.value).map(r => ({
  id: r.id, name: r.label, detail: 'B' + r.budget_id + ' · ' + r.budget_name,
  status: r.active ? 'Aktiv' : 'Inaktiv', suspended: !r.active,
})));
async function show(id: string | null) {
  if (busy.value || (id && id === selectedId.value) || !allowDiscard()) return;
  selectedId.value = id;
  message.value = '';
  if (!id) { search.value = ''; revision.value++; }
  await nextTick();
  panel.value?.scrollIntoView({ block: window.matchMedia('(max-width: 820px)').matches ? 'start' : 'nearest' });
}
async function load(savedId?: string) {
  loading.value = true;
  error.value = '';
  message.value = '';
  try {
    const result = await $fetch<{ items: InboxRule[] }>('/api/v1/inbox/rules');
    rows.value = result.items;
    const desired = savedId ?? selectedId.value;
    selectedId.value = rows.value.find(r => r.id === desired)?.id ?? rows.value[0]?.id ?? null;
    if (savedId) {
      if (!entries.value.some(entry => entry.id === savedId)) search.value = '';
      message.value = 'Regel gespeichert. Änderungen gelten für künftige Importe.';
    }
    revision.value++;
  } catch {
    rows.value = [];
    selectedId.value = null;
    error.value = (savedId ? 'Regel gespeichert. ' : '') + 'Die Regeln konnten nicht geladen werden. Bitte neu laden.';
  } finally { loading.value = false; }
}
onMounted(() => load());
</script>
<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Eingangsrechnungen</p>
        <h1 class="page-title">Zuordnungsregeln</h1>
      </div>
      <template #description>
        <p class="page-description">Neue, geprüfte E-Rechnungen anhand der Bestellnummer oder Käuferreferenz automatisch einem Budget zuordnen.</p>
      </template>
      <template #actions>
        <NuxtLink class="secondary-button" to="/rechnungen/Rechnungseingang">Zum Rechnungseingang</NuxtLink>
        <button type="button" class="secondary-button" :disabled="busy" @click="allowDiscard() && load()">Neu laden</button>
        <button type="button" class="primary-button" :disabled="busy || !!error" @click="show(null)"><AppIcon name="plus" />Neue Regel</button>
      </template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <AdminDirectoryLayout v-else label="Gespeicherte Regeln" :entries="entries" :selected="selectedId" :disabled="busy" @select="show">
      <template #search>
        <h2 class="section-title">Gespeicherte Regeln</h2>
        <label class="form-field">Name, Budget oder Bedingung
          <input v-model="search" type="search" placeholder="Regeln durchsuchen" maxlength="254">
        </label>
      </template>
      <template #footer>
        <p class="subtle" role="status">{{ loading ? 'Regeln werden geladen …' : !rows.length ? 'Noch keine Regeln gespeichert.' : !entries.length ? 'Keine passenden Regeln gefunden.' : entries.length + ' von ' + rows.length + ' Regeln' }}</p>
      </template>
      <div v-if="!loading" ref="panel" class="surface-card rule-panel" @input="message = ''">
        <p v-if="message" class="success" role="status">{{ message }}</p>
        <InboxRuleEditor
          ref="editor" :key="(selectedId ?? 'new') + '-' + revision" :rule="selected"
          @pending="pending = $event" @saved="load" @close="revision++" />
      </div>
    </AdminDirectoryLayout>
  </div>
</template>
<style scoped>
.rule-panel { padding:clamp(18px, 3vw, 28px); min-width:0; scroll-margin-top:16px; }
.section-title { margin:4px 0 16px; }
.success { margin-bottom:18px; padding:12px; color:var(--success-text); background:var(--success-bg); border-radius:8px; }
</style>
