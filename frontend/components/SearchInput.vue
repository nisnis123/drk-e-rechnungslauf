<script setup lang="ts">
defineOptions({ inheritAttrs: false });
const props = withDefaults(defineProps<{ modelValue?: string | null; endpoint?: string; fields?: string[]; query?: Record<string, unknown>; options?: string[] }>(), { modelValue: undefined, endpoint: undefined, query: undefined, options: undefined, fields: () => ['name'] });
const emit = defineEmits<{ 'update:modelValue': [string] }>();
const id = useId(), suggestions = ref<string[]>([]), error = ref('');
let timer: ReturnType<typeof setTimeout> | undefined, sequence = 0, controller: AbortController | undefined;
const available = computed(() => [...new Set(props.options || suggestions.value)].filter(value => value && value.toLocaleLowerCase().includes((props.modelValue || '').toLocaleLowerCase())).slice(0, 50));
async function load() {
  if (!props.endpoint) return;
  const run = ++sequence; controller?.abort(); controller = new AbortController();
  try {
    const result = await $fetch<{ items: Record<string, unknown>[] } | Record<string, unknown>[]>(props.endpoint, { query: { page_size: 25, limit: 25, ...props.query, search: (props.modelValue || '').slice(0, 100) }, signal: controller.signal });
    if (run === sequence) { suggestions.value = (Array.isArray(result) ? result : result.items).flatMap(row => props.fields.map(key => typeof row[key] === 'string' ? row[key] as string : '')).filter(Boolean); error.value = ''; }
  } catch { if (run === sequence) error.value = 'Suchvorschläge sind gerade nicht verfügbar. Die Texteingabe bleibt möglich.'; }
}
watch(() => props.modelValue, () => { sequence++; controller?.abort(); clearTimeout(timer); suggestions.value = []; timer = setTimeout(load, 250); });
onBeforeUnmount(() => { sequence++; clearTimeout(timer); controller?.abort(); });
</script>
<template>
  <input v-bind="$attrs" :value="modelValue || ''" :list="id" :aria-describedby="error ? id + '-error' : undefined" maxlength="100" autocomplete="off" @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)" @focus="load">
  <datalist :id="id"><option v-for="value in available" :key="value" :value="value" /></datalist>
  <small v-if="error" :id="id + '-error'" role="status">{{ error }}</small>
</template>
