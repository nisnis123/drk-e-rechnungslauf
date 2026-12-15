<template>
  <div class="group-members">
    <p v-if="!members.length" class="empty-members">Keine Mitglieder synchronisiert.</p>
    <template v-else>
      <p class="members-label">Mitglieder</p>
      <ul class="members" aria-label="Gruppenmitglieder">
        <li v-for="member in visibleMembers" :key="member.id" class="member" :title="member.username">
          {{ member.name }}<span v-if="!member.active" class="inactive"> · inaktiv</span>
        </li>
      </ul>
      <button v-if="members.length > previewLimit" type="button" class="toggle-members" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? 'Weniger anzeigen' : `+ ${members.length - previewLimit} weitere anzeigen` }}
      </button>
    </template>
  </div>
</template>

<script setup lang="ts">
import type { GroupMember } from '~/types/groupMember';

const props = defineProps<{ members: GroupMember[] }>();
const previewLimit = 4;
const expanded = ref(false);
const visibleMembers = computed(() => expanded.value ? props.members : props.members.slice(0, previewLimit));
</script>

<style scoped>
.group-members { min-width:0; margin-top:10px; font-size:12px; }
.members-label,.empty-members { margin:0; color:var(--muted); }
.members-label { margin-bottom:6px; }
.members { display:flex; flex-wrap:wrap; gap:6px; list-style:none; padding:0; margin:0; }
.member { max-width:100%; padding:4px 8px; border:1px solid var(--line); border-radius:6px; background:var(--surface-subtle); overflow-wrap:anywhere; }
.inactive { color:var(--muted); }
.toggle-members { margin-top:4px; padding:6px 0; border:0; background:none; color:var(--accent-text); font:inherit; text-align:left; cursor:pointer; }
.toggle-members:hover { text-decoration:underline; }
.toggle-members:focus-visible { outline:2px solid var(--accent-text); outline-offset:2px; border-radius:3px; }
</style>
