import { fileURLToPath } from 'node:url';
import { resolveAppRelease } from './scripts/app-version.mjs';

export default defineNuxtConfig({
  compatibilityDate: '2024-11-01',
  srcDir: '.',
  devtools: { enabled: false },
  hooks: {
    'pages:extend'(pages) {
      if (process.env.LOCAL_INTAKE_CASES === '1') {
        pages.push({
          name: 'local-intake-cases', path: '/testfaelle/eingang',
          file: fileURLToPath(new URL('./local/IntakeCases.vue', import.meta.url)),
        }, {
          name: 'local-attachment-cases', path: '/testfaelle/mappen',
          file: fileURLToPath(new URL('./local/AttachmentCases.vue', import.meta.url)),
        });
      }
    },
  },
  modules: ['@nuxt/eslint'],
  css: ['~/assets/css/tailwind.css', '~/assets/css/workspace.css', '~/assets/css/theme.css'],
  postcss: {
    plugins: {
      'tailwindcss/nesting/index.js': {},
      tailwindcss: {},
      autoprefixer: {},
    },
  },
  app: { head: { htmlAttrs: { lang: 'de' }, title: 'Rechnungsverwaltung',
    link: [
      { rel: 'icon', type: 'image/x-icon', sizes: '16x16 32x32 48x48 64x64 128x128 256x256', href: '/favicon.ico?v=2' },
      { rel: 'icon', type: 'image/png', sizes: '32x32', href: '/branding/favicon-32.png' },
      { rel: 'icon', type: 'image/svg+xml', sizes: 'any', href: '/branding/rechnung.svg?v=2' },
      { rel: 'apple-touch-icon', sizes: '180x180', href: '/apple-touch-icon.png' },
    ] } },
  runtimeConfig: {
    apiInternalUrl: 'http://localhost:8000',
    public: resolveAppRelease(),
  },
  ssr: false,
  spaLoadingTemplate: 'spa-loading-template.html',
  routeRules: {
    '/auth/callback': { ssr: false },
    '/api/auth/**': { headers: { 'Cache-Control': 'no-store' } },
    '/api/v1/**': { headers: { 'Cache-Control': 'no-store' } },
    '/pdf/**': { redirect: '/help' },
  },
});
