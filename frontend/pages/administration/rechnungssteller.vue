<script setup lang="ts">
import {
  issuerFields,
  documentError,
  type IssuerConfiguration,
} from "~/services/outgoingDocument";
definePageMeta({ middleware: ["auth"] });
const config = ref<IssuerConfiguration | null>(null);
const form = reactive<Record<string, string>>({});
const busy = ref(false),
  error = ref(""),
  notice = ref("");
async function load() {
  busy.value = true;
  error.value = "";
  try {
    config.value = await $fetch<IssuerConfiguration>("/api/v1/issuer");
    for (const f of issuerFields)
      form[f.key] = config.value.profile?.[f.key] || "";
  } catch (e) {
    error.value = documentError(e);
  } finally {
    busy.value = false;
  }
}
async function save() {
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    config.value = await $fetch<IssuerConfiguration>("/api/v1/issuer", {
      method: "PUT",
      body: {
        revision: config.value?.revision,
        profile: Object.fromEntries(
          issuerFields.map((f) => [f.key, form[f.key]?.trim() || null]),
        ),
      },
    });
    notice.value =
      "Rechnungsstellerdaten gespeichert. Bestehende Rechnungen behalten ihre gespeicherten Daten.";
  } catch (e) {
    error.value = documentError(e);
  } finally {
    busy.value = false;
  }
}
onMounted(load);
</script>
<template>
  <div class="workspace-page issuer-page">
    <WorkspacePageHeader>
      <div>
        <p class="page-eyebrow">Verein</p>
        <h1 class="page-title">Rechnungssteller</h1>
      </div>
      <template #description><p class="page-description">
          Vereins-, Steuer- und Kontaktdaten für neue Ausgangsrechnungen.
        </p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="load">
        Neu laden
      </button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <form class="surface-card issuer-card" @submit.prevent="save">
      <p>
        Bitte die Daten des eigenen Ortsvereins eintragen. Eine
        Lieferantenkennung oder Umsatzsteuer-ID ist erforderlich. Die Standard-Steuerbehandlung wird unter Rechnungsvorgaben festgelegt.
      </p>
      <div class="issuer-grid">
        <label v-for="field in issuerFields" :key="field.key" class="form-field"
          >{{ field.label
          }}<input
            v-model="form[field.key]"
            :type="field.type || 'text'"
            :required="field.required"
            :maxlength="field.key === 'lieferant_land' ? 2 : 200"
            autocomplete="off"
        ></label>
      </div>
      <p class="subtle">
        Die elektronische Adresse verwendet standardmäßig die E-Mail-Adresse.
        Eine abweichende Kennung benötigt auch ein Adressschema. Änderungen
        werden protokolliert und gelten für neu erzeugte Dokumente.
      </p>
      <button class="primary-button" :disabled="busy || !config">
        {{ busy ? "Wird gespeichert …" : "Vereinsdaten speichern" }}
      </button>
    </form>
  </div>
</template>
<style scoped>
.issuer-card {
  padding: 24px;
  display: grid;
  gap: 22px;
}
.issuer-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.error-box {
  white-space: pre-line;
}
.notice {
  padding: 16px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  border-radius: 10px;
}
.issuer-card button {
  justify-self: start;
}
@media (max-width: 640px) {
  .issuer-card {
    padding: 18px;
  }
  .issuer-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
