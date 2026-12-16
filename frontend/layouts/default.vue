<template>
  <div class="workspace-shell">
    <a class="skip-link" href="#main-content">Zum Inhalt springen</a>
    <aside class="workspace-desktop-nav"><NavBar :counts="counts" /></aside>
    <header class="workspace-mobile-header">
      <NuxtLink to="/startseite" aria-label="Rechnungsverwaltung – Übersicht"><BrandLogo v-if="branding.hasLogo.value" compact /><img v-else src="/branding/rechnung.svg" width="34" height="34" alt="" ><strong>{{ branding.hasLogo.value ? 'Rechnungen' : 'Rechnungsverwaltung' }}</strong></NuxtLink>
      <button ref="menuButton" type="button" class="icon-button" aria-label="Menü öffnen" aria-controls="mobile-menu" :aria-expanded="menuOpen" @click="openMenu"><AppIcon name="menu" /></button>
    </header>
    <dialog id="mobile-menu" ref="dialog" class="workspace-mobile-dialog" aria-label="Hauptmenü" @close="menuOpen = false" @click="closeOnBackdrop">
      <button type="button" class="icon-button workspace-close-menu" aria-label="Menü schließen" @click="closeMenu"><AppIcon name="close" /></button>
      <NavBar :counts="counts" @navigate="closeMenu" />
    </dialog>
    <main id="main-content" tabindex="-1" class="workspace-content">
      <slot />
    </main>
  </div>
</template>
<script setup lang="ts">
const route = useRoute();
const branding = useBranding();
const counts = useNavigationCounts();
const dialog = ref<HTMLDialogElement>();
const menuButton = ref<HTMLButtonElement>();
const menuOpen = ref(false);
const openMenu = () => { dialog.value?.showModal(); menuOpen.value = true; };
const closeMenu = () => { dialog.value?.close(); menuOpen.value = false; menuButton.value?.focus(); };
const closeOnBackdrop = (event: MouseEvent) => { if (event.target === dialog.value) closeMenu(); };
watch(() => route.fullPath, () => { if (menuOpen.value) closeMenu(); });
onUnmounted(() => dialog.value?.close());
</script>
