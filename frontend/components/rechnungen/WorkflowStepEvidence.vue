<script setup lang="ts">
import type { WorkflowEvidence } from '~/utils/workflowPresentation';
import { invoiceTimestamp } from '~/utils/invoiceDisplay';
defineProps<{ entries: WorkflowEvidence[] }>();
</script>
<template>
  <div v-for="entry in entries" :key="entry.key" class="workflow-proof">
    <p class="workflow-proof-person">{{ entry.label }} · {{ entry.actor }}</p>
    <time class="workflow-proof-time" :datetime="entry.at">{{ invoiceTimestamp(entry.at) }}</time>
    <p v-if="entry.context" class="workflow-proof-context">{{ entry.context }}</p>
    <div v-if="entry.text" class="workflow-comment"><AppIcon name="comment" /><div><span>{{ entry.textLabel }}</span><p>{{ entry.text }}</p></div></div>
  </div>
</template>
<style scoped>
.workflow-proof{margin-top:12px;min-width:0}.workflow-proof+.workflow-proof{margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}.workflow-proof p{margin:0}.workflow-proof-person{font-size:12px;font-weight:500;line-height:1.6}.workflow-proof-time{display:block;font-size:11px;color:var(--muted);margin-top:3px;font-variant-numeric:tabular-nums}.workflow-proof-context{font-size:11px;color:var(--muted);margin-top:5px!important}.workflow-comment{display:flex;gap:8px;margin-top:11px;font-size:13px;line-height:1.65;min-width:0}.workflow-comment>svg{width:14px;height:14px;flex-shrink:0;margin-top:4px;color:var(--muted)}.workflow-comment>div{min-width:0}.workflow-comment span{display:block;font-size:11px;color:var(--muted);margin-bottom:3px}.workflow-comment p{white-space:pre-wrap;overflow-wrap:anywhere}
</style>
