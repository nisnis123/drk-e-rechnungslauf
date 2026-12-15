<template>
  <span v-if="light || dark" class="brand-logo" :class="{ compact, 'light-only': !dark, 'dark-only': !light }">
    <picture><source media="screen and (prefers-color-scheme: dark)" :srcset="dark || light || undefined" ><img :src="light || dark || undefined" :alt="altText" width="1133" height="375" ></picture>
    <img class="preview-light-logo" :src="light || dark || undefined" :alt="altText" width="1133" height="375" >
    <img class="preview-dark-logo" :src="dark || light || undefined" :alt="altText" width="1133" height="375" >
  </span>
</template>
<script setup lang="ts">
const props = withDefaults(defineProps<{ compact?: boolean; drkBranding?: boolean; lightUrl?: string | null; darkUrl?: string | null; name?: string }>(), { drkBranding: undefined, lightUrl: undefined, darkUrl: undefined, name: undefined });
const branding = useBranding();
const drk = computed(() => props.drkBranding ?? branding.enabled.value);
const light = computed(() => drk.value ? '/branding/drk-light.png' : props.lightUrl !== undefined ? props.lightUrl : branding.settings.value?.logo_light_url);
const dark = computed(() => drk.value ? '/branding/drk-dark.png' : props.darkUrl !== undefined ? props.darkUrl : branding.settings.value?.logo_dark_url);
const altText = computed(() => drk.value ? 'Deutsches Rotes Kreuz' : props.name || branding.settings.value?.organization_name || 'Organisationslogo');
</script>
<style>
.brand-logo { display:inline-flex; align-items:center; justify-content:center; flex-shrink:0; padding:16px; border-radius:8px; max-width:100%; background:transparent; }
.brand-logo img { display:block; width:144px; height:auto; max-height:90px; object-fit:contain; }.brand-logo.compact { padding:8px; }.brand-logo.compact img { width:90px; max-height:44px; }
.brand-logo .preview-light-logo,.brand-logo .preview-dark-logo { display:none; }.brand-logo.dark-only:not(.light-only) { background:#16272f; }
@media screen and (prefers-color-scheme:dark) { .brand-logo.light-only:not(.dark-only) { background:#fff; }.brand-logo.dark-only:not(.light-only) { background:transparent; } }
[data-preview-theme=light] .brand-logo picture,[data-preview-theme=dark] .brand-logo picture { display:none; }
[data-preview-theme=light] .brand-logo .preview-light-logo,[data-preview-theme=dark] .brand-logo .preview-dark-logo { display:block; }
[data-preview-theme=light] .brand-logo { background:transparent; }[data-preview-theme=light] .brand-logo.dark-only { background:#16272f; }
[data-preview-theme=dark] .brand-logo { background:transparent; }[data-preview-theme=dark] .brand-logo.light-only { background:#fff; }
</style>
