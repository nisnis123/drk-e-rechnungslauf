<template>
  <div class="workspace-page outbox-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Rechnungsversand</p><h1 class="page-title">Versandkontrolle</h1></div>
      <template #description><p class="page-description">Offene und ungeklärte Versandvorgänge prüfen. Eine Serverannahme bestätigt noch keine Zustellung beim Empfänger.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <form class="actions filters" @submit.prevent="search">
      <label class="form-field">Anzeige<select v-model="state" :disabled="busy || !!filter" @change="skip = 0; perform(load)"><option value="open">Offene und ungeklärte Vorgänge</option><option value="all">Alle Versandvorgänge</option></select></label>
      <label class="form-field">Suchen nach<select v-model="searchBy" :disabled="busy"><option value="mail_id">Versand-ID</option><option value="request_id">Support-Referenz</option></select></label>
      <label class="form-field reference-input">Vollständige ID<input v-model.trim="reference" type="search" maxlength="36" placeholder="ID einfügen" :disabled="busy" ></label>
      <button class="secondary-button" :disabled="busy">Suchen</button>
      <button v-if="filter" type="button" class="secondary-button" :disabled="busy" @click="reference = ''; search()">Zurücksetzen</button>
    </form>
    <p v-if="!busy && !items.length" class="surface-card empty-state">Keine Versandvorgänge in dieser Ansicht.</p>
    <article v-for="mail in items" :key="mail.id" class="surface-card item">
      <div class="heading"><h2>{{ labels[mail.state] || mail.state }}</h2><span class="subtle">{{ date(mail.created_at) }}</span></div>
      <p><strong>Von:</strong> {{ mail.sender }}<br><strong>An:</strong> {{ mail.recipients.join(', ') }}</p>
      <p class="subtle">Versandversuche: {{ mail.attempt_count }} · Letzter Versuch: {{ date(mail.attempted_at) }}</p>
      <p class="reference subtle">Versand-ID <code>{{ mail.id }}</code><br v-if="mail.attempt_id"><template v-if="mail.attempt_id">Letzte Versuchs-ID <code>{{ mail.attempt_id }}</code></template></p>
      <MailDiagnostics
        v-if="mail.diagnostic_until || ['queued','sending','uncertain'].includes(mail.state)"
        :mail-id="mail.id" :until="mail.diagnostic_until" @change="mail.diagnostic_until = $event" />
      <p v-if="mail.error_code" class="error-box">{{ mail.error_code === 'DELIVERY_NOT_CONFIRMED' ? 'Die Annahme der Nachricht wurde nicht eindeutig bestätigt. Die App sendet nicht automatisch erneut.' : mail.error_code === 'DOCUMENT_PREPARATION_FAILED' ? 'Die Rechnungsdokumente konnten vor dem Versand nicht mit aktuellen Datumsangaben geprüft werden. Es wurde keine Nachricht verschickt. Bitte die Dokumentverarbeitung prüfen und den Versand erneut freigeben.' : mail.error_code }}</p>
      <p v-if="mail.provider_reference?.provider_message_id" class="reference subtle">Microsoft-Nachrichten-ID: {{ mail.provider_reference.provider_message_id }}</p>
      <div class="actions"><NuxtLink v-if="mail.invoice_id" class="secondary-button" :to="(mail.invoice_outgoing ? '/rechnungen/RechnungsDetails?id=' : '/rechnungen/RechnungseingangEinzelansicht?id=') + mail.invoice_id">Rechnung öffnen</NuxtLink>
        <button v-if="['uncertain', 'sending'].includes(mail.state) && editing !== mail.id" class="secondary-button" :disabled="busy" @click="editing = mail.id; checked = false; stopped = false; reason = ''">Versand klären</button></div>
      <form v-if="editing === mail.id" class="resolution" @submit.prevent="resolve(mail)">
        <h3>Erst im Postfach oder beim Mailbetreiber prüfen</h3>
        <p>„Gesendete Elemente“, Empfänger und gegebenenfalls die Nachrichtennachverfolgung prüfen. Ein erneuter Versand kann eine zweite Rechnungsmail auslösen. Im Zweifel zunächst den Empfänger kontaktieren.</p>
        <label class="form-field">Festgestelltes Ergebnis<select v-model="action"><option value="confirm_sent">Versand wurde außerhalb der App bestätigt</option><option value="retry">Nach Prüfung einen weiteren Versand versuchen</option></select></label>
        <label class="form-field">Prüfergebnis und Begründung<textarea v-model="reason" required minlength="10" maxlength="500" rows="3" /></label>
        <label class="check"><input v-model="checked" type="checkbox" required> Ich habe den Versand außerhalb der App geprüft und das Ergebnis dokumentiert.</label>
        <label v-if="mail.state === 'sending'" class="check"><input v-model="stopped" type="checkbox" required> Der Betreiber hat den Versanddienst angehalten. Seit Beginn dieses Versuchs ist mindestens eine Stunde vergangen.</label>
        <div class="actions"><button class="primary-button" :disabled="busy || !checked || reason.trim().length < 10">{{ action === 'retry' ? 'Erneuten Versand veranlassen' : 'Als gesendet bestätigen' }}</button><button type="button" class="secondary-button" :disabled="busy" @click="editing = null">Abbrechen</button></div>
      </form>
    </article>
    <nav v-if="total > 25" class="actions pagination" aria-label="Versandseiten"><button class="secondary-button" :disabled="busy || !skip" @click="skip -= 25; perform(load)">Zurück</button><span>Seite {{ Math.floor(skip / 25) + 1 }}</span><button class="secondary-button" :disabled="busy || skip + 25 >= total" @click="skip += 25; perform(load)">Weiter</button></nav>
  </div>
