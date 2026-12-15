<script setup lang="ts">
import { DEFAULT_TAB_FILTERS, type RechnungsFilterTab } from './typesRechnungseingang';
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
const props = defineProps<{ modelValue: RechnungsFilterTab; search?: string; outgoing: boolean; documentKind?: 'all' | 'invoice' | 'credit'; filterCount?: number; chartsDisabled?: boolean }>();
defineEmits<{ 'update:modelValue': [value: RechnungsFilterTab]; 'update:search': [value: string]; 'update:documentKind': [value: 'all' | 'invoice' | 'credit']; filter: []; charts: [] }>();
const toolbar = ref<HTMLElement | null>(null);
const tabs = ref<HTMLElement | null>(null);
const actions = ref<HTMLElement | null>(null);
const inlineActions = ref(false);
let observer: ResizeObserver | undefined;
function measure() {
  if (!toolbar.value || !tabs.value || !actions.value) return;
  const tabButtons = [...tabs.value.querySelectorAll('button')];
  const labels = [...actions.value.querySelectorAll<HTMLElement>('.action-label')];
  const tabsWidth = tabButtons.reduce((sum, button) => sum + button.getBoundingClientRect().width, 0)
    + Math.max(0, tabButtons.length - 1) * (parseFloat(getComputedStyle(tabs.value).columnGap) || 0);
  const actionsWidth = labels.reduce((sum, label) => {
    const style = getComputedStyle(label.parentElement!);
    return sum + label.getBoundingClientRect().width + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
      + parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
  }, 0) + Math.max(0, labels.length - 1) * (parseFloat(getComputedStyle(actions.value).columnGap) || 0);
  const gap = parseFloat(getComputedStyle(tabs.value.parentElement!).columnGap) || 0;
  inlineActions.value = Math.ceil(tabsWidth + actionsWidth + gap) <= toolbar.value.clientWidth;
}
onMounted(() => {
  observer = new ResizeObserver(measure);
  for (const element of [toolbar.value, ...tabs.value!.querySelectorAll('button'), ...actions.value!.querySelectorAll('.action-label')]) {
    if (element) observer.observe(element);
  }
  measure();
});
watch(() => props.filterCount, () => { void nextTick(measure); });
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <div ref="toolbar" class="invoice-list-toolbar">
    <div class="toolbar-layout" :class="{ 'actions-inline': inlineActions }">
      <div ref="tabs" class="invoice-list-tabs" role="group" aria-label="Rechnungen nach Status filtern">
        <button
          v-for="tab in DEFAULT_TAB_FILTERS" :key="tab.value" type="button"
          :aria-pressed="modelValue === tab.value" :class="{ active: modelValue === tab.value }"
          @click="$emit('update:modelValue', tab.value)">{{ tab.label }}</button>
      </div>
      <div class="toolbar-search">
        <AppIcon name="search" />
        <SearchInput
          :model-value="search" type="search" aria-label="Rechnungen durchsuchen"
          placeholder="Rechnungen durchsuchen …" endpoint="/api/v1/invoices/" :fields="['invoice_number', 'description', 'supplier_name', 'customer_name']"
          :query="{ is_outgoing: outgoing, view: modelValue, ...(documentKind && documentKind !== 'all' ? { is_supplier_credit: documentKind === 'credit' } : {}) }" @update:model-value="$emit('update:search', $event)" />
      </div>
      <div ref="actions" class="toolbar-actions">
        <button type="button" :class="{ filtered: filterCount }" @click="$emit('filter')"><span class="action-label"><AppIcon name="filter" /> Filter <span v-if="filterCount" class="badge">{{ filterCount }}</span></span></button>
        <button type="button" :disabled="chartsDisabled" @click="$emit('charts')"><span class="action-label"><AppIcon name="chart" /> Charts</span></button>
      </div>
    </div>
    <div v-if="documentKind" class="document-filter" role="group" aria-label="Belegart filtern">
      <button type="button" :aria-pressed="documentKind === 'all'" @click="$emit('update:documentKind', 'all')">Alle Belege</button>
      <button type="button" :aria-pressed="documentKind === 'invoice'" @click="$emit('update:documentKind', 'invoice')"><AppIcon name="document" />Rechnungen</button>
      <button type="button" :aria-pressed="documentKind === 'credit'" @click="$emit('update:documentKind', 'credit')"><AppIcon name="creditIn" />Gutschriften</button>
    </div>
  </div>
</template>

<style scoped>
.document-filter { display:flex; flex-wrap:wrap; gap:6px; margin-top:12px; }
.document-filter button { display:inline-flex; align-items:center; gap:5px; border:1px solid var(--line); padding:7px 10px; font-size:13px; border-radius:8px; color:var(--muted); }
.document-filter button[aria-pressed=true] { color:var(--text); background:var(--surface-subtle); border-color:currentColor; font-weight:600; }
.document-filter svg { width:16px; height:16px; }
.invoice-list-toolbar{container-type:inline-size;margin:20px 0}.toolbar-layout{display:grid;grid-template-columns:max-content minmax(0,1fr) max-content;align-items:center;gap:16px;border-bottom:1px solid var(--line);padding-bottom:6px}
.invoice-list-tabs{display:flex;flex-wrap:wrap;gap:4px;min-width:0}.invoice-list-tabs button{flex-shrink:0;padding:12px 16px;min-height:44px;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--text);font-weight:600;white-space:nowrap}
.invoice-list-tabs button.active{color:var(--accent-text);border-bottom-color:var(--accent-text)}
.toolbar-search{display:flex;align-items:center;gap:8px;justify-self:end;width:100%;max-width:360px;min-width:0;padding:8px 10px;border:1px solid var(--line);border-radius:7px;background:var(--surface)}.toolbar-search :deep(input){width:100%;min-width:0;border:0;background:transparent;outline:none;color:var(--text);font-size:14px}.toolbar-search:focus-within{border-color:var(--accent-text);outline:1px solid var(--accent-text)}.toolbar-search>svg{width:18px;height:18px;flex-shrink:0;color:var(--muted)}
.toolbar-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px}.toolbar-actions button{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:40px;padding:8px 10px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:var(--text);font-size:14px}.toolbar-actions button.filtered{border-color:var(--accent-text)}.toolbar-actions svg{width:17px;height:17px}.toolbar-actions button:disabled{opacity:.5;cursor:default}
.action-label{display:inline-flex;align-items:center;gap:6px;flex-shrink:0;white-space:nowrap}
@container(max-width:850px){.toolbar-layout{grid-template-columns:minmax(0,1fr);gap:12px;padding-bottom:12px}.invoice-list-tabs{grid-column:1;grid-row:1}.toolbar-search{grid-column:1/-1;grid-row:2;max-width:none;justify-self:stretch}.toolbar-actions{grid-column:1/-1;grid-row:3;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(120px,100%),1fr));justify-self:stretch;width:100%}.toolbar-layout.actions-inline{grid-template-columns:minmax(0,1fr) max-content}.toolbar-layout.actions-inline .toolbar-actions{grid-column:2;grid-row:1;display:flex;justify-self:end;width:auto}}
</style>
