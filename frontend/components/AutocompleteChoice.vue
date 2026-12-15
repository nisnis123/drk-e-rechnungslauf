<script setup lang="ts" generic="Id extends string | number = number">
export interface Choice<Id extends string | number = number> { id: Id; name: string; [key: string]: unknown }
const props = withDefaults(defineProps<{ modelValue: Id | null; label: string; endpoint: string; query?: Record<string, unknown>; resolveUrl?: string; required?: boolean; placeholder?: string; kind?: 'user' }>(), { query: undefined, resolveUrl: undefined, kind: undefined, required: false, placeholder: 'Tippen, um zu suchen …' });
const emit = defineEmits<{ 'update:modelValue': [Id | null]; select: [Choice<Id>] }>();
const id = useId(), input = ref<HTMLInputElement | null>(null), root = ref<HTMLElement | null>(null);
const text = ref(''), items = shallowRef<Choice<Id>[]>([]), open = ref(false), busy = ref(false), error = ref(''), active = ref(-1);
let sequence = 0, timer: ReturnType<typeof setTimeout> | undefined, controller: AbortController | undefined;
let chosen: Choice<Id> | null = null;
function cancel() { clearTimeout(timer); controller?.abort(); sequence++; }
async function load() {
  controller?.abort(); const run = ++sequence; controller = new AbortController(); busy.value = true; error.value = '';
  try {
    const result = await $fetch<{ items: Choice<Id>[] } | Choice<Id>[]>(props.endpoint, { query: { ...props.query, search: props.modelValue ? '' : text.value }, signal: controller.signal });
    const rows = Array.isArray(result) ? result : result.items;
    if (run === sequence) { items.value = props.kind === 'user' ? rows.filter(row => row.is_active).map(row => ({ ...row, name: `${row.first_name || ''} ${row.last_name || ''} (${row.username})` })) : rows; active.value = -1; }
  } catch { if (run === sequence) error.value = 'Die Vorschläge konnten nicht geladen werden.'; }
  finally { if (run === sequence) busy.value = false; }
}
function search() { cancel(); chosen = null; emit('update:modelValue', null); items.value = []; open.value = true; busy.value = true; timer = setTimeout(load, 250); }
function choose(item: Choice<Id>) { cancel(); busy.value = false; chosen = item; text.value = item.name; emit('update:modelValue', item.id); emit('select', item); open.value = false; }
function focus() { open.value = true; void load(); }
function blur(event: FocusEvent) { if (!root.value?.contains(event.relatedTarget as Node)) open.value = false; }
function key(event: KeyboardEvent) {
  if (event.key === 'Escape') { open.value = false; event.preventDefault(); }
  if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault(); if (!open.value) focus();
    active.value = Math.max(0, Math.min(items.value.length - 1, active.value + (event.key === 'ArrowDown' ? 1 : -1)));
  }
  if (event.key === 'Enter' && open.value) { event.preventDefault(); const item = items.value[active.value]; if (item) choose(item); }
}
watch(() => props.modelValue, async value => {
  if (!value) { if (chosen) text.value = ''; chosen = null; return; }
  if (chosen?.id === value) return;
  const cached = items.value.find(item => item.id === value);
  if (cached) { chosen = cached; text.value = cached.name; return; }
  text.value = `#${value}`;
  if (props.resolveUrl) {
    try { const item = await $fetch<Choice<Id>>(`${props.resolveUrl}/${value}`); if (props.modelValue === value) { chosen = item; text.value = item.name; } }
    catch { if (props.modelValue === value) error.value = 'Die aktuelle Zuordnung konnte nicht geladen werden.'; }
  }
}, { immediate: true });
watch(() => props.query, () => { cancel(); items.value = []; if (open.value) void load(); }, { deep: true });
watchEffect(() => input.value?.setCustomValidity(props.required && !props.modelValue ? 'Bitte einen Vorschlag auswählen.' : ''));
onBeforeUnmount(cancel);
</script>
<template>
  <div ref="root" class="autocomplete" @focusout="blur">
    <label :for="id" class="choice-label">{{ label }}<span v-if="required"> *</span></label>
    <div class="choice-input">
      <input :id="id" ref="input" v-model="text" role="combobox" autocomplete="off" :placeholder="placeholder" maxlength="100" :required="required" :aria-expanded="open" aria-autocomplete="list" :aria-controls="id + '-list'" :aria-activedescendant="open && active >= 0 ? id + '-option-' + active : undefined" :aria-describedby="id + '-status'" @input="search" @focus="focus" @click="!open && focus()" @keydown="key">
      <button v-if="text" type="button" :aria-label="label + ' leeren'" @click="text = ''; chosen = null; emit('update:modelValue', null); input?.focus(); search()">×</button>
    </div>
    <ul v-if="open" :id="id + '-list'" role="listbox" :aria-label="label" class="suggestions">
      <li v-for="(item, index) in items" :id="id + '-option-' + index" :key="item.id" role="option" :aria-selected="index === active" @mousedown.prevent @click="choose(item)">
        <slot name="option" :item="item"><span>{{ item.name }}</span></slot><small v-if="item.subtitle">{{ item.subtitle }}</small><small v-if="item.budget_id && !item.subtitle">Budget B{{ item.budget_id }}</small>
      </li>
      <li v-if="!items.length" role="presentation" class="empty">{{ busy ? 'Vorschläge werden geladen …' : error || 'Keine Treffer. Suchbegriff ändern.' }}</li>
    </ul>
    <small :id="id + '-status'" role="status" class="subtle">{{ error || (open ? 'Mit Pfeiltasten und Enter auswählen.' : '') }}</small>
  </div>
</template>
<style scoped>
.autocomplete{position:relative;min-width:0;display:grid;gap:6px;align-content:start}.choice-label{font-size:13px;font-weight:600}.choice-input{position:relative}.choice-input input{width:100%;min-height:44px;font:inherit;font-size:16px;padding:10px 38px 10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--surface)}.choice-input button{position:absolute;right:2px;top:2px;bottom:2px;width:36px;border:0;background:transparent;font-size:22px}.suggestions{position:absolute;top:67px;left:0;right:0;z-index:30;max-height:300px;overflow:auto;background:var(--surface);box-shadow:0 8px 24px #10182822;border:1px solid var(--line);border-radius:8px;padding:4px;margin:0;list-style:none}.suggestions li{padding:12px;cursor:pointer;overflow-wrap:anywhere;min-height:44px}.suggestions li[aria-selected=true],.suggestions li:hover{background:var(--surface-subtle)}.suggestions small{display:block;color:var(--muted)}.empty{color:var(--muted);font-size:13px}.subtle:empty{display:none}
</style>