</template>
<script setup lang="ts">
import { referencePattern, supportReference } from '~/utils/supportReference';

definePageMeta({ middleware: ['auth'] });
interface Mail { id: string; diagnostic_until: string | null; invoice_id: string | null; invoice_outgoing: boolean | null; sender: string; recipients: string[]; state: string; created_at: string; attempted_at: string | null; attempt_id: string | null; attempt_count: number; error_code: string | null; provider_reference: { provider_message_id?: string } | null }
const base = '/api/v1/mail-outbox'; const items = ref<Mail[]>([]); const state = ref('open'); const skip = ref(0); const total = ref(0);
const busy = ref(false); const error = ref(''); const notice = ref(''); const editing = ref<string | null>(null);
const checked = ref(false); const stopped = ref(false); const reason = ref(''); const action = ref('confirm_sent');
const labels: Record<string, string> = { cancelled: 'Durch Benachrichtigungseinstellung ersetzt', queued: 'Wartet auf Versand', sending: 'Versand läuft', uncertain: 'Versand ungeklärt', sent: 'Vom Server angenommen / bestätigt' };
const date = (value: string | null) => value ? new Date(value.endsWith('Z') ? value : value + 'Z').toLocaleString('de-DE') : 'Noch kein Versuch';
const searchBy = ref('mail_id');
const reference = ref('');
const filter = ref<Record<string, string> | null>(null);
function search() {
  if (reference.value && !referencePattern.test(reference.value)) {
    error.value = 'Bitte eine vollständige ID mit Bindestrichen eingeben.';
    return;
  }
  filter.value = reference.value ? { [searchBy.value]: reference.value } : null;
  state.value = filter.value ? 'all' : 'open';
  skip.value = 0;
  editing.value = null;
  items.value = [];
  total.value = 0;
  return perform(load);
}
async function load() {
  const result = await $fetch<{ items: Mail[]; total: number }>(base,
    { query: { skip: skip.value, state: state.value, ...filter.value } });
  items.value = result.items;
  total.value = result.total;
}
async function perform(work: () => Promise<void>) {
  busy.value = true; error.value = ''; notice.value = '';
  try { await work(); } catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    error.value = (typeof detail === 'string' ? detail : 'Versandkontrolle konnte nicht abgeschlossen werden. Bitte neu laden.') + supportReference(e);
  } finally { busy.value = false; }
}
function resolve(mail: Mail) { return perform(async () => {
  await $fetch(base + '/' + mail.id + '/resolve', { method: 'POST', body: { attempt_id: mail.attempt_id, action: action.value, reason: reason.value, confirmed_external_check: checked.value, confirmed_worker_stopped: stopped.value } });
  editing.value = null; await load(); notice.value = 'Prüfergebnis protokolliert und Versandvorgang aktualisiert.';
}); }
onMounted(() => perform(load));
</script>
<style scoped>
.filters { align-items: end; }.reference-input { flex: 1 1 320px; min-width: 0; }
.item { padding: clamp(18px, 3vw, 28px); margin: 18px 0; }.item p { line-height: 1.6; overflow-wrap: anywhere; }.heading { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 12px; }.heading h2 { font-size: 1.15rem; margin: 0; }
.filter { max-width: 420px; }.actions { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }.resolution { display: grid; gap: 16px; margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--line); }.resolution h3, .resolution p { margin: 0; }.check { display: flex; align-items: start; gap: 10px; line-height: 1.5; }.check input { margin-top: 5px; }.reference { font-size: .8rem; }.notice { padding: 16px; background: var(--surface-subtle); border-radius: 10px; color: var(--success-text); }.pagination { justify-content: center; margin: 24px 0; }
@media (max-width: 640px) { .actions > * { flex: 1 1 auto; } }
</style>
