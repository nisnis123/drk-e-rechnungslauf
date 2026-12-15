<template>
  <div class="workspace-sidebar">
    <div v-if="branding.hasLogo.value" class="sidebar-drk"><BrandLogo /></div>
    <NuxtLink to="/startseite" class="workspace-brand" @click="$emit('navigate')">
      <img src="/branding/rechnung.svg" width="44" height="44" alt="" >
      <span><strong>Rechnungsverwaltung</strong><small>{{ branding.organization.value || 'Gemeinsam im Verein.' }}</small></span>
    </NuxtLink>
    <nav aria-label="Hauptnavigation" class="workspace-navigation">
      <div v-for="group in groups" :key="group.label" class="workspace-nav-group">
        <h2 class="workspace-nav-title">{{ group.label }}</h2>
        <div v-for="section in group.sections" :key="section.label" class="workspace-nav-section">
          <h3 v-if="section.label" class="workspace-nav-section-title">{{ section.label }}</h3>
          <ul class="workspace-nav-items">
            <li v-for="item in section.items" :key="item.to">
              <NuxtLink
                :to="item.to" class="workspace-nav-link" :class="{ 'router-link-active': parentPage === item.to }"
                v-bind="parentPage === item.to ? { 'aria-current': 'location' } : {}" @click="$emit('navigate')">
                <AppIcon :name="item.icon" /><span>{{ item.label }}</span>
              </NuxtLink>
            </li>
          </ul>
        </div>
      </div>
    </nav>
    <div class="workspace-account">
      <NuxtLink to="/help" class="workspace-nav-link" @click="$emit('navigate')"><AppIcon name="help" /><span>Hilfe &amp; Abläufe</span></NuxtLink>
      <NuxtLink to="/profil" class="workspace-profile" @click="$emit('navigate')">
        <span class="workspace-avatar">{{ initials }}</span>
        <span><strong>{{ user?.fullName || user?.username || 'Mein Konto' }}</strong><small>Profil &amp; Berechtigungen</small></span>
      </NuxtLink>
      <button type="button" class="workspace-nav-link" @click="logout()"><AppIcon name="logout" /><span>Abmelden</span></button>
    </div>
  </div>
</template>
<script setup lang="ts">
defineEmits<{ navigate: [] }>();
const { groups, sectionTopic } = useNavigation();
const route = useRoute();
const parentPage = computed(() => route.path === '/rechnungen/zuordnungsregeln'
  ? '/rechnungen/Rechnungseingang' : sectionTopic.value?.to);
const branding = useBranding();
const { user, logout } = useAuth();
const initials = computed(() => (user.value?.fullName || user.value?.username || 'K')
  .split(' ').filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase());
</script>
<style scoped>
@media(min-width:768px) { .sidebar-drk { display:none!important; } }
.sidebar-drk { display:flex; justify-content:center; margin:-12px 0 18px; }
</style>
