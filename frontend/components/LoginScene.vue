<template>
  <div class="login-scene theme-surface" :data-preview-theme="theme === 'system' ? undefined : theme" :class="{ 'login-preview': preview, 'motion-paused': !moving, 'login-tinted': tinted }">
    <div class="login-backdrop" aria-hidden="true">
      <img :key="imageSource" :src="imageSource" alt="" width="1672" height="941" fetchpriority="high" @error="failed = true" >
    </div>
    <header class="login-wordmark">
      <div class="login-product"><img src="/branding/rechnung.svg" width="44" height="44" alt="" ><span>Rechnungsverwaltung<small>{{ organizationName ?? (branding.organization.value || 'Gemeinsam im Verein.') }}</small></span></div>
      <BrandLogo :drk-branding="drkBranding" :light-url="lightLogoUrl" :dark-url="darkLogoUrl" :name="organizationName" class="login-brand" />
    </header>
    <div class="login-main">
      <section class="login-panel" :aria-labelledby="headingId">
        <span class="login-emblem" aria-hidden="true"><AppIcon name="document" /></span>
        <p class="login-eyebrow">Zeit für das Wesentliche</p>
        <component :is="preview ? 'h3' : 'h1'" :id="headingId" class="login-title">Mehr Zeit fürs Ehrenamt.</component>
        <p class="login-intro">Rechnungen prüfen, gemeinsam freigeben und den Überblick behalten.</p>
        <div class="login-access"><slot /></div>
      </section>
    </div>
    <footer class="login-footer">
      <span>Rechnungsverwaltung · Gemeinsam Verantwortung tragen.</span>
    </footer>
    <Transition name="login-transition">
      <div v-if="busy" class="login-transition-overlay" role="status" aria-live="polite">
        <img src="/branding/rechnung.svg" width="64" height="64" alt="" >
        <strong>Bitte einen Moment …</strong>
        <span class="login-progress-line" aria-hidden="true" />
      </div>
    </Transition>
  </div>
