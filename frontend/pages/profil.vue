<template>
  <div class="workspace-page profile-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Mein Konto</p><h1 class="page-title">Profil &amp; Berechtigungen</h1></div>
      <template #description><p class="page-description">Ihre Kontodaten und Ihr aktueller Zugriff auf die Rechnungsverwaltung.</p></template>
    </WorkspacePageHeader>
    <div v-if="pending" role="status" class="loading-state">Profil wird geladen …</div>
    <div v-else-if="error" role="alert" class="error-box">Das Profil konnte nicht geladen werden. <button class="secondary-button" @click="refresh()">Erneut versuchen</button></div>
    <template v-else-if="data">
      <section class="surface-card profile-card">
        <h2 class="section-title">Persönliche Angaben</h2>
        <dl><div><dt>Name</dt><dd>{{ [data.first_name, data.last_name].filter(Boolean).join(' ') || 'Nicht hinterlegt' }}</dd></div><div><dt>Benutzername</dt><dd>{{ data.username }}</dd></div><div><dt>E-Mail</dt><dd>{{ data.email || 'Nicht hinterlegt' }}</dd></div><div><dt>Kontostatus</dt><dd>{{ data.is_active ? 'Aktiv' : 'Deaktiviert' }}</dd></div></dl>
        <p class="subtle">Ihre Administration und der eingerichtete Anmeldedienst verwalten diese Angaben.</p>
      </section>
      <section class="surface-card profile-card">
        <h2 class="section-title">Zugriffsrechte</h2>
        <ul class="role-list"><li v-for="role in access?.roles || []" :key="role"><strong>{{ roleLabels[role]?.title || role }}</strong><p>{{ roleLabels[role]?.description }}</p></li><li v-if="!access?.roles.length"><strong>Mitglied</strong><p>Der Zugriff ergibt sich aus Ihren Organisationszuordnungen.</p></li></ul>
        <p class="subtle">{{ access?.finance_org_ids.length || 0 }} Organisationseinheiten mit Finanzzugriff · {{ access?.organization_ids.length || 0 }} sichtbare Organisationseinheiten</p>
        <NuxtLink v-if="can('organization.read')" to="/organisationseinheit/Organisationseinheit" class="secondary-button">Zuständigkeiten ansehen <AppIcon name="arrow" /></NuxtLink>
      </section>
      <NotificationSettings />
      <button type="button" class="secondary-button" @click="logout()"><AppIcon name="logout" /> Abmelden</button>
    </template>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
const { logout } = useAuth();
const { access, can } = useAccess();
const api = useApi();
const { data, pending, error, refresh } = await useAsyncData('my-profile', () => api.get<{
  username: string; first_name?: string; last_name?: string; email?: string; is_active: boolean;
}>('/api/v1/users/me'));
const roleLabels: Record<string, { title: string; description: string }> = {
  admin: { title: 'Administration', description: 'Konfiguration, Benutzer und Organisationszuordnungen. Ein Rechnungszugriff entsteht durch zusätzliche Rollen oder Zuordnungen.' },
  treasurer: { title: 'Kasse', description: 'Rechnungen und Budgets im gesamten Verein. Eingänge und Fremdwährungen unterliegen dem Vier-Augen-Prinzip. Eigene EUR-Ausgänge können direkt versendet werden.' },
  secretary: { title: 'Sekretariat', description: 'Rechnungen erfassen und bearbeiten, Budgets und Organisationsstruktur lesen.' },
  org_reader: { title: 'Organisationsleser', description: 'Organisationsstruktur lesen. Keine zusätzliche Finanzberechtigung.' },
  org_editor: { title: 'Organisationsbearbeiter', description: 'Organisationsstruktur pflegen. Keine zusätzliche Finanzberechtigung oder Benutzerzuordnung.' },
};
</script>
<style scoped>
.profile-card{padding:28px;margin-bottom:22px}.profile-card dl{display:grid;grid-template-columns:1fr 1fr;gap:22px;margin:24px 0}.profile-card dt{font-size:11px;color:var(--muted);margin-bottom:6px}.profile-card dd{margin:0;font-size:14px;font-weight:550;overflow-wrap:anywhere}.role-list{padding:0;list-style:none;margin:22px 0}.role-list li{padding:14px 0;border-bottom:1px solid var(--line)}.role-list strong{font-size:13px}.role-list p{color:var(--muted);font-size:12px;line-height:1.7;margin:6px 0}.profile-card>.secondary-button{margin-top:12px}
@media(max-width:600px){.profile-card{padding:22px}.profile-card dl{grid-template-columns:1fr}}
</style>
