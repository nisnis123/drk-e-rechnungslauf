<script setup lang="ts">
import type { IssuedCredit } from '~/types/invoiceCorrection';

const props = defineProps<{ invoiceId: string; credit: IssuedCredit; label?: string }>();
const open = ref(false);
const url = computed(() => `/api/v1/invoice-corrections/invoice/${props.invoiceId}/credit/${props.credit.id}`);
</script>

<template>
  <button type="button" class="secondary-button" @click="open = true">{{ label || 'PDF ansehen' }}</button>
  <RechnungenInvoicePreviewDialog
    v-if="open" :title="`${credit.kind === 'storno' ? 'Stornorechnung' : 'Teilgutschrift'} ${credit.number}`" :pdf-url="`${url}/pdf`" :pdf-name="credit.file_name"
    :xml-url="`${url}/xml`" :xml-name="credit.xml_name" close-label="Schließen" @close="open = false" />
</template>
