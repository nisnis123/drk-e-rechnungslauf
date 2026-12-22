<template>
  <main class="samples">
    <p class="page-eyebrow">Lokale Testfälle · Posteingang</p>
    <h1 class="page-title">Anhänge zuordnen</h1>
    <p class="page-description">Die Beispiele sind fiktiv und beliebig oft wiederholbar. Auch „Übernehmen“ bleibt auf dieser Seite. Im <NuxtLink to="/posteingang">Posteingang</NuxtLink> lassen sich die Testmails mit Anmeldung tatsächlich zuordnen.</p>
    <section v-if="result" class="surface-card" role="status">
      <h2 class="section-title">Ergebnis der Simulation</h2>
      <p v-for="group in result.groups" :key="group.id">
        <strong>{{ group.main?.filename }}</strong>
        {{ group.items.slice(1).map(item => item.filename).join(' · ') || 'Ohne Anlagen' }}
      </p>
    </section>
    <button v-for="(label, i) in examples" :key="label" type="button" class="surface-card sample" @click="start(i)">
      <span>{{ String(i + 1).padStart(2, '0') }}</span><strong>{{ label }}</strong><AppIcon name="arrow" />
    </button>
    <InboxAttachmentDialog v-if="files" :files="files" sender="Nordwerk Demo GmbH" @close="close" @resolve="finish" @retry="files = attachmentCase(active, true)">
      <template #preview="{ file }">
        <section class="surface-card"><h2 class="section-title">{{ file.filename }}</h2>
          <p>Nordwerk Demo GmbH · Musterdokument</p><p>Beispielmaterial · 119,00 €</p><p>Nur zur Ansicht. Keine echte Forderung.</p>
        </section>
      </template>
    </InboxAttachmentDialog>
  </main>
</template>
<script setup lang="ts">
import { attachmentCase, examples } from './attachmentCases';
import { folders, type AttachmentFiles, type AttachmentPlan } from '~/utils/inboxFolders';
// Local build only. This playground uses no inbox endpoints or stored files.
definePageMeta({ layout: false });
const route = useRoute();
const router = useRouter();
const files = ref<AttachmentFiles>();
const active = ref(0);
const result = ref<ReturnType<typeof folders>>();
function start(index: number) {
  active.value = index;
  files.value = attachmentCase(index);
  result.value = undefined;
}
function close() {
  files.value = undefined;
  if (route.query.fall) void router.replace({ query: {} });
}
function finish(plan: AttachmentPlan) {
  if (files.value) result.value = folders(files.value, plan);
  close();
}
onMounted(() => {
  const index = Number(route.query.fall) - 1;
  if (Number.isInteger(index) && examples[index]) start(index);
});
</script>
<style scoped>
.samples { width:min(660px,100%); margin:auto; padding:32px 16px; }
.page-description { margin-bottom:22px; }
.page-description a { color:var(--accent-text); text-decoration:underline; }
.surface-card { margin-bottom:10px; padding:16px; color:var(--text); overflow-wrap:anywhere; }
.sample { display:flex; text-align:left; gap:14px; align-items:center; width:100%; font-size:14px; }
.sample:hover { border-color:var(--accent-line); }
.sample strong { flex:1; font-weight:600; }
.sample span { color:var(--accent-text); }
.sample svg { width:18px; height:18px; }
section p { margin:12px 0 0; font-size:13px; }
section strong { display:block; }
</style>
