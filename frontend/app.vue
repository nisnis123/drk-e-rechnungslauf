// app.vue

<template>
  <NuxtLayout>
    <NuxtPage />
  </NuxtLayout>
  <AppActivity />
</template>

<script setup lang="ts">
import { onMounted } from 'vue';
import { useAuth } from '~/composables/useAuth';
import { brandStyle } from '~/utils/brandColors';
const branding = useBranding();
useHead({ htmlAttrs: { style: computed(() => brandStyle(branding.settings.value?.accent_color)) }, bodyAttrs: { 'data-drk-branding': computed(() => String(branding.enabled.value)) } });

// KORREKTUR: Die Initialisierung darf nicht mit `await` die App blockieren.
// Sie wird in `onMounted` verschoben, um sicherzustellen, dass sie nur im Client
// ausgeführt wird, nachdem die App-Struktur bereits geladen ist.
onMounted(async () => {
  void branding.load().catch(() => { /* The neutral shell remains usable during an outage. */ });
  const { initAuth } = useAuth();
  // Initialisiert den Auth-Status aus den Cookies, sobald die App im Browser gestartet ist.
  await initAuth();
});
</script>
