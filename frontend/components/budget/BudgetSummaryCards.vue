<template>
  <div class="grid grid-cols-2 md:grid-cols-5 gap-4">
    <div class="bg-white rounded-lg shadow p-4">
      <p class="text-sm text-mittelgrau">Gesamtbudget</p>
      <p class="text-xl font-bold text-black">{{ formatEuro(totalBudget) }}</p>
    </div>
    <div class="bg-white rounded-lg shadow p-4">
      <p class="text-sm text-mittelgrau">Verfügbar</p>
      <p class="text-xl font-bold text-green-700">{{ formatEuro(totalAvailable) }}</p>
    </div>
    <div class="bg-white rounded-lg shadow p-4">
      <p class="text-sm text-mittelgrau">Verwendet</p>
      <p class="text-xl font-bold text-blue-700">{{ formatEuro(totalUsed) }}</p>
      <p class="mt-1 text-xs text-mittelgrau">Bezahlt und reserviert</p>
    </div>
    <div class="bg-white rounded-lg shadow p-4">
      <p class="text-sm text-mittelgrau">Einnahmen · bezahlt</p>
      <p class="text-xl font-bold text-purple-700">{{ formatEuro(totalIncoming) }}</p>
      <p class="mt-1 text-xs text-mittelgrau">Zusätzlich offen: {{ formatEuro(totalOutstanding) }}</p>
    </div>
    <div class="bg-white rounded-lg shadow p-4">
      <p class="text-sm text-mittelgrau">Überschrittene Budgets</p>
      <p class="text-xl font-bold text-red-700">{{ overdueCount }}</p>
    </div>
  </div>
</template>
  
<script setup lang="ts">

defineProps<{
  totalBudget: number;
  totalAvailable: number;
  totalUsed: number;
  totalIncoming: number;
  totalOutstanding: number;
  overdueCount: number;
}>()
  
const formatEuro = (value: number) => {
  return value.toLocaleString('de-DE', {
    style: 'currency',
    currency: 'EUR',
    minimumFractionDigits: 2
  })
}
</script>