</template>
<script setup lang="ts">
const props = withDefaults(defineProps<{ drkBranding: boolean; backgroundUrl: string; preview?: boolean; busy?: boolean; lightLogoUrl?: string | null; darkLogoUrl?: string | null; organizationName?: string; loginTheme?: 'dark' | 'light' | 'system'; loginTint?: boolean }>(), { loginTint: undefined, lightLogoUrl: undefined, darkLogoUrl: undefined, organizationName: undefined, loginTheme: undefined });
const branding = useBranding();
const theme = computed(() => props.loginTheme ?? branding.settings.value?.login_theme ?? 'dark');
const tinted = computed(() => props.loginTint ?? branding.settings.value?.login_tint ?? false);
const headingId = useId();
const reducedMotion = ref(true);
const hidden = ref(false);
const failed = ref(false);
const imageSource = computed(() => failed.value ? '/branding/login-default.png' : props.backgroundUrl);
const moving = computed(() => !reducedMotion.value && !hidden.value);
watch(() => props.backgroundUrl, () => { failed.value = false; });
let cleanup: (() => void) | undefined;
onMounted(() => {
  const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
  const sync = () => { reducedMotion.value = preference.matches; hidden.value = document.hidden; };
  sync();
  preference.addEventListener('change', sync);
  document.addEventListener('visibilitychange', sync);
  cleanup = () => { preference.removeEventListener('change', sync); document.removeEventListener('visibilitychange', sync); };
});
onBeforeUnmount(() => cleanup?.());
</script>
<style scoped>
.login-scene { position:relative; isolation:isolate; min-height:100svh; display:flex; flex-direction:column; overflow:hidden; background:var(--canvas); color:var(--text); }
.login-backdrop { position:absolute; inset:0; z-index:-2; overflow:hidden; background:#16272f; }
.login-backdrop img { width:100%; height:100%; max-width:none; object-fit:cover; object-position:center; animation:login-drift 32s ease-in-out infinite alternate; }
.login-scene::after { content:''; position:absolute; inset:0; z-index:-1; pointer-events:none; background:transparent; }
.login-scene.login-tinted::after { background:var(--login-overlay); }
.login-wordmark { display:flex; align-items:center; justify-content:space-between; gap:24px; padding:28px clamp(20px,4vw,56px); }
.login-product { display:flex; align-items:center; gap:12px; font-size:clamp(15px,2vw,20px); font-weight:700; min-width:0; overflow-wrap:anywhere; }
.login-product img { flex-shrink:0; }.login-product small { display:block; font-size:11px; font-weight:400; letter-spacing:.06em; margin-top:4px; color:var(--text); }
.login-product,.login-panel,.login-footer { text-shadow:0 1px 12px #0007; }
.login-access { text-shadow:none; }
.login-main { display:grid; place-items:center; flex:1; padding:28px 24px 64px; }
.login-panel { width:min(100%,460px); text-align:center; min-width:0; animation:login-appear .7s ease-out both; }
.login-emblem { display:grid; place-items:center; width:60px; height:60px; margin:0 auto 22px; border:1px solid var(--field-border); border-radius:20px; background:linear-gradient(145deg,#ffffff30,#ffffff08); box-shadow:inset 0 1px 1px #ffffff80,0 12px 40px #02091544; backdrop-filter:blur(24px) saturate(1.3); }
.login-emblem svg { width:28px; height:28px; }
.login-eyebrow { color:var(--text); font-size:10px; letter-spacing:.16em; font-weight:700; text-transform:uppercase; margin:0 0 16px; }
.login-title { color:var(--heading); font-size:clamp(30px,5vw,42px); line-height:1.35; letter-spacing:-.035em; margin:0; text-wrap:balance; }
.login-intro { color:var(--text); font-size:15px; line-height:1.75; margin:20px auto 28px; max-width:370px; }
.login-access { display:grid; gap:16px; padding:24px; text-align:left; border:1px solid var(--login-border); border-radius:24px; background:var(--surface); box-shadow:inset 0 1px 1px #ffffff40,0 20px 60px #02091530; }
.login-access :deep(.login-button) { display:flex; align-items:center; justify-content:center; gap:12px; width:100%; min-height:54px; padding:15px 18px; border:1px solid var(--field-border); border-radius:14px; background:var(--surface-subtle); color:var(--heading); font-size:14px; font-weight:600; line-height:1.5; text-decoration:none; overflow-wrap:anywhere; box-shadow:inset 0 1px 0 #ffffff30; transition:background .2s,transform .2s; }
.login-access :deep(.login-button:hover) { background:var(--surface-hover); transform:translateY(-1px); }
.login-access :deep(.login-button-primary) { background:var(--accent); color:var(--on-accent); border-color:var(--accent-line); }
.login-access :deep(.login-button-primary:hover) { background:var(--accent-hover); }
.login-access :deep(.login-button:disabled) { opacity:.65; cursor:wait; transform:none; }
.login-access :deep(.login-button svg) { width:20px; height:20px; flex-shrink:0; }
.login-access :deep(p) { margin:0; font-size:13px; line-height:1.7; color:var(--text); overflow-wrap:anywhere; }
.login-access :deep(.login-note) { text-align:center; }
.login-access :deep(.login-error) { padding:14px; border:1px solid var(--danger-line); border-radius:12px; background:var(--danger-bg); color:var(--danger-text); }
.login-footer { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:20px; padding:20px clamp(20px,4vw,56px); font-size:11px; color:var(--text); }
.login-scene :deep(:focus-visible) { outline-color:var(--heading); }
.motion-paused .login-backdrop img { animation-play-state:paused; }
.login-transition-overlay { position:fixed; inset:0; z-index:100; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:24px; background:var(--surface-glass); backdrop-filter:blur(24px); }
.login-progress-line { width:120px; height:3px; border-radius:4px; background:var(--accent); transform-origin:left; animation:login-progress .45s ease-out both; }
.login-transition-enter-active,.login-transition-leave-active { transition:opacity .25s; }.login-transition-enter-from,.login-transition-leave-to { opacity:0; }
.login-preview { min-height:650px; border-radius:16px; }.login-preview .login-wordmark { padding:20px; }.login-preview .login-main { padding-bottom:28px; }.login-preview .login-transition-overlay { position:absolute; }
.login-preview .login-access :deep(.login-button:disabled) { cursor:default; }
@supports(backdrop-filter:blur(24px)) { .login-access { background:var(--login-panel); backdrop-filter:blur(28px) saturate(1.4); } }
@keyframes login-drift { from { transform:scale(1.025) translateX(-.4%); } to { transform:scale(1.09) translateX(.4%); } }
@keyframes login-appear { from { opacity:0; transform:translateY(14px); } to { opacity:1; transform:none; } }
@keyframes login-progress { from { transform:scaleX(0); } to { transform:scaleX(1); } }
@media(max-width:600px) { .login-wordmark { flex-direction:column; padding:24px 20px 8px; gap:20px; }.login-main { padding:32px 16px; }.login-access { padding:20px; }.login-footer { flex-direction:column; text-align:center; padding:20px 16px; }.login-title { font-size:32px; } }
@media(prefers-reduced-motion:reduce) { .login-backdrop img,.login-panel,.login-progress-line { animation:none; }.login-access :deep(.login-button:hover) { transform:none; } }
@media(prefers-reduced-transparency:reduce) { .login-access,.login-emblem { background:var(--surface); backdrop-filter:none; }.login-transition-overlay { background:var(--surface); backdrop-filter:none; } }
@media(forced-colors:active) { .login-backdrop,.login-scene::after { display:none; }.login-scene,.login-access,.login-emblem,.login-transition-overlay { background:Canvas; color:CanvasText; border-color:CanvasText; backdrop-filter:none; }.login-title,.login-eyebrow,.login-intro,.login-footer,.login-product small,.login-access :deep(p) { color:CanvasText; }.login-access :deep(.login-button) { background:ButtonFace; color:ButtonText; border-color:ButtonText; } }
</style>
