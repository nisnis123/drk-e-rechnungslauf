<template>
  <RechnungenSelfBillingEditor v-if="selfBilling && options?.can_create" :options="options" />
  <div v-else-if="selfBilling" class="workspace-page">
    <WorkspacePageHeader>
      <h1 class="page-title">Gutschrift nach § 14 UStG</h1>
      <template #actions><NuxtLink class="secondary-button" to="/rechnungen/NeueRechnung">Zur Rechnungserstellung</NuxtLink></template>
    </WorkspacePageHeader>
    <p v-if="loading" role="status">Berechtigung wird geprüft …</p>
    <p v-else role="alert">{{ error || 'Eigenständige Gutschriften sind für Ihre Rolle nicht freigeschaltet.' }}</p>
  </div>
  <RechnungenNeueRechnung v-else :show-self-billing="!!options?.can_create" />
</template>
<script setup lang="ts">
import type { SelfBillingOptions } from '~/types/selfBilling';

definePageMeta({ key: route => route.path + JSON.stringify(route.query) });
const route = useRoute();
const api = useApi();
const selfBilling = computed(() => route.query.beleg === 'gutschrift' && !route.query.id);
const options = ref<SelfBillingOptions>();
const loading = ref(true);
const error = ref('');
onMounted(async () => {
  try { options.value = await api.get<SelfBillingOptions>('/api/v1/self-billing/options'); }
  catch { error.value = 'Die Berechtigung konnte nicht geprüft werden. Bitte laden Sie die Seite erneut.'; }
  finally { loading.value = false; }
});
</script>
