<template>
  <div class="directory-layout">
    <section class="surface-card directory-list" :aria-label="label">
      <div class="directory-search"><slot name="search" /></div>
      <ul v-if="entries.length" class="directory-entries">
        <li v-for="entry in entries" :key="entry.id">
          <button type="button" :disabled="disabled" :aria-current="entry.id === selected ? 'true' : undefined" @click="select(entry.id)">
            <span><strong>{{ entry.name }}</strong><small v-if="entry.detail">{{ entry.detail }}</small></span>
            <span v-if="entry.status" class="directory-status" :class="{ suspended: entry.suspended }">{{ entry.status }}</span>
          </button>
        </li>
      </ul>
      <div class="directory-footer"><slot name="footer" /></div>
    </section>
    <div ref="detail" class="directory-detail"><slot /></div>
  </div>
</template>

<script setup lang="ts" generic="Id extends number | string">
defineProps<{
  label: string;
  disabled?: boolean;
  selected: Id | null;
  entries: { id: Id; name: string; detail?: string; status?: string; suspended?: boolean }[];
}>();
const emit = defineEmits<{ select: [id: Id] }>();
const detail = ref<HTMLElement>();
async function select(id: Id) {
  emit('select', id);
  if (window.matchMedia('(max-width: 820px)').matches) {
    await nextTick();
    detail.value?.scrollIntoView({ block: 'start' });
  }
}
</script>

<style scoped>
.directory-layout { display: grid; grid-template-columns: minmax(260px, 1fr) minmax(0, 2fr); align-items: start; gap: 20px; }
.directory-list { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; overflow: hidden; }
.directory-search, .directory-footer { padding: 16px 20px; }
.directory-entries { margin: 0; padding: 0; list-style: none; overflow: auto; }
.directory-entries li { border-top: 1px solid var(--line); }
.directory-entries button { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; padding: 14px 16px; min-height: 62px; border-inline-start: 4px solid transparent; text-align: start; }
.directory-entries button:hover { background: var(--surface-subtle); }
.directory-entries button[aria-current] { border-inline-start-color: var(--accent); background: var(--surface-subtle); }
.directory-entries strong, .directory-entries small { display: block; overflow-wrap: anywhere; }
.directory-entries small { margin-top: 4px; color: var(--muted); }
.directory-status { font-size: 12px; padding: 4px 8px; border-radius: 6px; white-space: nowrap; color: var(--muted); background: var(--surface-subtle); }
.directory-status.suspended { color: var(--danger-text); }
.directory-footer { display: grid; gap: 12px; border-top: 1px solid var(--line); }
.directory-detail { min-width: 0; }
@media (min-width: 821px) {
  .directory-list, .directory-detail { max-height: min(72dvh, 980px); }
  .directory-detail { overflow: auto; }
}
@media (max-width: 820px) {
  .directory-layout { grid-template-columns: 1fr; }
  .directory-entries { max-height: 45vh; overflow: auto; }
  .directory-detail { scroll-margin-top: 16px; }
}
</style>
