<template>
  <main>
    <LoginScene :drk-branding="branding.enabled.value" :background-url="branding.background.value" :busy="busy">
      <p v-if="error" class="login-error" role="alert">{{ error }}</p>
      <template v-if="auth.isAuthenticated.value">
        <NuxtLink class="login-button login-button-primary" :to="returnTo">Zum Arbeitsplatz <AppIcon name="arrow" /></NuxtLink>
        <button class="login-button" :disabled="busy" @click="signOut">Abmelden</button>
      </template>
      <template v-else-if="status?.configured">
        <button class="login-button login-button-primary" :disabled="busy" @click="signIn">
          {{ busy ? 'Anmeldung wird geöffnet …' : `Mit ${status.provider?.label} anmelden` }}
          <AppIcon name="arrow" />
        </button>
        <p class="login-note">Die Anmeldung erfolgt über den Anmeldedienst Ihres Vereins.</p>
      </template>
      <template v-else-if="status">
        <p>Diese Installation ist noch nicht eingerichtet.</p>
        <NuxtLink v-if="status.setup_available" to="/einrichtung" class="login-button login-button-primary">Installation einrichten</NuxtLink>
        <p v-else class="login-error">Bitte die Serveradministration kontaktieren, um die Ersteinrichtung freizuschalten.</p>
      </template>
      <p v-else-if="!error" role="status">Anmeldung wird geladen …</p>
      <button v-if="error && !status" class="login-button" @click="load">Erneut versuchen</button>
    </LoginScene>
  </main>
</template>
<script setup lang="ts">
import { notificationReturnTo } from '~/utils/notificationReturnTo';
definePageMeta({ layout: 'auth' });
const auth = useAuth();
const branding = useBranding();
const route = useRoute();
const returnTo = computed(() => notificationReturnTo(route.query.returnTo));
interface LoginStatus { configured: boolean; setup_available: boolean; provider: { label: string } | null }
const status = ref<LoginStatus | null>(null);
const error = ref(route.query.error ? 'Die Anmeldung konnte nicht abgeschlossen werden. Bitte erneut versuchen. Falls das Konto noch nicht freigeschaltet ist, wenden Sie sich an die Vereinsadministration.' : '');
const busy = ref(false);
async function load() {
  if (!route.query.error) error.value = '';
  try { status.value = await $fetch<LoginStatus>('/api/v1/auth/status'); }
  catch { error.value = 'Der Anmeldedienst konnte nicht geladen werden.'; }
}
async function signIn() {
  busy.value = true; error.value = '';
  try { await auth.login(returnTo.value); }
  catch { error.value = 'Die Anmeldung ist gerade nicht erreichbar. Bitte erneut versuchen.'; busy.value = false; }
}
async function signOut() {
  busy.value = true;
  try { await auth.logout(); }
  catch { error.value = 'Abmelden fehlgeschlagen. Bitte erneut versuchen.'; }
  finally { busy.value = false; }
}
onMounted(load);
</script>
