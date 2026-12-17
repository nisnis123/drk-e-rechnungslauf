<template>
  <section class="original-preview" aria-label="Rechnungsoriginal zum Abgleich">
    <header>
      <div class="file">
        <AppIcon :name="pdf ? 'document' : 'xml'" />
        <strong :title="filename">{{ filename }}</strong>
      </div>
      <div class="file-actions">
        <button
          v-if="canReadText" type="button" :disabled="busy" title="Text erkennen"
          aria-label="Text erkennen" @click="emit('recognize')">
          <AppIcon name="scan" /><span>Text erkennen</span>
        </button>
        <button
          v-if="canReplace" type="button" :disabled="busy" title="Datei wechseln"
          aria-label="Datei wechseln" @click="emit('replace')">
          <AppIcon name="swap" /><span>Datei wechseln</span>
        </button>
        <a :href="url" :download="filename" title="Original herunterladen" aria-label="Original herunterladen">
          <AppIcon name="download" /><span>Herunterladen</span>
        </a>
        <button
          type="button" title="Hinweise zum Original" aria-label="Hinweise zum Original"
          aria-haspopup="dialog" @click="info = true">
          <AppIcon name="info" />
        </button>
      </div>
    </header>
    <object v-if="pdf && url" :data="url" type="application/pdf" :aria-label="'PDF-Original: ' + filename">
      <p>Die PDF-Vorschau ist nicht verfügbar. <a :href="url" :download="filename">Original herunterladen und öffnen</a></p>
    </object>
    <RechnungenInvoiceWorkflowDialog v-if="info" title="Hinweise zum Original" invoice-number="" @close="info = false">
      <div class="file-info">
        <strong>{{ filename }}</strong>
        <p v-if="structured">Die Angaben stammen aus der XML. Sie können sie im Formular korrigieren. Abweichungen werden zusammen mit dem unveränderten Original gespeichert.</p>
        <p v-else-if="!pdf">Bitte gleichen Sie die ausgelesenen Angaben mit der XML-Datei und dem Prüfbericht ab.</p>
        <p v-else>Bitte gleichen Sie die Rechnungsangaben mit dem PDF-Original ab.</p>
        <a :href="url" :download="filename">Original herunterladen</a>
      </div>
    </RechnungenInvoiceWorkflowDialog>
  </section>
</template>
<script setup lang="ts">
defineProps<{
  url: string; filename: string; pdf: boolean; structured?: boolean;
  canReplace?: boolean; canReadText?: boolean; busy?: boolean;
}>();
const emit = defineEmits<{ replace: []; recognize: [] }>();
const info = ref(false);
</script>
<style scoped>
.original-preview { min-width:0; container-type:inline-size; }
header,.file,.file-actions,.file-actions > * { display:flex; align-items:center; }
header { gap:8px 12px; padding:6px 6px 6px 12px; background:var(--surface-subtle); border-radius:9px; }
.file { min-width:0; flex:1; gap:9px; }
.file svg { width:20px; height:20px; color:var(--accent-text); flex:none; }
.file strong { font-size:14px; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.file-actions { gap:2px; margin-left:auto; }
.file-actions > * {
  justify-content:center; min-width:36px; min-height:36px; padding:6px 8px; gap:7px; color:var(--muted);
  cursor:pointer; font-size:13px; font-weight:600; border-radius:7px; background:transparent; border:0; text-decoration:none;
}
.file-actions > :is(:hover,:focus-visible) { color:var(--accent-text); background:var(--surface); }
.file-actions svg { width:17px; height:17px; }
.file-actions button:disabled { opacity:.55; cursor:wait; }
.file-info { display:grid; gap:12px; line-height:1.55; overflow-wrap:anywhere; }
.file-info a,object a { color:var(--accent-text); text-decoration:underline; }
object { display:block; margin-top:16px; width:100%; height:65vh; min-height:350px; border:1px solid var(--line); border-radius:10px; background:var(--surface-subtle); }
object p { padding:12px; font-size:13px; line-height:1.6; }
@container (max-width:660px) { .file-actions span { display:none; } }
@container (max-width:280px) {
  header { flex-wrap:wrap; padding:10px; }
  .file { flex-basis:100%; }
  .file-actions { margin-left:0; gap:8px; }
}
@media(pointer:coarse) { .file-actions > * { min-height:44px; min-width:44px; } }
@media(min-width:1200px) { object { height:calc(100vh - 290px); min-height:480px; } }
</style>
