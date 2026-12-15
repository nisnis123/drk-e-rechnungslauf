<script setup lang="ts">
const { overview } = useNavigation();
</script>

<template>
  <div v-if="overview" class="workspace-page topic-overview">
    <WorkspacePageHeader>
      <p class="page-eyebrow">{{ overview.group }}</p>
      <h1 class="page-title">{{ overview.label }}</h1>
    </WorkspacePageHeader>
    <nav class="topic-grid" :aria-label="overview.label">
      <NuxtLink v-for="page in overview.items" :key="page.to" :to="page.to" class="surface-card topic-tile">
        <div class="tile-top">
          <span class="tile-symbol"><AppIcon :name="page.icon" /></span>
          <AppIcon class="tile-arrow" name="arrow" />
        </div>
        <h2 class="section-title">{{ page.label }}</h2>
        <p>{{ page.description }}</p>
      </NuxtLink>
    </nav>
  </div>
</template>

<style scoped>
.topic-overview{container-type:inline-size}
.topic-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.topic-tile{min-width:0;display:grid;align-content:start;gap:9px;padding:clamp(18px,2.4vw,30px);color:var(--heading);text-decoration:none;transition:border-color .15s,background .15s}
.tile-top{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.tile-symbol{display:grid;place-items:center;width:42px;height:42px;border-radius:12px;background:var(--accent-soft);color:var(--accent-text)}
.tile-symbol svg{width:22px;height:22px}
.tile-arrow{width:20px;height:20px;color:var(--muted);transform:rotate(-45deg)}
.topic-tile .section-title{font-size:clamp(18px,2vw,21px);margin:0}
.topic-tile p{font-size:14px;line-height:1.6;color:var(--muted);margin:0;max-width:56ch}
.topic-tile:is(:hover,:focus-visible){border-color:var(--accent-text);background:var(--surface-hover)}
.topic-tile:is(:hover,:focus-visible) :is(.section-title,.tile-arrow){color:var(--accent-text)}
@container (max-width:570px){
  .topic-grid{grid-template-columns:minmax(0,1fr);gap:12px}
  .topic-tile{padding:16px;gap:6px}
  .tile-top{margin-bottom:4px}
  .tile-symbol{width:35px;height:35px}
  .tile-symbol svg{width:19px;height:19px}
  .topic-tile p{font-size:13px}
}
</style>
