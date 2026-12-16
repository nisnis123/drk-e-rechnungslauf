<script setup lang="ts">
import type { JournalBudget } from '~/services/budgetService';

defineProps<{ budget?: JournalBudget | null }>();
</script>

<template>
  <span v-if="budget" class="journal-budget">
    <NuxtLink
      :to="'/budget/buchungen?budget=' + budget.id"
      :aria-label="budget.name + ' – Buchungsübersicht öffnen'" title="Buchungsübersicht öffnen">
      {{ budget.name }}&nbsp;<AppIcon name="arrow" />
    </NuxtLink>
    <BudgetMonitoringBadge v-if="budget.monitoring" :value="budget.monitoring" />
  </span>
  <slot v-else />
</template>

<style scoped>
.journal-budget { display:flex; flex-wrap:wrap; align-items:center; gap:6px 12px; min-width:0; }
.journal-budget a { min-width:0; color:var(--accent-text); font-weight:600; text-decoration:underline; text-underline-offset:3px; overflow-wrap:anywhere; }
.journal-budget a:hover { text-decoration-thickness:2px; }
.journal-budget svg { display:inline-block; vertical-align:middle; width:16px; height:16px; }
</style>
