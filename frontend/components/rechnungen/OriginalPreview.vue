<template>
  <section class="original-preview" aria-label="Rechnungsoriginal zum Abgleich">
    <header>
      <strong>{{ filename }}</strong>
      <slot name="actions" />
      <a class="secondary-button" :href="url" :download="filename">Original herunterladen</a>
    </header>
    <object v-if="pdf && url" :data="url" type="application/pdf" :aria-label="'PDF-Original: ' + filename">
      <p>Ihr Browser kann das PDF hier nicht darstellen. <a :href="url" :download="filename">Original herunterladen und öffnen</a>.</p>
    </object>
    <p v-else>Das XML-Original steht zum Download bereit. Seine ausgelesenen Angaben und den Prüfbericht finden Sie im Formular.</p>
    <p class="preview-help">Falls die Vorschau auf Ihrem Gerät nicht angezeigt wird, öffnen Sie das heruntergeladene Original.</p>
  </section>
</template>
<script setup lang="ts">
defineProps<{ url: string; filename: string; pdf: boolean }>();
</script>
<style scoped>
.original-preview{min-width:0}.original-preview header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:16px}.original-preview strong{overflow-wrap:anywhere;flex:1;min-width:140px}.original-preview object{display:block;width:100%;height:65vh;min-height:350px;border:1px solid var(--line);border-radius:10px;background:var(--surface-subtle)}.original-preview p{padding:12px;font-size:13px;line-height:1.6}.original-preview a{text-decoration:underline}.preview-help{color:var(--muted)}@media(min-width:1200px){.original-preview object{height:calc(100vh - 290px);min-height:480px}}
</style>
