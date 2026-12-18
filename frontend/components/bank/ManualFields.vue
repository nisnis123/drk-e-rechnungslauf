<script setup lang="ts">
import { methods, type Manual } from '~/services/bankImport';
defineProps<{ expense: boolean }>();
const form = defineModel<Manual>({ required: true });
</script>

<template>
  <div class="bank-fields">
    <label class="form-field">Gegenpartei<input v-model="form.counterparty" maxlength="200" required></label>
    <label class="form-field">Zahlungsart<select v-model="form.payment_method"><option v-for="(label, key) in methods" :key="key" :value="key">{{ label }}</option></select></label>
    <label class="form-field">Auszugsreferenz<input v-model="form.reference" maxlength="200" required></label>
    <label class="form-field">Verwendungszweck<input v-model="form.description" maxlength="2000" required></label>
    <label v-if="expense" class="form-field basis">Bestehende Freigabe / Buchungsgrundlage<input v-model="form.authorization_reference" maxlength="1000" placeholder="z. B. Kontovertrag vom …" required></label>
  </div>
</template>

<style scoped>
.bank-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:12px}
.basis{grid-column:1/-1}
</style>
