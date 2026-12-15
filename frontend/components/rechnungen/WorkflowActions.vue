<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue';
interface Action {label:string;handler:() => unknown;disabled:boolean;loading:boolean;tooltip?:string;description?:string}
defineProps<{primary?:Action;secondary:Action[];busy?:boolean}>();
const open = defineModel<boolean>('open',{default:false});
const root = ref<HTMLElement>();
function run(action:Action) { open.value=false;action.handler(); }
function outside(event:MouseEvent) { if (root.value && !root.value.contains(event.target as Node)) open.value=false; }
onMounted(() => document.addEventListener('click',outside));
onBeforeUnmount(() => document.removeEventListener('click',outside));
</script>
<template>
  <div ref="root" class="workflow-actions">
    <button v-if="primary" type="button" class="primary-button" :disabled="busy || primary.disabled" :title="primary.tooltip" @click="run(primary)"><span v-if="primary.loading" class="action-spinner" aria-hidden="true" />{{ primary.label }}</button>
    <button v-if="secondary.length === 1" type="button" class="secondary-button" :disabled="busy || secondary[0]!.disabled" :title="secondary[0]!.tooltip" @click="run(secondary[0]!)">{{ secondary[0]!.label }}</button>
    <div v-else-if="secondary.length" class="workflow-options-control">
      <button type="button" class="secondary-button" :aria-expanded="open" :disabled="busy" @click="open=!open" @keydown.esc="open=false">Weitere Optionen<AppIcon name="chevron" /></button>
      <div v-if="open" class="workflow-options" @keydown.esc="open=false">
        <button v-for="action in secondary" :key="action.label" type="button" :disabled="busy || action.disabled" :title="action.tooltip" @click="run(action)"><strong>{{ action.label }}</strong><span v-if="action.description">{{ action.description }}</span></button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.workflow-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:15px;min-width:0}.workflow-actions>button,.workflow-options-control{flex:1 1 145px;min-width:0}.workflow-actions button{display:flex;align-items:center;justify-content:center;gap:8px;min-height:40px;padding:10px 12px;font-size:12px;line-height:1.5;white-space:normal}.workflow-options-control{position:relative}.workflow-options-control>button{width:100%}.workflow-actions svg{width:14px;height:14px;flex-shrink:0}.workflow-options{position:absolute;right:0;bottom:calc(100% + 8px);width:290px;max-width:min(290px,calc(100vw - 44px));background:var(--surface);border:1px solid var(--line);border-radius:10px;box-shadow:0 6px 25px #0002;z-index:20;overflow:hidden}.workflow-options button{display:block;width:100%;text-align:left;justify-content:flex-start;border:0;background:transparent;color:var(--text);border-radius:0}.workflow-options button+button{border-top:1px solid var(--line)}.workflow-options button:hover{background:var(--surface-subtle)}.workflow-options strong{display:block;font-size:12px;font-weight:500}.workflow-options span{display:block;font-size:11px;color:var(--muted);margin-top:4px}.action-spinner{width:13px;height:13px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:workflow-spin .8s linear infinite;flex-shrink:0}@keyframes workflow-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.action-spinner{animation:none}}@media(pointer:coarse){.workflow-actions button{min-height:44px}}@container invoice-workflow (max-width:30rem){.workflow-options{position:static;width:100%;max-width:100%;margin-top:8px;box-shadow:none}}
</style>
