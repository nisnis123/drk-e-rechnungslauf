<template>
  <section class="payment-choice">
    <label class="check"><input type="checkbox" :checked="modelValue === 'direct_debit'" @change="$emit('update:modelValue', ($event.target as HTMLInputElement).checked ? 'direct_debit' : 'transfer')"> <strong>Lieferant zieht den Betrag automatisch per Lastschrift ein</strong></label>
    <p v-if="hint" class="notice" role="status">Lastschrift automatisch vorgeschlagen: {{ hint }} Die Auswahl kann geändert werden.</p>
    <p class="subtle">{{ modelValue === 'direct_debit' ? 'Für die Kasse: keine Überweisung. Nach der Freigabe erscheint die Rechnung zur Kenntnis. Bei Ablehnung erhält die Kasse die Aufgabe „Lastschrift blockieren“.' : 'Die Kasse erhält nach der Freigabe die Zahlungsaufgabe.' }}</p>
  </section>
</template>
<script setup lang="ts">
defineProps<{ modelValue: 'transfer' | 'direct_debit'; hint?: string | null }>();
defineEmits<{ 'update:modelValue': [value: 'transfer' | 'direct_debit'] }>();
</script>
<style scoped>
.payment-choice{padding:16px;border:1px solid var(--line);border-radius:10px;margin:20px 0;background:var(--surface-subtle)}p{margin:12px 0 0}
</style>
