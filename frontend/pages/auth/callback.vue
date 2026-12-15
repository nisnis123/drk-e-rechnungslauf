<template><p>Bitte die Anmeldung erneut starten.</p></template>
<script setup lang="ts">
definePageMeta({ layout: 'auth' });
await navigateTo('/login?error=anmeldung', { replace: true });
</script>
