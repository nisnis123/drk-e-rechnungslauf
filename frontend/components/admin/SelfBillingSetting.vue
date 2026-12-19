<script setup lang="ts">
import type { SelfBillingMode } from '~/types/selfBilling';

type Setting = { revision: number; mode: SelfBillingMode };
const api = useApi();
const endpoint = '/api/v1/admin/processes/self-billing';
const setting = ref<Setting>();
const selected = ref<SelfBillingMode>('disabled');
const busy = ref(false);
const error = ref('');
const notice = ref('');

async function load() {
  busy.value = true; error.value = '';
  try {
    setting.value = await api.get<Setting>(endpoint);
    selected.value = setting.value.mode;
  } catch { error.value = 'Die Einstellung konnte nicht geladen werden.'; }
  finally { busy.value = false; }
}

async function save() {
  if (!setting.value || busy.value) return;
  busy.value = true; error.value = ''; notice.value = '';
  try {
    setting.value = await api.put<Setting>(endpoint, { revision: setting.value.revision, mode: selected.value });
    selected.value = setting.value.mode;
    notice.value = 'Einstellung gespeichert.';
  } catch (issue) {
    selected.value = setting.value.mode;
    error.value = (issue as { message?: string }).message || 'Die Einstellung konnte nicht gespeichert werden.';
  } finally { busy.value = false; }
}
onMounted(load);
</script>

<template>
  <section class="surface-card settings" aria-labelledby="self-billing-setting">
    <div>
      <h2 id="self-billing-setting">Eigenständige Gutschriften nach § 14 UStG</h2>
      <p class="subtle">Abrechnung erbrachter Leistungen ohne Originalrechnung. Freigabe und Auszahlung laufen über den Rechnungseingang.</p>
    </div>
    <div v-if="setting" class="controls">
      <label class="form-field">Wer darf Gutschriften erstellen?
        <select v-model="selected" :disabled="busy" @change="save">
          <option value="disabled">Deaktiviert</option>
          <option value="treasurer">Nur Kassiere</option>
          <option value="all">Alle mit Berechtigung zur Rechnungserstellung</option>
        </select>
      </label>
    </div>
    <p v-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="text-button" :disabled="busy" @click="load">Neu laden</button></p>
    <p role="status" :class="notice?'notice':'subtle'">{{ busy ? 'Wird verarbeitet …' : notice }}</p>
  </section>
</template>

<style scoped>
.settings{padding:24px;display:grid;gap:14px}.settings h2{font-size:17px;margin:0 0 5px}.settings p{margin:0}.controls{display:flex;align-items:end;gap:12px;flex-wrap:wrap}.form-field{margin:0;max-width:100%}
.controls select{width:100%;height:44px;padding-block:0;font-size:14px;text-overflow:ellipsis}
@media(max-width:760px){.settings{padding:20px}}
</style>
