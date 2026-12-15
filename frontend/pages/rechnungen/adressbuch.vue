<script setup lang="ts">
import type { DeliveryPreference } from '~/utils/invoiceDispatch';
import { documentError } from '~/services/outgoingDocument';
definePageMeta({ middleware: ['auth'] });
interface Contact { delivery_preference?: DeliveryPreference | null; id: number; name: string; subtitle: string; budget_id: number; revision: number; data: Record<string, string | null> }
const { can } = useAccess();
const contacts = ref<Contact[]>([]), selected = ref<Contact | null>(null);
const search = ref(''), loading = ref(false), busy = ref(false), editing = ref(false), creating = ref(false), more = ref(false);
const error = ref(''), message = ref(''), budgetId = ref<number | null>(null);
const fields = [
  { key: 'kunde_name', label: 'Name / Firma', max: 200, required: true },
  { key: 'kunde_adresszusatz', label: 'Abteilung / Adresszusatz', max: 250, required: false },
  { key: 'kunde_adresse', label: 'Straße und Hausnummer', max: 250, required: true },
  { key: 'kunde_plz', label: 'Postleitzahl', max: 20, required: true },
  { key: 'kunde_ort', label: 'Ort', max: 100, required: true },
  { key: 'kunde_land', label: 'Land (zweistelliger Code)', max: 2, required: true },
  { key: 'kunde_email', label: 'E-Mail', max: 254, required: false },
];
const extras = [{ key: 'lieferant_id', label: 'Lieferantenkennung', max: 100 }, { key: 'kundennummer', label: 'Käuferreferenz / Leitweg-ID', max: 100 }, { key: 'kunde_ust_idnr', label: 'USt-IdNr.', max: 50 }, { key: 'kunde_endpoint', label: 'Elektronische Adresse (Endpoint)', max: 200 }, { key: 'kunde_endpoint_scheme', label: 'Endpoint-Schema', max: 10 }];
const draft = reactive<Record<string, string>>({});
const preference = reactive<DeliveryPreference>({ format: null, include_additional_file: false });
const primaryFile = computed(() => preference.format === 'zugferd' ? 'Nur ZUGFeRD-PDF'
  : preference.format === 'xrechnung' ? 'Nur XRechnung (XML)' : 'Eine Datei je Beleg');
