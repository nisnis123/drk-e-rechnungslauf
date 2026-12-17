<script setup lang="ts">
import { computed } from 'vue';
import type { DiscountDeadline } from '~/services/invoiceService';
import { invoiceDate, invoiceQuantity } from '~/utils/invoiceDisplay';

const props = defineProps<{ deadlines: DiscountDeadline[]; today: string }>();

// The API orders alternatives by deadline. Only show a past date once all tiers have expired.
const visible = computed(() => {
  const active = props.deadlines.filter(tier => tier.deadline >= props.today);
  return (active.length ? active : props.deadlines.slice(-1)).map(tier => ({
    ...tier,
    // Both ISO calendar dates parse at UTC midnight, even across a daylight saving change.
    days: (Date.parse(tier.deadline) - Date.parse(props.today)) / 86_400_000,
  }));
});
</script>

<template>
  <div class="discount-deadlines">
    <small
      v-for="(tier, index) in visible" :key="index" class="discount-deadline"
      :class="{ expired: tier.days < 0, today: tier.days === 0, soon: tier.days > 0 && tier.days <= 3 }">
      <strong>{{ invoiceQuantity(tier.percent) }} % Skonto</strong>
      <time :datetime="tier.deadline">bis {{ invoiceDate(tier.deadline) }}</time>
      <span v-if="tier.days < 0">Abgelaufen</span>
      <span v-else-if="tier.days === 0">Nur noch heute</span>
      <span v-else-if="tier.days === 1">Bis morgen</span>
      <span v-else-if="tier.days <= 3">Noch {{ tier.days }} Tage</span>
    </small>
  </div>
</template>

<style scoped>
.discount-deadlines { display:grid; gap:4px; margin-top:5px; }
.discount-deadline { display:grid; width:fit-content; padding:4px 7px; border-radius:6px; font-size:12px; line-height:1.4; font-variant-numeric:tabular-nums; background:var(--success-bg); color:var(--success-text); }
.discount-deadline time { white-space:nowrap; }
.discount-deadline span { font-weight:600; }
.soon { background:var(--warning-bg); color:var(--warning-text); }
.today { background:var(--danger-bg); color:var(--danger-text); }
.expired { color:var(--muted); background:var(--surface-subtle); }
@media (max-width:767px) { .discount-deadlines { justify-items:end; } }
</style>
