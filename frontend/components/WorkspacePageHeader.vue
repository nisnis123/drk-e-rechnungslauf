<script setup lang="ts">
withDefaults(defineProps<{ showBranding?: boolean; compactTopic?: boolean }>(), { showBranding: true });
const branding = useBranding();
const { sectionTopic } = useNavigation();
</script>

<template>
  <header class="page-heading workspace-page-heading" :class="{ 'has-branding': showBranding && branding.hasLogo.value }">
    <WorkspaceTopicTabs v-if="sectionTopic && compactTopic" :topic="sectionTopic" class="compact-tabs" />
    <div class="workspace-heading-top">
      <div class="workspace-heading-content">
        <template v-if="sectionTopic && !compactTopic">
          <p class="page-eyebrow">{{ sectionTopic.group }}</p>
          <NuxtLink class="page-title topic-title" :to="sectionTopic.to">{{ sectionTopic.label }}</NuxtLink>
        </template>
        <slot v-else />
      </div>
      <div v-if="showBranding && branding.hasLogo.value" class="workspace-heading-brand">
        <OrganizationBrand />
      </div>
    </div>
    <template v-if="sectionTopic && !compactTopic">
      <WorkspaceTopicTabs :topic="sectionTopic" />
      <div class="topic-page-heading"><slot /></div>
    </template>
    <div v-if="$slots.description || $slots.actions" class="workspace-heading-body">
      <div v-if="$slots.description" class="workspace-heading-description"><slot name="description" /></div>
      <div v-if="$slots.actions" class="workspace-heading-actions"><slot name="actions" /></div>
    </div>
  </header>
</template>

<style scoped>
.workspace-page-heading.page-heading{display:block;min-width:0}
.workspace-heading-top{display:grid;grid-template-columns:minmax(0,1fr);align-items:start;gap:24px;min-width:0}
.workspace-heading-content{min-width:0;overflow-wrap:anywhere}
.compact-tabs{margin-top:0}
.topic-title{display:inline-block;text-decoration:none}
.topic-title:hover{text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:5px}
.topic-page-heading :deep(.page-eyebrow){display:none}
.topic-page-heading :deep(.page-title){font-size:clamp(20px,2.2vw,24px);color:var(--heading)}
.topic-page-heading+.workspace-heading-body{margin-top:10px}
.workspace-heading-body{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:16px 24px;margin-top:20px;min-width:0}
.workspace-heading-description{flex:1 1 30rem;min-width:0}
.workspace-heading-description>:deep(.page-description){margin:0;max-width:none}
.workspace-heading-actions{display:flex;flex-wrap:wrap;gap:12px;margin-left:auto;min-width:0;max-width:100%}
.workspace-heading-actions>:deep(*){max-width:100%}
.workspace-heading-actions :deep(.primary-button),.workspace-heading-actions :deep(.secondary-button){white-space:normal}
.workspace-heading-brand{display:flex;align-items:center;justify-self:end;width:max-content;max-width:min(440px,100%);min-width:0;order:-1}
@media(min-width:1280px){
  .workspace-page-heading.has-branding .workspace-heading-top{grid-template-columns:minmax(0,1fr) auto;gap:32px}
  .workspace-heading-brand{order:0}
}
@media(max-width:767px){
  .workspace-heading-brand{display:none}
  .workspace-heading-body{flex-direction:column;align-items:stretch;gap:18px}
  .workspace-heading-description{flex:0 1 auto}
  .workspace-heading-actions{margin-left:0;width:100%}
  .workspace-heading-actions>:deep(*){width:100%}
}
@media print{.workspace-heading-brand,.workspace-heading-actions{display:none}.workspace-page-heading.has-branding .workspace-heading-top{grid-template-columns:minmax(0,1fr)}}
</style>
