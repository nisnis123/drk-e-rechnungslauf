<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">E-Mail-Benachrichtigungen</h1></div>
      <template #description><p class="page-description">Versandintervalle und persönliche Auswahl für interne E-Mails steuern.</p></template>
    </WorkspacePageHeader>
    <NotificationSettings v-if="can('system.manage')" admin />
    <p v-else class="error-box">Diese Einstellungen sind der Administration vorbehalten.</p>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
const { can } = useAccess();
</script>
