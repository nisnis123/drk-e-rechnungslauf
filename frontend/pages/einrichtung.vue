<template><main class="setup-page"><AdminIdentitySettings setup /></main></template>
<script setup lang="ts">
definePageMeta({ layout: 'auth' });
</script>
<style scoped>
.setup-page { min-height:100dvh; padding:48px 24px; background:var(--surface-subtle); }
@media(max-width:600px) { .setup-page { padding:24px 16px; } }
</style>
