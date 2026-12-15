<script setup lang="ts">
const props = defineProps<{
  stage: 'number' | 'generate' | 'save' | 'navigate';
  format: 'zugferd' | 'xrechnung';
}>();
const dialog = ref<HTMLDialogElement | null>(null);
const titleId = useId();
const slow = ref(false);
let waiting: ReturnType<typeof setTimeout> | undefined;
const status = computed(() => ({
  number: {
    label: 'Rechnungsnummer wird vergeben …',
    detail: 'Eine eindeutige Rechnungsnummer für das gewählte Budget wird reserviert.',
  },
  generate: {
    label: 'Dokumente werden erzeugt und geprüft …',
    detail: props.format === 'zugferd'
      ? 'Das ZUGFeRD-PDF mit eingebetteter XML wird erstellt und auf die technischen Anforderungen geprüft.'
      : 'Die XRechnung-XML wird technisch geprüft und die PDF-Leseansicht erstellt.',
  },
  save: {
    label: 'Rechnung wird gespeichert …',
    detail: 'Die geprüften Dokumente werden mit der Rechnung abgelegt und die Freigabeschritte vorbereitet.',
  },
  navigate: {
    label: 'Rechnung gespeichert. Detailansicht wird geöffnet …',
    detail: 'Dort können Sie die nächsten Freigabe- und Versandschritte ausführen.',
  },
}[props.stage]));
onMounted(() => {
  dialog.value?.showModal();
  waiting = setTimeout(() => { slow.value = true; }, 12000);
});
onBeforeUnmount(() => { clearTimeout(waiting); });
</script>
<template>
  <Teleport to="body">
    <dialog ref="dialog" class="creation-progress" :aria-labelledby="titleId" @cancel.prevent>
      <h2 :id="titleId">{{ stage === 'save' || stage === 'navigate' ? 'Rechnung speichern' : 'Rechnungsdokumente vorbereiten' }}</h2>
      <LoadingState :label="status.label" :detail="status.detail" />
      <p class="waiting-hint" role="status">{{ slow
        ? 'Die Verarbeitung läuft weiter. Das kann etwas länger dauern. Bitte lassen Sie diese Seite geöffnet.'
        : 'Das kann einige Sekunden dauern. Bitte lassen Sie diese Seite geöffnet.' }}</p>
    </dialog>
  </Teleport>
</template>
<style scoped>
.creation-progress { width: min(100% - 32px, 520px); height: 360px; max-height: calc(100dvh - 32px); margin: auto; padding: 24px; overflow-y: auto; border: 1px solid var(--line); border-radius: 16px; background: var(--surface); color: var(--text); box-shadow: 0 24px 80px #0003; }
.creation-progress[open] { display: grid; grid-template-rows: 3rem minmax(min-content, 1fr) 4.5rem; gap: 16px; }
.creation-progress::backdrop { background: #0f172a80; }
h2 { margin: 0; font-size: 1.2rem; font-weight: 700; }
.waiting-hint { margin: 0; color: var(--muted); font-size: .9rem; line-height: 1.6; }
@media (max-width: 540px) { .creation-progress { height: 420px; padding: 18px; } .creation-progress[open] { grid-template-rows: 3rem minmax(min-content, 1fr) 6rem; } }
</style>
