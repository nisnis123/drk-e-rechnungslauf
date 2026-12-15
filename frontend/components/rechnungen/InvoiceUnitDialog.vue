<script setup lang="ts">
import { findInvoiceUnits, indexInvoiceUnits, invoicePdfUnit, invoiceUnitCategories, type InvoiceUnitEntry, type UnitCategory } from '~/utils/invoiceUnits';
import { invoiceQuantity } from '~/utils/invoiceDisplay';

const props = defineProps<{
  units: InvoiceUnitEntry[] | null;
  status: 'idle' | 'pending' | 'success' | 'error';
  currentCode?: string;
  quantity: string;
}>();
const emit = defineEmits<{ close: []; select: [code: string]; retry: [] }>();

const id = useId();
const dialog = ref<HTMLDialogElement>();
const search = ref<HTMLInputElement>();
const results = ref<HTMLUListElement>();
const query = ref('');
const category = ref<UnitCategory>('all');
const activeIndex = ref(0);
const pageSize = 8;
const number = new Intl.NumberFormat('de-DE');
const index = computed(() => indexInvoiceUnits(props.units ?? []));
const matches = computed(() => findInvoiceUnits(index.value, query.value, category.value));
const selected = computed(() => matches.value[activeIndex.value]);
const pageStart = computed(() => Math.floor(activeIndex.value / pageSize) * pageSize);
const visibleUnits = computed(() => matches.value.slice(pageStart.value, pageStart.value + pageSize));
const quantity = computed(() => invoiceQuantity(props.quantity));

watch(() => props.units, (units) => {
  if (!units || !props.currentCode || query.value || category.value !== 'all') return;
  const current = matches.value.findIndex(unit => unit.code === props.currentCode);
  if (current >= 0) activeIndex.value = current;
}, { immediate: true });

watch([query, category], () => {
  activeIndex.value = 0;
});

watch(activeIndex, async () => {
  await nextTick();
  const list = results.value;
  const row = list?.querySelector<HTMLElement>('[aria-selected="true"]');
  if (!list || !row) return;
  const offset = row.offsetTop;
  if (offset < list.scrollTop) list.scrollTop = offset;
  if (offset + row.offsetHeight > list.scrollTop + list.clientHeight) {
    list.scrollTop = offset + row.offsetHeight - list.clientHeight;
  }
});

onMounted(() => {
  dialog.value?.showModal();
  search.value?.focus();
});
onBeforeUnmount(() => dialog.value?.close());

function move(index: number) {
  activeIndex.value = Math.max(0, Math.min(index, matches.value.length - 1));
}

function navigate(event: KeyboardEvent) {
  if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
  switch (event.key) {
    case 'ArrowDown':
      move(activeIndex.value + 1);
      break;
    case 'ArrowUp':
      move(activeIndex.value - 1);
      break;
    case 'Enter':
      if (selected.value) emit('select', selected.value.code);
      break;
    default:
      return;
  }
  event.preventDefault();
}

function closeOnEscape(event: KeyboardEvent) {
  if (event.isComposing) return;
  event.preventDefault();
  event.stopPropagation();
  emit('close');
}