const deleteDialog = ref<HTMLDialogElement | null>(null), deleteTarget = ref<Contact | null>(null);
const deleteError = ref('');
function confirmDelete(contact: Contact) {
  deleteTarget.value = contact; deleteError.value = ''; deleteDialog.value?.showModal();
}
async function removeContact() {
  const contact = deleteTarget.value;
  if (!contact || busy.value) return;
  busy.value = true; deleteError.value = '';
  try {
    await $fetch(`/api/v1/outgoing/recipients/${contact.id}`, { method: 'DELETE', query: { revision: contact.revision } });
    deleteDialog.value?.close(); selected.value = null; editing.value = false;
    message.value = 'Der Adressbucheintrag wurde gelöscht. Bestehende Rechnungen behalten ihre Empfängerdaten.';
    await load();
  } catch (e) { deleteError.value = documentError(e); }
  finally { busy.value = false; }
}
let generation = 0, timer: ReturnType<typeof setTimeout> | undefined;
async function load(append = false) {
  const current = ++generation; loading.value = true; error.value = '';
  try {
    const result = await $fetch<{ items: Contact[]; has_more: boolean }>('/api/v1/outgoing/recipients', { query: { search: search.value, offset: append ? contacts.value.length : 0 } });
    if (current !== generation) return;
    contacts.value = append ? [...contacts.value, ...result.items] : result.items; more.value = result.has_more;
  } catch (e) { if (current === generation) error.value = documentError(e); }
  finally { if (current === generation) loading.value = false; }
}
function edit(contact: Contact | null) {
  preference.format = contact?.delivery_preference?.format ?? null;
  preference.include_additional_file = contact?.delivery_preference?.include_additional_file ?? false;
  selected.value = contact; creating.value = !contact; editing.value = true; error.value = ''; message.value = ''; budgetId.value = contact?.budget_id || null;
  for (const field of [...fields, ...extras]) draft[field.key] = contact?.data[field.key] || (field.key === 'kunde_land' ? 'DE' : '');
}
async function save() {
  if (!budgetId.value) { error.value = 'Bitte ein Budget als Zugriffsbereich auswählen.'; return; }
  busy.value = true; error.value = '';
  try {
    const data = Object.fromEntries(Object.entries(draft).map(([key, value]) => [key, value.trim() || null]));
    data.kunde_land = data.kunde_land?.toUpperCase() || 'DE';
    const contact = await $fetch<Contact>(creating.value ? '/api/v1/outgoing/recipients' : `/api/v1/outgoing/recipients/${selected.value!.id}`, {
      method: creating.value ? 'POST' : 'PUT', body: { budget_id: budgetId.value, revision: creating.value ? undefined : selected.value!.revision, data,
        delivery_preference: preference.format || preference.include_additional_file ? { ...preference } : null },
    });
    selected.value = contact; editing.value = false; message.value = 'Der Adressbucheintrag wurde gespeichert. Bestehende Rechnungen bleiben unverändert.';
    await load();
  } catch (e) { error.value = documentError(e); }
  finally { busy.value = false; }
}
watch(search, () => { generation++; clearTimeout(timer); timer = setTimeout(() => load(), 200); });
onMounted(() => load());
onBeforeUnmount(() => { generation++; clearTimeout(timer); });
</script>
<template>
  <div class="workspace-page addressbook">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Ausgangsrechnungen</p><h1 class="page-title">Adressbuch</h1></div>
      <template #description><p class="page-description">Empfänger wiederverwenden und Kontaktdaten aktuell halten.</p></template>
      <template #actions><button v-if="can('contacts.manage')" class="primary-button" :disabled="busy" @click="edit(null)"><AppIcon name="plus" /> Neuer Eintrag</button></template>
    </WorkspacePageHeader>
    <p v-if="message" class="success-box" role="status">{{ message }}</p>
    <div v-if="error" class="error-box" role="alert">{{ error }} <button type="button" class="secondary-button" :disabled="busy" @click="load()">Liste neu laden</button></div>
    <div class="addressbook-columns">
      <section class="surface-card card" aria-label="Adressbucheinträge">
        <label class="form-field">Empfänger suchen<input v-model="search" type="search" maxlength="100" placeholder="Name oder Firma eingeben …"></label>
        <p class="subtle">Einträge aus Ihren zugänglichen Budgets. Änderungen am Adressbuch ändern keine bereits erstellte Rechnung.</p>
        <p v-if="loading" role="status">Einträge werden geladen …</p>
        <ul class="contact-list"><li v-for="contact in contacts" :key="contact.id"><button type="button" :class="{ selected: selected?.id === contact.id }" :disabled="busy" @click="selected = contact; editing = false; message = ''"><strong>{{ contact.name }}</strong><small>{{ contact.subtitle }}</small><small>Budget B{{ contact.budget_id }}</small></button></li></ul>
        <p v-if="!loading && !contacts.length" class="subtle">Keine Einträge gefunden.</p>
        <button v-if="more" type="button" class="secondary-button" :disabled="loading" @click="load(true)">Weitere Einträge laden</button>
      </section>
      <form v-if="editing" class="surface-card card" @submit.prevent="save">
        <h2 class="section-title">{{ creating ? 'Empfänger anlegen' : 'Empfänger bearbeiten' }}</h2>
        <p class="subtle">Mit * markierte Felder sind erforderlich. Für den Rechnungsversand wird zusätzlich eine E-Mail-Adresse benötigt.</p>
        <fieldset :disabled="busy"><AutocompleteChoice v-if="creating" v-model="budgetId" kind="budget" placeholder="Budgetname oder B-Nummer …" label="Zugriffsbereich / Budget" required endpoint="/api/v1/outgoing/recipient-budgets" /><p v-else class="subtle">Zugriffsbereich: Budget B{{ budgetId }}</p>
          <div class="form-grid"><label v-for="field in fields" :key="field.key" class="form-field">{{ field.label }}{{ field.required ? ' *' : '' }}<input v-model="draft[field.key]" :type="field.key === 'kunde_email' ? 'email' : 'text'" :maxlength="field.max" :required="field.required" :pattern="field.key === 'kunde_land' ? '[A-Za-z]{2}' : undefined"></label></div>
          <section class="shipping" aria-labelledby="shipping-title">
            <h3 id="shipping-title">Versandpräferenz <span class="subtle">(optional)</span></h3>
            <div class="form-grid">
              <label class="form-field">Bevorzugtes Rechnungsformat
                <select v-model="preference.format">
                  <option :value="null">Keine Vorgabe</option>
                  <option value="zugferd">ZUGFeRD</option>
                  <option value="xrechnung">XRechnung</option>
                </select>
              </label>
              <label class="form-field">E-Mail-Anhänge
                <select v-model="preference.include_additional_file">
                  <option :value="false">{{ primaryFile }}</option>
                  <option :value="true">PDF und XML separat</option>
                </select>
              </label>
            </div>
            <p class="subtle">Die Auswahl gilt für neue Belege. Beim Versand können Sie die Anhänge für eine einzelne E-Mail ändern.</p>
          </section>
          <details><summary>Zusätzliche Angaben für E-Rechnungen</summary><div class="form-grid"><label v-for="field in extras" :key="field.key" class="form-field">{{ field.label }}<input v-model="draft[field.key]" :maxlength="field.max"></label></div></details>
          <div class="contact-actions"><button type="submit" class="primary-button">{{ busy ? 'Wird gespeichert …' : 'Eintrag speichern' }}</button><button type="button" class="secondary-button" @click="editing = false">Abbrechen</button></div>
        </fieldset>
      </form>
      <section v-else-if="selected" class="surface-card card">
        <h2 class="section-title">{{ selected.name }}</h2><p><template v-if="selected.data.kunde_adresszusatz">{{ selected.data.kunde_adresszusatz }}<br></template>{{ selected.data.kunde_adresse }}<br>{{ selected.data.kunde_plz }} {{ selected.data.kunde_ort }}<br>{{ selected.data.kunde_land }}</p><p>{{ selected.data.kunde_email || 'Keine E-Mail-Adresse hinterlegt' }}</p><p v-if="selected.data.lieferant_id">Lieferantenkennung {{ selected.data.lieferant_id }}</p>
        <section class="shipping">
          <h3>Versandpräferenz</h3>
          <p>{{ selected.delivery_preference?.format === 'zugferd' ? 'ZUGFeRD' : selected.delivery_preference?.format === 'xrechnung' ? 'XRechnung' : 'Keine Formatvorgabe' }}
            · {{ selected.delivery_preference?.include_additional_file ? 'PDF und XML getrennt' : 'Eine Datei je Beleg' }}</p>
        </section>
        <div class="contact-actions"><button v-if="can('contacts.manage')" class="secondary-button" @click="edit(selected)">Eintrag bearbeiten</button><NuxtLink v-if="can('invoice.write')" class="primary-button" :to="{ path: '/rechnungen/NeueRechnung', query: { recipient: selected.id } }">Rechnung schreiben</NuxtLink></div>
        <div v-if="can('contacts.manage')" class="delete-action"><button type="button" class="secondary-button delete-button" :disabled="busy" @click="confirmDelete(selected)">Eintrag löschen</button></div>
      </section>
      <section v-else class="surface-card card empty-state"><h2 class="section-title">Empfänger auswählen</h2><p>Öffnen Sie einen Eintrag, um die Kontaktdaten anzusehen{{ can('contacts.manage') ? ' oder zu bearbeiten' : '' }}.</p></section>
    </div>
    <dialog ref="deleteDialog" class="contact-delete-dialog" aria-labelledby="contact-delete-title" @cancel="busy && $event.preventDefault()">
      <h2 id="contact-delete-title" class="section-title">Adressbucheintrag löschen?</h2>
      <p><strong>{{ deleteTarget?.name }}</strong><br><span class="subtle">Zugriffsbereich: Budget B{{ deleteTarget?.budget_id }}</span></p>
      <p>Der Eintrag wird aus dem Adressbuch entfernt. Bestehende Rechnungen und ihre Empfängerdaten bleiben erhalten.</p>
      <p v-if="deleteError" class="error-box" role="alert">{{ deleteError }}</p>
      <div class="contact-actions"><button type="button" class="secondary-button" :disabled="busy" autofocus @click="deleteDialog?.close()">Abbrechen</button><button type="button" class="primary-button" :disabled="busy" @click="removeContact">{{ busy ? 'Wird gelöscht …' : 'Eintrag löschen' }}</button></div>
    </dialog>
  </div>
