<script setup lang="ts" generic="Id extends string | number = number">
export interface Choice<Id extends string | number = number> { id: Id; name: string; [key: string]: unknown }
const props = withDefaults(defineProps<{
  modelValue: Id | null; label: string; endpoint?: string; options?: Choice<Id>[];
  query?: Record<string, unknown>; resolveUrl?: string; required?: boolean; disabled?: boolean;
  firstOnEnter?: boolean; clearOnSelect?: boolean; placeholder?: string; kind?: 'user' | 'budget' | 'unit';
}>(), { endpoint: undefined, options: undefined, query: undefined, resolveUrl: undefined, kind: undefined, required: false, placeholder: 'Tippen, um zu suchen …' });
const emit = defineEmits<{ 'update:modelValue': [Id | null]; select: [Choice<Id>] }>();
const id = useId(), input = ref<HTMLInputElement | null>(null), root = ref<HTMLElement | null>(null);
const text = ref(''), remoteItems = shallowRef<Choice<Id>[]>([]), open = ref(false), busy = ref(false), error = ref(''), active = ref(-1);
const list = ref<HTMLElement>();
function labelFor(item: Choice<Id>) {
  if (props.kind !== 'budget' || item.subtitle) return item.name;
  const suffix = ` · B${item.id}`;
  return item.name.endsWith(suffix) ? item.name : item.name + suffix;
}
const localItems = computed(() => {
  if (!props.options) return;
  const byName = new Intl.Collator('de', { numeric: true, sensitivity: 'base' });
  return [...props.options].sort((a, b) => byName.compare(a.name, b.name) || byName.compare(String(a.id), String(b.id)));
});
const items = computed(() => {
  if (!localItems.value) return remoteItems.value;
  if (props.modelValue != null || !text.value.trim()) return localItems.value;
  const words = text.value.trim().toLocaleLowerCase('de').split(/\s+/);
  const matches = localItems.value.filter(item => {
    const description = [item.name, props.kind === 'unit' ? '' : item.subtitle, item.organization].join(' ').toLocaleLowerCase('de');
    return words.every(word => {
      if (/^#\d+$/.test(word) || (props.kind !== 'unit' && /^b\d+$/.test(word))) return Number(word.slice(1)) === item.id;
      return description.includes(word) || String(item.id) === word;
    });
  });
  if (props.kind !== 'unit') return matches;
  // A name match takes precedence over children that only match through their path.
  const query = words.join(' ');
  const rank = (item: Choice<Id>) => {
    const name = item.name.toLocaleLowerCase('de');
    return name === query ? 0 : name.startsWith(query) ? 1 : words.some(word => name.includes(word)) ? 2 : 3;
  };
  return matches.sort((a, b) => rank(a) - rank(b));
});
let sequence = 0, timer: ReturnType<typeof setTimeout> | undefined, controller: AbortController | undefined;
const chosen = shallowRef<Choice<Id> | null>(null);
const choiceDetails = computed(() => props.kind === 'budget' || props.kind === 'unit' ? chosen.value?.subtitle || '' : '');
const highlighted = computed(() => active.value < 0 && props.kind === 'unit' && props.firstOnEnter
  && props.modelValue == null && items.value.length ? 0 : active.value);
function cancel() { clearTimeout(timer); controller?.abort(); sequence++; }
async function load() {
  if (props.options || !props.endpoint) return;
  controller?.abort(); const run = ++sequence; controller = new AbortController(); busy.value = true; error.value = '';
  try {
    const result = await $fetch<{ items: Choice<Id>[] } | Choice<Id>[]>(props.endpoint, { query: { ...props.query, search: props.modelValue ? '' : text.value }, signal: controller.signal });
    const rows = Array.isArray(result) ? result : result.items;
    if (run === sequence) { remoteItems.value = props.kind === 'user' ? rows.filter(row => row.is_active).map(row => ({ ...row, name: `${row.first_name || ''} ${row.last_name || ''} (${row.username})` })) : rows; active.value = -1; }
  } catch { if (run === sequence) error.value = 'Die Vorschläge konnten nicht geladen werden.'; }
  finally { if (run === sequence) busy.value = false; }
}
function search() {
  cancel(); chosen.value = null; active.value = -1; error.value = ''; emit('update:modelValue', null);
  remoteItems.value = []; open.value = true;
  if (list.value) list.value.scrollTop = 0;
  if (!props.options && props.endpoint) { busy.value = true; timer = setTimeout(load, 250); }
}
function clear() {
  text.value = '';
  search();
  input.value?.focus();
}
function choose(item: Choice<Id>) {
  if (props.disabled || input.value?.matches(':disabled')) return;
  cancel(); busy.value = false; chosen.value = item; text.value = labelFor(item);
  emit('update:modelValue', item.id); emit('select', item); open.value = false;
  if (props.clearOnSelect) { text.value = ''; chosen.value = null; active.value = -1; }
}
function focus() {
  open.value = true; active.value = -1;
  if ((props.kind === 'budget' || props.kind === 'unit') && props.modelValue != null) input.value?.select();
  if (!busy.value) void load();
}
function blur(event: FocusEvent) { if (!root.value?.contains(event.relatedTarget as Node)) open.value = false; }
function key(event: KeyboardEvent) {
  if (event.key === 'Escape' && open.value) { open.value = false; event.preventDefault(); event.stopPropagation(); }
  if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault(); if (!open.value) focus();
    if (!items.value.length || busy.value) return;
    active.value = Math.max(0, Math.min(items.value.length - 1, highlighted.value + (event.key === 'ArrowDown' ? 1 : -1)));
    void nextTick(() => list.value?.children[active.value]?.scrollIntoView({ block: 'nearest' }));
  }
  if (event.key === 'Enter' && open.value) {
    event.preventDefault();
    if (props.kind === 'unit' && props.modelValue != null && active.value < 0) { open.value = false; return; }
    const item = items.value[props.firstOnEnter && active.value < 0 ? 0 : active.value];
    if (item && !busy.value) choose(item);
  }
}
watch([() => props.modelValue, () => props.options], async ([value]) => {
  if (!value) {
    if (chosen.value) text.value = '';
    chosen.value = null;
    return;
  }
  if (chosen.value?.id === value && !props.options) return;
  error.value = '';
  const cached = (props.options ?? remoteItems.value).find(item => item.id === value);
  if (cached) { chosen.value = cached; text.value = labelFor(cached); return; }
  chosen.value = null;
  text.value = props.kind === 'budget' ? `B${value}` : `#${value}`;
  if (!props.options && props.resolveUrl) {
    try { const item = await $fetch<Choice<Id>>(`${props.resolveUrl}/${value}`); if (props.modelValue === value) { chosen.value = item; text.value = labelFor(item); } }
    catch { if (props.modelValue === value) error.value = 'Die aktuelle Zuordnung konnte nicht geladen werden.'; }
  }
}, { immediate: true });
watch(() => props.query, () => { cancel(); busy.value = false; remoteItems.value = []; if (open.value) void load(); }, { deep: true });
watch(() => props.disabled, disabled => { if (disabled) open.value = false; });
watchEffect(() => input.value?.setCustomValidity((props.required || (props.kind === 'budget' && text.value)) && !props.modelValue ? 'Bitte einen Vorschlag auswählen.' : ''));
onBeforeUnmount(cancel);
</script>
<template>
  <div ref="root" class="autocomplete" @focusout="blur">
    <label :for="id" class="choice-label">{{ label }}<span v-if="required"> *</span></label>
    <div class="choice-input">
      <input
        :id="id" ref="input" v-model="text" role="combobox" autocomplete="off" :placeholder="placeholder"
        maxlength="100" :disabled="disabled" :required="required" :aria-expanded="open" aria-autocomplete="list"
        :aria-controls="open ? id + '-list' : undefined"
        :aria-activedescendant="open && highlighted >= 0 ? id + '-option-' + highlighted : undefined"
        :aria-describedby="id + '-status'" @input="search" @focus="focus" @click="!open && focus()" @keydown="key">
      <button v-if="text" type="button" :disabled="disabled" :aria-label="label + ' leeren'" @click="clear">
        <AppIcon name="close" />
      </button>
      <ul v-if="open" :id="id + '-list'" ref="list" role="listbox" :aria-busy="busy" :aria-label="label" class="suggestions">
        <li v-for="(item, index) in items" :id="id + '-option-' + index" :key="item.id" role="option" :aria-selected="index === highlighted" @mousedown.prevent @click="choose(item)">
          <slot name="option" :item="item"><span>{{ item.name }}</span></slot>
          <small v-if="item.subtitle">{{ item.subtitle }}</small>
          <small v-else-if="item.budget_id">Budget B{{ item.budget_id }}</small>
        </li>
        <li v-if="!items.length" role="presentation" class="empty">{{ busy ? 'Vorschläge werden geladen …' : error || 'Keine Treffer. Suchbegriff ändern.' }}</li>
      </ul>
    </div>
    <small :id="id + '-status'" role="status" class="subtle">{{ error || (open ? 'Mit Pfeiltasten und Enter auswählen.' : choiceDetails) }}</small>
  </div>
