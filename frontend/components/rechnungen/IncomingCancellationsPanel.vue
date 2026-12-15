<template>
  <section v-if="items.length || error" class="incoming-cancellations" aria-label="Lieferantenstornos und Rückzahlungen">
    <p v-if="error" class="notice" role="status">{{ error }}</p>
    <RechnungenIncomingCancellationCase v-for="item in items" :key="item.id" :case-id="item.id" @changed="changed" />
  </section>
</template>
<script setup lang="ts">
const props = defineProps<{ invoiceId: string }>();
const emit = defineEmits<{ changed: [] }>();
const items = ref<{ id: string }[]>([]), error = ref('');
async function load() {
  error.value = '';
  try { items.value = (await $fetch<{ items: { id: string }[] }>(`/api/v1/incoming-cancellations/invoice/${props.invoiceId}`)).items; }
  catch { error.value = 'Die Lieferantenstornos konnten nicht geladen werden. Bitte die Seite erneut öffnen.'; }
}
async function changed() { await load(); emit('changed'); }
watch(() => props.invoiceId, load, { immediate: true });
</script>