</template>
<style scoped>
.shipping {display:grid;gap:12px;padding:16px 0;border-block:1px solid var(--line);min-width:0}
.shipping h3,.shipping p {margin:0;font-size:14px}
.shipping h3 span {font-weight:400}
.shipping .form-grid {grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr))}
.shipping label,.shipping select {min-width:0;max-width:100%}
.delete-action{border-top:1px solid var(--line);padding-top:16px}.delete-button{color:var(--danger-text)}.contact-delete-dialog{width:min(480px,calc(100% - 32px));border:1px solid var(--line);border-radius:13px;padding:24px;color:var(--text);max-height:calc(100dvh - 32px);overflow:auto}.contact-delete-dialog::backdrop{background:#10182888}.contact-delete-dialog>*+*{margin-top:18px}.contact-delete-dialog .contact-actions{justify-content:flex-end}
.addressbook-columns{display:grid;grid-template-columns:minmax(280px,.8fr) minmax(0,1.2fr);gap:24px;align-items:start}.card{padding:24px;display:grid;gap:18px;min-width:0}.card p{overflow-wrap:anywhere}.card fieldset{display:grid;gap:20px;padding:0;min-width:0;border:0}.contact-list{list-style:none;padding:0;margin:0}.contact-list li+li{border-top:1px solid var(--line)}.contact-list button{display:grid;gap:5px;width:100%;padding:16px 12px;text-align:left;border-radius:8px;overflow-wrap:anywhere}.contact-list button:hover,.contact-list .selected{background:var(--accent-soft)}.contact-list small{color:var(--muted)}.contact-actions{display:flex;flex-wrap:wrap;gap:12px}.contact-actions a{white-space:normal}.success-box{background:var(--success-bg);color:var(--success-text);padding:16px;margin-bottom:20px;border-radius:10px}summary{cursor:pointer;margin-bottom:16px}.error-box{margin-bottom:20px}
@media(max-width:1000px){.addressbook-columns{grid-template-columns:1fr}.card{padding:20px}}
</style>
