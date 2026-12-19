<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
</script>
<template>
  <div class="workspace-page">
    <WorkspacePageHeader>
      <h1 class="page-title">Weitere Rechnungseinstellungen</h1>
      <template #description><p class="page-description">Änderungen werden sofort gespeichert und brauchen keine Prozesssignatur.</p></template>
    </WorkspacePageHeader>
    <div class="invoice-settings">
      <AdminBudgetYearSetting/>
      <AdminSelfBillingSetting/>
    </div>
  </div>
</template>
<style scoped>
.invoice-settings { display:grid; gap:24px; }
.invoice-settings :deep(.notice) { color:var(--success-text); background:var(--success-bg); border:1px solid var(--success-line); border-radius:8px; padding:10px 14px; font-size:14px; width:fit-content }
.invoice-settings :deep([role=status]:empty) { display:none }
</style>
