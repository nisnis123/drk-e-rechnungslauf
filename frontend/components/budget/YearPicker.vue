<script setup lang="ts">
defineProps<{ years: number[]; disabled?: boolean }>();
const year = defineModel<number>({ required: true });
</script>

<template>
  <span class="page-title year-picker">
    <select v-model.number="year" aria-label="Geschäftsjahr" :disabled="disabled">
      <option v-for="y in years" :key="y" :value="y">{{ y }}</option>
    </select>
    <AppIcon name="chevron" />
  </span>
</template>

<style scoped>
.year-picker{display:inline-flex;position:relative;align-items:center}
.year-picker select{appearance:none;-webkit-appearance:none;font:inherit;font-size:inherit!important;letter-spacing:inherit;color:inherit;background:transparent;border:0;border-radius:6px;padding:0 .8em 0 0;cursor:pointer}
.year-picker select:enabled:hover,.year-picker select:focus-visible{background:var(--surface-subtle)}
.year-picker select:disabled{cursor:default}
.year-picker svg{position:absolute;right:0;width:.7em;height:.7em;pointer-events:none}
.year-picker option{font:initial;color:var(--text);background:var(--surface)}
</style>
