<template>
  <li class="tree-node" :class="{ 'deep-node': depth >= 4 }">
    <div class="node-card" :class="{ 'root-card': depth === 0, 'search-match': searching && node.matched }">
      <button v-if="node.children.length" type="button" class="branch-toggle" :aria-expanded="expanded" :aria-controls="childrenId" :aria-label="`${node.name}: Untereinheiten ${expanded ? 'einklappen' : 'ausklappen'}`" @click="$emit('toggle', node.id)">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" :class="{ expanded }"><path d="m9 5 7 7-7 7" /></svg>
      </button>
      <span v-else class="leaf-symbol" aria-hidden="true"><AppIcon name="organization" /></span>
      <div class="node-info">
        <component :is="'h' + Math.min(depth + 2, 6)" class="node-title">{{ node.name }}</component>
        <p v-if="depth >= 4" class="node-path">{{ node.full_path }}</p>
        <p v-if="node.description" class="node-description">{{ node.description }}</p>
        <div v-if="node.children.length || node.is_archived || node.voted || node.contextOnly" class="node-meta">
          <span v-if="node.children.length">{{ node.children.length }} {{ node.children.length === 1 ? 'Untereinheit' : 'Untereinheiten' }}{{ searching ? ' im Suchergebnis' : '' }}</span>
          <span v-if="node.is_archived" class="badge">Archiviert</span>
          <span v-if="node.voted" class="badge">Gewähltes Gremium</span>
          <span v-if="node.contextOnly" class="context-label">Zur Einordnung</span>
        </div>
      </div>
      <div class="node-actions">
        <button type="button" class="secondary-button" :aria-label="`Zuständigkeiten für ${node.name}`" @click="$emit('members', node)">Zuständigkeiten</button>
        <button v-if="canManage" type="button" class="secondary-button" :aria-label="`${node.name} bearbeiten`" :disabled="saving" @click="$emit('edit', node)">Bearbeiten</button>
        <button v-if="canManage" type="button" class="text-button" :disabled="saving" @click="$emit('archive', node)">{{ node.is_archived ? 'Reaktivieren' : 'Archivieren' }}</button>
      </div>
    </div>
    <ul v-if="node.children.length" v-show="expanded" :id="childrenId" class="node-children" :aria-label="`Untereinheiten von ${node.name}`">
      <OrgUnitTreeItem v-for="child in node.children" :key="child.id" :node="child" :depth="depth + 1" :collapsed="collapsed" :can-manage="canManage" :saving="saving" :searching="searching" @toggle="$emit('toggle', $event)" @members="$emit('members', $event)" @edit="$emit('edit', $event)" @archive="$emit('archive', $event)" />
    </ul>
  </li>
</template>
<script setup lang="ts">
import type { OrgUnit } from '~/services/orgUnitService';
import type { VisibleOrgUnit } from '~/utils/organizationTree';
const props = defineProps<{ node: VisibleOrgUnit; depth: number; collapsed: ReadonlySet<number>; canManage: boolean; saving: boolean; searching: boolean }>();
defineEmits<{ toggle: [id: number]; members: [unit: OrgUnit]; edit: [unit: OrgUnit]; archive: [unit: OrgUnit] }>();
const childrenId = useId();
const expanded = computed(() => !props.collapsed.has(props.node.id));
</script>
<style scoped>
.tree-node { position:relative; min-width:0; list-style:none; }
.tree-node + .tree-node { margin-top:12px; }
.node-card { display:grid; grid-template-columns:44px minmax(0,1fr) auto; align-items:center; gap:12px; padding:16px; border:1px solid var(--line); border-radius:12px; background:var(--surface); position:relative; }
.root-card { background:var(--surface-subtle); border-color:var(--line); }
.search-match { border-color:var(--accent); box-shadow:inset 3px 0 var(--accent); }
.branch-toggle,.leaf-symbol { display:grid; place-items:center; width:44px; height:44px; border-radius:9px; color:var(--muted); }
.branch-toggle { border:1px solid var(--line); background:var(--surface); }.branch-toggle:hover { background:var(--surface-subtle); }.leaf-symbol { background:var(--surface-subtle); }
.branch-toggle svg,.leaf-symbol svg { width:20px; height:20px; }.branch-toggle svg { transition:transform .15s; }.branch-toggle svg.expanded { transform:rotate(90deg); }
.node-info { min-width:0; overflow-wrap:anywhere; }.node-title { font-size:14px; line-height:1.6; font-weight:700; margin:0; color:var(--heading); }
.node-description,.node-path { font-size:12px; color:var(--muted); margin:6px 0 0; line-height:1.6; }.node-path { font-size:11px; }
.node-meta { display:flex; align-items:center; flex-wrap:wrap; gap:6px 10px; font-size:11px; color:var(--muted); margin-top:8px; }.context-label { font-style:italic; }
.node-actions { display:flex; flex-wrap:wrap; justify-content:flex-end; align-items:center; gap:8px; max-width:320px; min-width:0; }
.node-actions button { min-width:0; max-width:100%; overflow-wrap:anywhere; }.text-button { background:none; border:0; color:var(--accent-text); font-size:12px; padding:8px; }
.node-children { --branch-gap:20px; list-style:none; margin:0 0 0 22px; padding:12px 0 0 var(--branch-gap); position:relative; }
.node-children > :deep(.tree-node)::before { content:''; position:absolute; left:calc(-1 * var(--branch-gap)); top:-12px; bottom:-12px; border-left:2px solid var(--line); }
.node-children > :deep(.tree-node:last-child)::before { bottom:auto; height:50px; }
.node-children > :deep(.tree-node)::after { content:''; position:absolute; left:calc(-1 * var(--branch-gap)); top:38px; width:var(--branch-gap); border-top:2px solid var(--line); }
/* Bound indentation on phones; deep levels also show their visible path. */
.deep-node > .node-children { margin-left:0; padding-left:0; }
.deep-node > .node-children > :deep(.tree-node)::before,.deep-node > .node-children > :deep(.tree-node)::after { display:none; }
@container organization-tree (max-width: 800px) {
  .node-card { grid-template-columns:44px minmax(0,1fr); padding:12px; gap:10px; }
  .node-actions { grid-column:1/-1; max-width:none; justify-content:flex-start; }
  .node-children { --branch-gap:12px; margin-left:12px; }
}
@container organization-tree (max-width: 450px) {
  .node-children { --branch-gap:10px; margin-left:6px; }
  .node-actions .secondary-button { flex:1 1 auto; }
  .node-title { font-size:13px; }
}
</style>
