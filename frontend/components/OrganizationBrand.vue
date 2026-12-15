<template>
  <div ref="container" class="organization-brand" :style="{ width: `${naturalWidth}px`, height: `${naturalHeight * scale}px` }">
    <div ref="artwork" class="organization-brand-art" :class="{ 'drk-sender': drk }" :style="{ transform: `scale(${scale})` }">
      <BrandLogo :drk-branding="drk" :light-url="lightUrl" :dark-url="darkUrl" />
      <div v-if="visibleLines.length" class="organization-brand-lines">
        <span v-for="(line, index) in visibleLines" :key="index">{{ line }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
const props = withDefaults(defineProps<{
  lines?: string[];
  drkBranding?: boolean;
  lightUrl?: string | null;
  darkUrl?: string | null;
}>(), { lines: undefined, drkBranding: undefined, lightUrl: undefined, darkUrl: undefined });
const branding = useBranding();
const drk = computed(() => props.drkBranding ?? branding.enabled.value);
const visibleLines = computed(() => (props.lines ?? branding.organizationLines.value).filter(line => line?.trim()));
const container = ref<HTMLElement | null>(null);
const artwork = ref<HTMLElement | null>(null);
const naturalWidth = ref(320);
const naturalHeight = ref(80);
const scale = ref(1);
let observer: ResizeObserver | undefined;
let resizeFrame: number | undefined;

// Keep explicit lines and the logo's proportions even for long names or narrow previews.
// Observing the unscaled artwork also covers font and image loading and live edits.
onMounted(() => {
  observer = new ResizeObserver(() => {
    // Defer writes to the observed container until the browser has finished this layout pass.
    if (resizeFrame !== undefined) return;
    resizeFrame = requestAnimationFrame(() => {
      resizeFrame = undefined;
      if (!container.value || !artwork.value) return;
      naturalWidth.value = artwork.value.offsetWidth;
      naturalHeight.value = artwork.value.offsetHeight;
      scale.value = Math.min(1, container.value.clientWidth / Math.max(1, naturalWidth.value));
    });
  });
  if (container.value) observer.observe(container.value);
  if (artwork.value) observer.observe(artwork.value);
});
onBeforeUnmount(() => {
  observer?.disconnect();
  if (resizeFrame !== undefined) cancelAnimationFrame(resizeFrame);
});
</script>

<style scoped>
.organization-brand{position:relative;max-width:100%;flex-shrink:1;color:var(--text)}
.organization-brand-art{position:absolute;top:0;right:0;display:flex;align-items:flex-start;width:max-content;transform-origin:top right;--logo-height:47.661px;--sender-gap:calc(var(--logo-height) / 3);gap:var(--sender-gap);padding:var(--sender-gap)}
.organization-brand-art :deep(.brand-logo){padding:0;border-radius:0}
.organization-brand-lines{border-left:calc(var(--logo-height) * .0235185) solid currentColor;min-height:var(--logo-height);padding-left:var(--sender-gap);font:400 14px/1.3 "Helvetica Neue",Arial,sans-serif;letter-spacing:normal;text-align:left}
.organization-brand-lines span{display:block;white-space:pre}
/* DRK-Medien, PDF S. 2: 15 mm logo height -> 10/12 pt sender, top aligned.
   The supplied outline logo retains its original aspect ratio. 5 mm clearance
   on either side of the separator, whose height matches the logo (PDF S. 1). */
.drk-sender .organization-brand-lines{font-size:calc(var(--logo-height) * .2351852);line-height:calc(var(--logo-height) * .2822222)}
.drk-sender{color:#000}
@media screen and (prefers-color-scheme:dark){.drk-sender{color:#fff}}
[data-preview-theme=light] .drk-sender{color:#000}
[data-preview-theme=dark] .drk-sender{color:#fff}
</style>
