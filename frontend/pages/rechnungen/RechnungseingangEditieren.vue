<template>
  <div>
    <Head><Title>{{ invoiceId ? 'Eingangsrechnung bearbeiten' : 'Neue Eingangsrechnung erfassen' }}</Title></Head>
    <LegacyInvoiceEditor v-if="invoiceId && route.query.legacy === '1'" :invoice-id="invoiceId" />
    <IncomingInvoiceEditor v-else />
  </div>
</template>

<script setup lang="ts">
import LegacyInvoiceEditor from '~/components/rechnungen/RechnungseingangEditieren.vue';
import IncomingInvoiceEditor from '~/components/rechnungen/IncomingInvoiceEditor.vue';
import { uuidFromQuery } from '~/utils/invoiceIds';

const route = useRoute();
const invoiceId = computed(() => uuidFromQuery(route.query.id));

definePageMeta({
  key: route => route.path + JSON.stringify(route.query),
  layout: 'default',
  middleware: 'auth',
});
</script>