function retry() {
  search.value?.focus();
  emit('retry');
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="unit-dialog" :aria-labelledby="`${id}-title`" @cancel.prevent="emit('close')" @keydown.esc="closeOnEscape">
      <header class="unit-header">
        <div>
          <h2 :id="`${id}-title`">Einheitenkatalog</h2>
          <p v-if="units" class="subtle">{{ number.format(units.length) }} Einheiten · EN 16931</p>
        </div>
        <button type="button" class="secondary-button close-unit" aria-label="Schließen" @click="emit('close')">
          <AppIcon name="close" />
        </button>
      </header>

      <div class="unit-body">
        <label class="unit-category-select">
          <span class="sr-only">Einheitenkategorie</span>
          <select v-model="category">
            <option v-for="[value, label] in invoiceUnitCategories" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <nav class="unit-categories" aria-label="Einheitenkategorien">
          <button
v-for="[value, label] in invoiceUnitCategories" :key="value" type="button"
                  :aria-pressed="category === value" @click="category = value">{{ label }}</button>
        </nav>
        <div class="unit-results">
          <label class="unit-search">
            <AppIcon name="search" />
            <span class="sr-only">Einheit suchen</span>
            <input
ref="search" v-model="query" type="search" role="combobox" autocomplete="off"
                   placeholder="Bezeichnung, Code oder Kürzel suchen"
                   aria-autocomplete="list" aria-expanded="true" :aria-controls="`${id}-results`"
                   :aria-activedescendant="selected ? `${id}-${selected.code}` : undefined"
                   :aria-describedby="`${id}-keys`" @keydown="navigate">
          </label>
          <div class="result-grid result-head" aria-hidden="true"><span>Einheit</span><span>Code</span><span>Im PDF</span></div>
          <ul :id="`${id}-results`" ref="results" class="unit-options" role="listbox" aria-label="Passende Einheiten">
            <li
v-for="(unit, row) in visibleUnits" :id="`${id}-${unit.code}`" :key="unit.code"
                class="result-grid result-option" role="option" :aria-selected="selected?.code === unit.code"
                :aria-setsize="matches.length" :aria-posinset="pageStart + row + 1"
                @click="move(pageStart + row)">
              <span>{{ unit.name }}</span><code>{{ unit.code }}</code><span>{{ invoicePdfUnit(unit, props.quantity) }}</span>
            </li>
          </ul>
          <p v-if="status === 'error'" class="unit-message" role="alert">
            Der Einheitenkatalog konnte nicht geladen werden.
            <button type="button" class="secondary-button" @click="retry">Erneut versuchen</button>
          </p>
          <p v-else-if="!units" class="unit-message subtle" role="status">Einheiten werden geladen …</p>
          <p v-else-if="!matches.length" class="unit-message subtle" role="status">In dieser Auswahl wurden keine Einheiten gefunden.</p>
          <div class="unit-pagination">
            <span :id="`${id}-keys`" class="subtle key-help">
              <span aria-hidden="true"><kbd>↑</kbd> <kbd>↓</kbd> Navigieren · <kbd>↵</kbd> Übernehmen</span>
              <span class="sr-only">Mit Pfeil hoch und Pfeil runter navigieren. Mit Eingabe übernehmen.</span>
            </span>
            <span class="result-count subtle" aria-live="polite">
              {{ matches.length ? `${number.format(pageStart + 1)}–${number.format(pageStart + visibleUnits.length)} von ${number.format(matches.length)}` : '' }}
            </span>
            <button
type="button" class="secondary-button previous-page" aria-label="Vorherige Einheiten"
                    :disabled="pageStart === 0" @click="move(pageStart - pageSize)"><AppIcon name="chevron" /></button>
            <button
type="button" class="secondary-button next-page" aria-label="Weitere Einheiten"
                    :disabled="pageStart + pageSize >= matches.length" @click="move(pageStart + pageSize)"><AppIcon name="chevron" /></button>
          </div>
        </div>
      </div>

      <footer class="unit-footer">
        <div class="unit-preview">
          <span class="subtle">Im PDF</span>
          <strong v-if="selected">{{ quantity === 'Nicht lesbar' || quantity === 'Nicht hinterlegt' ? '' : quantity }} {{ invoicePdfUnit(selected, props.quantity) }}</strong>
          <strong v-else>–</strong>
        </div>
        <div class="unit-actions">
          <button type="button" class="secondary-button" @click="emit('close')">Abbrechen</button>
          <button type="button" class="primary-button" :disabled="!selected" @click="selected && emit('select', selected.code)">Übernehmen</button>
        </div>
      </footer>
    </dialog>
  </Teleport>
</template>

<style scoped>
.unit-dialog {
  width: min(840px, calc(100vw - 32px));
  max-height: calc(100dvh - 32px);
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  color: var(--text);
}
.unit-dialog::backdrop { background: #101b3080; }
.unit-dialog[open] { display: flex; flex-direction: column; overflow: hidden; }
.unit-header, .unit-footer {
  display: flex;
  flex-shrink: 0;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px;
}
.unit-header h2 { margin: 0; font-size: 21px; }
.unit-header p { margin: 3px 0 0; }
.close-unit, .unit-pagination button { display: grid; place-items: center; padding: 0; width: 36px; min-height: 36px; }
.close-unit svg, .unit-pagination svg, .unit-search svg { flex: none; width: 17px; height: 17px; }
.unit-body {
  display: grid;
  min-height: 0;
  grid-template-columns: 196px minmax(0, 1fr);
  overflow: auto;
  border-block: 1px solid var(--line);
}
.unit-category-select { display: none; }
.unit-categories {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 10px;
  border-right: 1px solid var(--line);
  background: var(--surface-subtle);
}
.unit-categories button {
  text-align: left;
  color: var(--muted);
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.unit-categories button:hover { background: var(--surface-hover); }
.unit-categories button[aria-pressed="true"] {
  color: var(--accent-text);
  background: var(--surface);
  border-color: var(--line);
  font-weight: 600;
}
.unit-results { min-width: 0; padding: 14px 16px 8px; }
.unit-search {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-inline: 10px;
  border: 1px solid var(--field-border);
  border-radius: 8px;
  color: var(--muted);
}
.unit-search:focus-within { outline: 2px solid var(--accent-text); outline-offset: 1px; }
.unit-search input {
  flex: 1;
  width: 0;
  min-height: 42px;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--text);
  font: inherit;
}
.unit-search input:focus { outline: none; box-shadow: none; }
.unit-search input::placeholder { color: var(--muted); }
.result-grid { display: grid; grid-template-columns: minmax(0, 1fr) 44px minmax(55px, .34fr); gap: 8px; align-items: center; }
.result-head { padding: 12px 10px 6px; color: var(--muted); font-size: 12px; }
.unit-options {
  position: relative;
  max-height: min(344px, 42dvh);
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}
.result-option {
  min-height: 43px;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-bottom-color: var(--line);
  cursor: pointer;
  overflow-wrap: anywhere;
}
.result-option:last-child { border-bottom-color: transparent; }
.result-option:hover { background: var(--surface-subtle); }
.result-option[aria-selected="true"] {
  border: 1px solid color-mix(in srgb, var(--accent-text) 40%, var(--line));
  border-radius: 7px;
  background: color-mix(in srgb, var(--accent-text) 8%, var(--surface));
}
.result-option span:first-child { font-weight: 600; hyphens: auto; }
.result-option code { color: var(--muted); font-size: 12px; }
.unit-message { margin: 8px 0; min-height: 44px; }
.unit-message button { margin: 6px 0; }
.unit-pagination { display: flex; align-items: center; gap: 5px; margin-top: 6px; font-size: 12px; }
.result-count { margin-left: auto; }
.unit-pagination button { border-color: transparent; }
.previous-page svg { transform: rotate(90deg); }
.next-page svg { transform: rotate(-90deg); }
.unit-footer { align-items: center; }
.unit-preview { min-width: 0; display: grid; gap: 2px; overflow-wrap: anywhere; }
.unit-preview span { font-size: 12px; }
.unit-actions { display: flex; align-items: center; gap: 8px; }
.unit-actions button { min-height: 40px; }
@media (max-width: 640px) {
  .unit-body { grid-template-columns: minmax(0, 1fr); }
  .unit-categories { display: none; }
  .unit-category-select { display: block; padding: 12px 12px 0; }
  .unit-category-select select {
    width: 100%;
    min-height: 44px;
    padding: 6px 9px;
    border: 1px solid var(--field-border);
    border-radius: 8px;
    background: var(--surface);
    color: var(--text);
    font: inherit;
    font-size: 16px;
  }
  .unit-header, .unit-footer, .unit-results { padding-inline: 12px; }
  .unit-actions { gap: 5px; }
  .unit-actions button { padding-inline: 8px; }
  .unit-search input { font-size: 16px; }
  .result-grid { grid-template-columns: minmax(0, 1fr) 32px minmax(42px, .28fr); gap: 6px; }
  .unit-options { max-height: clamp(100px, calc(100dvh - 404px), 344px); }
  .key-help > :first-child { display: none; }
}
@media (pointer: coarse) {
  .unit-categories button, .result-option, .unit-actions button, .close-unit, .unit-pagination button { min-height: 44px; }
  .close-unit, .unit-pagination button { width: 44px; }
}
</style>
