<template>
  <section v-if="Object.keys(corrections || {}).length" class="notice" aria-label="Änderungen gegenüber dem Original">
    <strong>Angaben gegenüber dem Original geändert</strong>
    <p>Die folgenden Werte werden für die Bearbeitung verwendet. Das Original bleibt erhalten; die Änderungen werden im Verlauf dokumentiert.</p>
    <ul><li v-for="(change, key) in corrections" :key="key"><strong>{{ labels[key] || key }}:</strong> {{ display(change.original) }} → <strong>{{ display(change.value) }}</strong></li></ul>
  </section>
</template>
<script setup lang="ts">
import type { SourceCorrections } from '~/utils/incomingCorrections';
import { intakeLabels } from '~/utils/incomingValidation';
defineProps<{ corrections?: SourceCorrections | null }>();
const labels: Record<string, string> = { ...intakeLabels, total_net_amount: 'Nettobetrag', total_tax_amount: 'Umsatzsteuer', payment_terms: 'Zahlungsbedingungen', discount_percentage: 'Skonto in Prozent', discount_days: 'Skontofrist in Tagen', bic: 'BIC', account_name: 'Kontoinhaber', bank_name: 'Bank' };
const display = (value: unknown) => value == null || value === '' ? 'Nicht hinterlegt' : String(value);
</script>
<style scoped>
p{margin:8px 0}ul{padding-left:20px;margin:8px 0}li{overflow-wrap:anywhere;line-height:1.7}
</style>
