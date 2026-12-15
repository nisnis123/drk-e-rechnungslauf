<template><IncomingInvoiceEditor /></template>
<script setup lang="ts">
import IncomingInvoiceEditor from '~/components/rechnungen/IncomingInvoiceEditor.vue';
definePageMeta({ middleware: ['auth'], key: route => route.path + JSON.stringify(route.query) });
</script>
