<script setup lang="ts">
import type { NavigationTopic } from '~/utils/navigation';

defineProps<{ topic: NavigationTopic }>();
</script>

<template>
  <nav class="topic-tabs" :aria-label="topic.label">
    <NuxtLink
      :to="topic.to" class="topic-index"
      :aria-label="topic.label + ' – alle Bereiche'" title="Zur Themenübersicht">
      <AppIcon name="tiles" />
    </NuxtLink>
    <NuxtLink v-for="page in topic.items" :key="page.to" :to="page.to" class="topic-tab">
      <AppIcon :name="page.icon" /><span>{{ page.label }}</span>
    </NuxtLink>
  </nav>
</template>

<style scoped>
.topic-tabs{display:flex;align-items:stretch;flex-wrap:wrap;gap:4px 20px;margin-block:14px 22px;border-bottom:1px solid var(--line);min-width:0}
.topic-tabs a{display:inline-flex;align-items:center;gap:7px;min-height:44px;min-width:0;text-decoration:none;font-size:13px;font-weight:600;line-height:1.35;color:var(--muted);padding-block:8px;margin-bottom:-1px;border-bottom:2px solid transparent;overflow-wrap:anywhere}
.topic-tabs svg{width:17px;height:17px;flex-shrink:0}
.topic-tabs a:hover,.topic-tabs a:focus-visible{color:var(--accent-text)}
.topic-tabs a.router-link-active{color:var(--accent-text);border-color:currentColor}
.topic-index{padding-inline:6px;position:relative}
.topic-index::after{content:'';position:absolute;right:-10px;height:18px;border-right:1px solid var(--line)}
@media(max-width:1050px){
  .topic-tabs{gap:4px 14px}
  .topic-tab svg{display:none}
  .topic-index::after{right:-7px}
}
@media(max-width:600px){
  .topic-tabs{gap:6px;padding-bottom:10px;margin-block:10px 18px}
  .topic-tabs a{font-size:12px;background:var(--surface);border:1px solid var(--line);border-radius:8px;justify-content:center;text-align:center;padding:7px 10px;margin:0}
  .topic-tabs .topic-tab{flex:1 1 124px}
  .topic-tabs .topic-index{width:44px}
  .topic-index::after{display:none}
  .topic-tabs .router-link-active{background:var(--accent-soft);border-color:var(--accent-text)}
}
@media print{.topic-tabs{display:none}}
</style>
