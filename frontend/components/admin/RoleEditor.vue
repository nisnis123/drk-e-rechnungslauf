<template>
  <form class="role-editor" @submit.prevent="emit('save', { roles: selected, confirm_admin: confirmAdmin })">
    <fieldset :disabled="busy">
      <legend>Zusätzliche Anwendungsrollen</legend>
      <label v-for="role in applicationRoles" :key="role.id">
        <input v-model="selected" type="checkbox" :value="role.id">
        <span><strong>{{ role.label }}</strong><small>{{ role.description }}</small></span>
      </label>
      <label v-if="selected.includes('admin') && !roles.includes('admin')" class="confirm-admin">
        <input v-model="confirmAdmin" type="checkbox" required>
        <span>Ich möchte dieser Identität bzw. Gruppe Administratorrechte erteilen.</span>
      </label>
      <div class="actions">
        <button class="primary-button" :disabled="busy">Rollen speichern</button>
        <button type="button" class="secondary-button" :disabled="busy" @click="emit('cancel')">Abbrechen</button>
      </div>
    </fieldset>
  </form>
</template>
<script setup lang="ts">
import { applicationRoles } from '~/utils/roles';
const props = defineProps<{ roles: string[]; busy: boolean }>();
const emit = defineEmits<{ save: [value: { roles: string[]; confirm_admin: boolean }]; cancel: [] }>();
const selected = ref([...props.roles]);
const confirmAdmin = ref(false);
</script>
<style scoped>
.role-editor { padding:20px; background:var(--surface-subtle); border:1px solid var(--line); border-radius:10px; }
fieldset { display:grid; gap:14px; min-width:0; }legend { font-weight:650; margin-bottom:16px; }
label { display:flex; align-items:flex-start; gap:12px; padding:8px 0; }input { flex-shrink:0; margin-top:3px; }
small { display:block; margin-top:4px; color:var(--muted); font-size:12px; }.actions { display:flex; gap:10px; flex-wrap:wrap; }
.confirm-admin { color:var(--accent-text); }
</style>