</template>
<style scoped>
.autocomplete{position:relative;min-width:0;display:grid;gap:6px;align-content:start}
.choice-label{font-size:13px;font-weight:600}
.choice-input{position:relative;min-width:0}
.choice-input input{display:block;width:100%;min-width:0;min-height:44px;box-sizing:border-box;font:inherit;font-size:16px;padding:10px 38px 10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--surface)}
.choice-input button{position:absolute;right:2px;top:2px;bottom:2px;width:36px;display:grid;place-items:center;padding:0;border:0;border-radius:6px;outline-offset:-3px;background:transparent}
.choice-input button svg{width:18px;height:18px;stroke-width:2.5}
.suggestions{position:absolute;top:calc(100% + 4px);left:0;right:0;z-index:30;max-height:min(300px,42dvh);overflow:auto;background:var(--surface);box-shadow:0 8px 24px #10182822;border:1px solid var(--line);border-radius:8px;padding:4px;margin:0;list-style:none}
.suggestions li{padding:10px 12px;cursor:pointer;overflow-wrap:anywhere;min-height:44px}
.suggestions li[aria-selected=true],.suggestions li:hover{background:var(--surface-subtle)}
.suggestions small{display:block;color:var(--muted)}
.empty{color:var(--muted);font-size:13px}
.subtle:empty{display:none}
</style>
