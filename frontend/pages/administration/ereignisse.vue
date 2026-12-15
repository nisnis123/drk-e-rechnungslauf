<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
await navigateTo('/auditprotokoll', { replace: true });
</script>
<template><p>Auditprotokoll wird geöffnet …</p></template>
