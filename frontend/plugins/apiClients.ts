import { ApiClient } from '~/composables/useApi';

export default defineNuxtPlugin(async nuxtApp => {
  nuxtApp.provide('api', new ApiClient(import.meta.client ? '' : useRuntimeConfig().apiInternalUrl, $fetch));
  if (import.meta.client) await useAuth().initAuth();
});
