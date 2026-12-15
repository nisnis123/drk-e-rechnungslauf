<template>
  <div v-if="validation.issues.value.length" :ref="validation.setSummary" class="error-box invoice-form-errors" tabindex="-1" role="alert">
    <h3>Bitte die folgenden Angaben prüfen</h3>
    <ul>
      <li v-for="issue in validation.issues.value" :id="issue.id" :key="issue.id">
        <button v-if="issue.control" type="button" class="text-button" @click="validation.focus(issue)">{{ issue.label || 'Zum Feld' }}</button>
        <strong v-else-if="issue.label">{{ issue.label }}</strong>
        <span>{{ issue.message }}</span>
      </li>
    </ul>
  </div>
</template>
<script setup lang="ts">
import type { useInvoiceFormValidation } from '~/composables/useInvoiceFormValidation';
defineProps<{ validation: ReturnType<typeof useInvoiceFormValidation> }>();
</script>
<style scoped>
.invoice-form-errors{margin-top:16px}.invoice-form-errors h3{font-size:15px;margin:0 0 8px}.invoice-form-errors ul{padding-left:20px;margin:0}.invoice-form-errors li{margin:4px 0}.invoice-form-errors .text-button{padding:0;text-align:left;color:inherit;text-decoration:underline;font-weight:650}.invoice-form-errors li strong,.invoice-form-errors li button{margin-inline-end:7px}
</style>
