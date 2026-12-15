<script setup lang="ts">
defineProps<{ marker?: boolean }>();
</script>
<template>
  <div class="chart-legend" aria-label="Legende">
    <span><i class="income" /> Einnahmen bezahlt</span><span><i class="expense" /> Ausgaben bezahlt</span><span><i class="open" /> Offene Rechnungen</span><span v-if="marker"><i class="marker" /> Plangrenze bei Überschreitung</span>
  </div>
</template>
<style scoped>
.chart-legend{display:flex;flex-wrap:wrap;gap:10px 20px;color:var(--muted);font-size:12px}.chart-legend span{display:inline-flex;align-items:center;gap:7px}.chart-legend i{display:inline-block;width:13px;height:13px;border-radius:3px;flex-shrink:0}.income{background:var(--success-text)}.expense{background:var(--danger-text)}.open{border:1px solid var(--muted);background:repeating-linear-gradient(135deg,transparent 0,transparent 3px,var(--muted) 3px,var(--muted) 4px)}.chart-legend .marker{width:2px;height:16px;background:var(--heading);border-radius:0;margin:0 5px}
</style>
