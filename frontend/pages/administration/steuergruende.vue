<script setup lang="ts">
import { documentError } from '~/services/outgoingDocument';
import {
  taxReasonCategories, taxReasonEndpoint, taxReasonOptionsKey,
  type TaxReason, type TaxReasonCatalog,
} from '~/utils/taxReasons';

definePageMeta({ middleware: ['auth'] });

interface EditableReason {
  key: number;
  saved: boolean;
  value: TaxReason;
}

const revision = ref<number>();
const entries = ref<EditableReason[]>([]);
const busy = ref(false);
const error = ref('');
const notice = ref('');
const newEntry = ref<number>();
let nextKey = 0;

function apply(catalog: TaxReasonCatalog) {
  revision.value = catalog.revision;
  entries.value = catalog.items.map(value => ({ key: nextKey++, saved: true, value }));
  newEntry.value = undefined;
}

async function load() {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  notice.value = '';
  try {
    apply(await $fetch<TaxReasonCatalog>(taxReasonEndpoint, { query: { include_disabled: true } }));
  } catch (err) {
    error.value = documentError(err);
  } finally {
    busy.value = false;
  }
}

function add() {
  const key = nextKey++;
  entries.value.unshift({ key, saved: false, value: { category: 'E', basis: '', label: '', help: '', enabled: true } });
  newEntry.value = key;
  nextTick(() => document.getElementById('tax-reason-title-' + key)?.focus());
}

function removeUnstored(key: number) {
  entries.value = entries.value.filter(entry => entry.key !== key);
}

function revealInvalid(event: Event) {
  const details = (event.target as HTMLElement).closest('details');
  if (details) details.open = true;
}

async function save(reset = false) {
  if (revision.value === undefined || busy.value) return;
  if (reset && !window.confirm('Den Standardkatalog wiederherstellen und die eigenen Katalogänderungen verwerfen?')) return;
  busy.value = true;
  error.value = '';
  notice.value = '';
  try {
    const result = reset
      ? await $fetch<TaxReasonCatalog>(taxReasonEndpoint + '/reset', { method: 'POST', body: { revision: revision.value } })
      : await $fetch<TaxReasonCatalog>(taxReasonEndpoint, {
        method: 'PUT', body: { revision: revision.value, items: entries.value.map(entry => entry.value) },
      });
    apply(result);
    clearNuxtData(taxReasonOptionsKey);
    notice.value = reset ? 'Standardkatalog wiederhergestellt.' : 'Steuergründe gespeichert.';
  } catch (err) {
    error.value = documentError(err);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Administration · Rechnungswesen</p>
        <h1 class="page-title">Steuergründe</h1>
      </div>
      <template #description>
        <p class="page-description">Rechtsgrundlagen und Auswahltexte für Ausgangsrechnungen und Rechnungsvorlagen verwalten.</p>
      </template>
    </WorkspacePageHeader>

    <p v-if="notice" class="catalog-notice" role="status">{{ notice }}</p>
    <div v-if="error" class="error-box catalog-error" role="alert">
      <p>{{ error }}</p>
      <button type="button" class="secondary-button" :disabled="busy" @click="load">Neu laden</button>
    </div>
    <p v-if="revision === undefined && busy" class="subtle" role="status">Steuergründe werden geladen …</p>

    <form v-if="revision !== undefined" class="catalog" @submit.prevent="save()" @invalid.capture="revealInvalid">
      <div class="catalog-actions">
        <button type="button" class="secondary-button" :disabled="busy || entries.length >= 100" @click="add">
          <AppIcon name="plus" /> Eintrag hinzufügen
        </button>
        <button type="button" class="secondary-button" :disabled="busy" @click="save(true)">Standardkatalog wiederherstellen</button>
        <button class="primary-button save-button" :disabled="busy">Änderungen speichern</button>
      </div>
      <p class="subtle">Deaktivierte Einträge werden bei neuen Positionen ausgeblendet. Auf der Rechnung erscheint die gewählte Rechtsgrundlage.</p>
      <p v-if="!entries.length" class="empty-state surface-card">Der Katalog enthält keine Einträge.</p>
      <ul v-else class="entry-list surface-card">
        <li v-for="entry in entries" :key="entry.key">
          <details :open="entry.key === newEntry">
            <summary>
              <span class="entry-text">
                <strong>{{ entry.value.label.trim() || 'Neuer Eintrag' }}</strong>
                <small>{{ taxReasonCategories[entry.value.category] }}<template v-if="entry.value.basis"> · {{ entry.value.basis }}</template></small>
              </span>
              <span class="entry-status" :class="{ active: entry.value.enabled }">{{ entry.value.enabled ? 'Aktiv' : 'Deaktiviert' }}</span>
              <AppIcon name="chevron" class="entry-chevron" />
            </summary>
            <fieldset :disabled="busy" class="entry-fields">
              <label class="form-field">Titel im Dropdown
                <input :id="'tax-reason-title-' + entry.key" v-model="entry.value.label" required maxlength="160" pattern=".*\S.*">
              </label>
              <label class="form-field">Steuerkategorie
                <select v-model="entry.value.category">
                  <option v-for="(title, category) in taxReasonCategories" :key="category" :value="category">{{ title }}</option>
                </select>
              </label>
              <label class="form-field wide">Rechtsgrundlage
                <input v-model="entry.value.basis" required maxlength="250" pattern=".*\S.*">
              </label>
              <label class="form-field wide">Erklärung hinter dem Fragezeichen
                <textarea v-model="entry.value.help" maxlength="1000" rows="3" />
              </label>
              <label class="entry-switch"><input v-model="entry.value.enabled" type="checkbox"> In der Auswahl anbieten</label>
              <button v-if="!entry.saved" type="button" class="secondary-button remove-button" @click="removeUnstored(entry.key)">Eintrag verwerfen</button>
            </fieldset>
          </details>
        </li>
      </ul>
    </form>
  </div>
</template>

<style scoped>
.catalog { display: grid; gap: 16px; }
.catalog-actions, .catalog-error { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.save-button { margin-inline-start: auto; }
.catalog-error, .catalog-notice { margin-bottom: 16px; }
.catalog-notice { padding: 12px 16px; border-radius: 8px; color: var(--success-text); background: var(--success-bg); }
.entry-list { list-style: none; padding: 0; }
.entry-list li + li { border-top: 1px solid var(--line); }
summary { list-style: none; display: flex; align-items: center; gap: 12px; padding: 14px 18px; }
summary::-webkit-details-marker { display: none; }
summary:hover, details[open] > summary { background: var(--surface-hover); }
.entry-text { flex: 1; min-width: 0; display: grid; gap: 4px; font-size: 14px; overflow-wrap: anywhere; }
.entry-text small { color: var(--muted); font-size: 12px; }
.entry-status { padding: 3px 8px; border-radius: 6px; font-size: 11px; background: var(--surface-subtle); color: var(--muted); }
.entry-status.active { background: var(--success-bg); color: var(--success-text); }
.entry-chevron { width: 16px; height: 16px; flex-shrink: 0; }
details[open] .entry-chevron { transform: rotate(180deg); }
.entry-fields { min-width: 0; padding: 16px 18px 20px; display: grid; gap: 14px; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); }
.wide { grid-column: 1 / -1; }
.entry-switch { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.remove-button { justify-self: end; }
@media (max-width: 600px) {
  .entry-fields { grid-template-columns: minmax(0, 1fr); }
  .save-button { margin-inline-start: 0; }
  .remove-button { justify-self: start; }
}
</style>
