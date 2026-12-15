<template>
  <div class="workspace-page mailbox-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Rechnungspostfach</h1>
      </div>
      <template #description><p class="page-description">Rechnungen zentral empfangen und versenden. Die Postfachanbindung ist unabhängig vom gewählten Anmeldedienst.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="perform(load)">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <section v-if="config" class="surface-card card">
      <h2 class="section-title">{{ config.active ? 'Aktives Postfach' : 'Noch kein Postfach aktiviert' }}</h2>
      <p v-if="config.active"><strong>{{ config.active.label }}</strong> · {{ config.active.address }} · {{ config.active.kind === 'microsoft' ? 'Microsoft 365' : 'IMAP / SMTP' }}</p>
      <p v-else>Für den automatischen Rechnungseingang und den Versand ein eigenes Postfach vorbereiten, testen und aktivieren.</p>
      <div class="status-grid"><div><span class="subtle">Letzter erfolgreicher Abruf</span><strong>{{ date(config.sync?.last_success_at ?? null) }}</strong></div>
        <div><span class="subtle">Versandwarteschlange</span><strong>{{ config.queued }} offen · {{ config.unresolved }} ungeklärt</strong></div></div>
      <p v-if="config.sync?.last_error_code" class="error-box">{{ config.sync.last_error_code === 'GRAPH_UNSAFE_URL' ? 'Microsoft hat einen Synchronisierungslink geliefert, der nicht sicher diesem Postfach zugeordnet werden konnte. Der Abruf wurde zum Schutz Ihrer Daten gestoppt. Bitte die App aktualisieren; bleibt der Fehler bestehen, den Betreiber kontaktieren. Ein neuer Clientschlüssel ist dafür nicht erforderlich.' : `Der letzte Abruf konnte nicht abgeschlossen werden (${config.sync.last_error_code}). Verbindung und Postfachberechtigungen prüfen.` }}</p>
      <p class="subtle">Beim Abruf bleiben Nachrichten unverändert. Nach der Bearbeitung markiert die App Nachrichten als gelesen. Übernommene Rechnungen verschiebt sie nach „Bearbeitet“, Spam und Betrugsverdacht nach „Spam“. Eindeutig zugeordnete Zustellberichte werden erst nach Klärung nach „Unzustellbar“ verschoben. Fehlende Unterordner im überwachten Posteingang werden angelegt. IMAP benötigt dafür Schreibrechte und die MOVE-Erweiterung. Unklare Rechnungsanhänge erscheinen beim Sekretariat.</p>
    </section>
    <section class="surface-card card">
      <h2 class="section-title">1. Verbindung vorbereiten</h2>
      <label class="form-field connection-kind">Anbindung<select v-model="form.kind"><option value="microsoft">Microsoft 365 Exchange</option><option value="imap_smtp">IMAP / SMTP</option></select></label>
      <AdminMailboxGuide v-if="config" :key="form.kind" v-model:client-id="form.client_id" v-model:address="form.address" :kind="form.kind" :initial-open="!config.active" />
      <form class="mail-form" @submit.prevent="save">
        <label class="form-field">Bezeichnung<input v-model="form.label" required maxlength="80" placeholder="Rechnungspostfach"></label>
        <label class="form-field wide">Postfach- und Absenderadresse<input v-model="form.address" type="email" required maxlength="254" autocomplete="off" placeholder="rechnungen@verein.example.org"></label>
        <label class="form-field">Nachrichten importieren ab<input v-model="form.import_since" type="date" min="1970-01-01" :max="today" required></label>
        <div class="checks"><label><input v-model="form.incoming_enabled" type="checkbox"> Eingang abrufen</label><label><input v-model="form.outgoing_enabled" type="checkbox"> Versand aktivieren</label></div>
        <template v-if="form.kind === 'microsoft'">
          <p class="subtle wide">In Microsoft Entra eine eigene App registrieren. Für den Postfachzugriff Application Mail.ReadWrite und Application Mail.Send per Exchange-Anwendungs-RBAC auf dieses Postfach beschränken. Zusätzliche mandantenweite Berechtigungen können diese Beschränkung aufheben.</p>
          <a class="wide" href="https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac" target="_blank" rel="noopener noreferrer">Microsoft-Anleitung für die Postfachbeschränkung ↗</a>
          <label class="form-field">Mandanten-ID (Tenant-ID)<input v-model="form.tenant_id" required maxlength="36" spellcheck="false" autocomplete="off"></label>
          <label class="form-field">Anwendungs-ID (Client-ID)<input v-model="form.client_id" required maxlength="36" spellcheck="false" autocomplete="off"></label>
          <label class="form-field wide">Geheimer Clientschlüssel<input v-model="form.client_secret" type="password" maxlength="4096" autocomplete="new-password" :placeholder="secretPlaceholder('client_secret')"></label>
        </template>
        <template v-else>
          <h3 class="wide">Eingang · IMAP mit TLS</h3>
          <label class="form-field">IMAP-Server<input v-model="form.imap_host" required maxlength="253" placeholder="imap.example.org" autocomplete="off"></label>
          <label class="form-field">Port<input v-model.number="form.imap_port" type="number" min="1" max="65535" required></label>
          <label class="form-field">Benutzername<input v-model="form.imap_user" required maxlength="254" autocomplete="off"></label>
          <label class="form-field">Passwort / App-Passwort<input v-model="form.imap_password" type="password" maxlength="4096" autocomplete="new-password" :placeholder="secretPlaceholder('imap_password')"></label>
          <label class="form-field wide">Ordner<input v-model="form.imap_folder" required maxlength="255"></label>
          <h3 class="wide">Ausgang · SMTP mit TLS</h3>
          <label class="form-field">SMTP-Server<input v-model="form.smtp_host" required maxlength="253" placeholder="smtp.example.org" autocomplete="off"></label>
          <label class="form-field">Port<input v-model.number="form.smtp_port" type="number" min="1" max="65535" required></label>
          <label class="form-field">Verschlüsselung<select v-model="form.smtp_security" @change="form.smtp_port = form.smtp_security === 'tls' ? 465 : 587"><option value="starttls">STARTTLS (üblicherweise 587)</option><option value="tls">TLS ab Verbindungsbeginn (üblicherweise 465)</option></select></label>
          <label class="form-field">Benutzername<input v-model="form.smtp_user" required maxlength="254" autocomplete="off"></label>
          <label class="form-field wide">Passwort / App-Passwort<input v-model="form.smtp_password" type="password" maxlength="4096" autocomplete="new-password" :placeholder="secretPlaceholder('smtp_password')"></label>
        </template>
        <p class="subtle wide">Gespeicherte Geheimnisse werden nicht zurückgegeben. Ein leeres Passwortfeld behält vorhandene Zugangsdaten nur bei unverändertem Konto und Server. Bei einem Wechsel sind neue Zugangsdaten nötig.</p>
        <div class="actions wide"><button class="primary-button" :disabled="busy || !config">Entwurf speichern</button><button type="button" class="secondary-button" :disabled="busy || !config?.candidate" @click="discard">Entwurf verwerfen</button></div>
      </form>
    </section>
    <section v-if="config?.candidate" class="surface-card card">
      <h2 class="section-title">2. Gespeicherten Entwurf testen und aktivieren</h2>
      <p><strong>{{ config.candidate.label }}</strong> · {{ config.candidate.address }}</p>
      <p class="subtle">Der Verbindungstest meldet sich am Server an und prüft den Postfachzugriff. Er versendet keine Nachricht. Bei Microsoft muss die tatsächliche Versandberechtigung anschließend mit einer bewusst ausgewählten Rechnung geprüft werden.</p>
      <p v-if="config.tested_revision === config.candidate.revision" class="notice">Verbindung erfolgreich geprüft: {{ date(config.tested_at) }}. Die Freigabe gilt 30 Minuten für diesen gespeicherten Entwurf.</p>
      <label v-if="config.queued" class="check"><input v-model="confirmQueued" type="checkbox"> Offene Nachrichten mit unveränderter Absenderadresse über den neuen Versandweg übernehmen.</label>
      <div class="actions"><button class="secondary-button" :disabled="busy" @click="test">Verbindung testen</button>
        <button class="primary-button" :disabled="busy || config.tested_revision !== config.candidate.revision" @click="activate">Dieses Postfach aktivieren</button></div>
    </section>
    <p class="subtle">Die Aktivierung verwendet den gespeicherten Entwurf. Ungespeicherte Änderungen im Formular werden nicht übernommen.</p>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth', 'admin'] });
type Kind = 'microsoft' | 'imap_smtp';
interface Mailbox {
  revision?: string; kind: Kind; label: string; address: string; incoming_enabled: boolean; outgoing_enabled: boolean; import_since: string;
  tenant_id?: string; client_id?: string; client_secret?: string; client_secret_configured?: boolean;
  imap_host?: string; imap_port: number; imap_user?: string; imap_password?: string; imap_password_configured?: boolean; imap_folder: string;
  smtp_host?: string; smtp_port: number; smtp_security: 'starttls' | 'tls'; smtp_user?: string; smtp_password?: string; smtp_password_configured?: boolean;
}
interface Configuration { revision: number; active: Mailbox | null; candidate: Mailbox | null; tested_revision: string | null; tested_at: string | null;
  queued: number; unresolved: number; sync: { last_success_at: string | null; last_error_code: string | null } | null }
const today = new Date().toISOString().slice(0, 10);
const base = '/api/v1/admin/mailbox';
const config = ref<Configuration | null>(null);
const busy = ref(false); const error = ref(''); const notice = ref(''); const confirmQueued = ref(false);
const defaults = (): Mailbox => ({ kind: 'microsoft', label: 'Rechnungspostfach', address: '', incoming_enabled: true, outgoing_enabled: true,
  import_since: new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10), tenant_id: '', client_id: '', client_secret: '',
  imap_host: '', imap_port: 993, imap_user: '', imap_password: '', imap_folder: 'INBOX',
  smtp_host: '', smtp_port: 587, smtp_security: 'starttls', smtp_user: '', smtp_password: '' });
const form = reactive<Mailbox>(defaults());
const date = (value: string | null) => value ? new Date(value.endsWith('Z') ? value : value + 'Z').toLocaleString('de-DE') : 'Noch kein erfolgreicher Abruf';
const secretPlaceholder = (name: 'client_secret' | 'imap_password' | 'smtp_password') =>
  (config.value?.candidate || config.value?.active)?.[`${name}_configured`] ? 'Gespeichert – leer lassen zum Beibehalten' : 'Geheimnis eingeben';
async function load() {
  config.value = await $fetch<Configuration>(base);
  Object.assign(form, defaults(), config.value.candidate || config.value.active || {});
  form.client_secret = ''; form.imap_password = ''; form.smtp_password = '';
}
async function perform(work: () => Promise<void>) {
  busy.value = true; error.value = ''; notice.value = '';
  try { await work(); } catch (e) {
    const detail = (e as { data?: { detail?: string | { message?: string } } }).data?.detail;
    error.value = typeof detail === 'string' ? detail : detail?.message || 'Bitte Eingaben prüfen oder neu laden. Die Verbindung konnte nicht abgeschlossen werden.';
  } finally { busy.value = false; }
}
function save() { return perform(async () => {
  const payload = Object.fromEntries(Object.keys(defaults()).map(key => [key, form[key as keyof Mailbox]]));
  await $fetch(base + '/candidate', { method: 'PUT', body: { revision: config.value!.revision, mailbox: payload } });
  await load(); notice.value = 'Entwurf gespeichert. Jetzt die Verbindung testen.';
}); }
function test() { return perform(async () => {
  await $fetch(base + '/candidate/test', { method: 'POST', body: { revision: config.value!.revision } });
  await load(); notice.value = 'Verbindung erfolgreich getestet. Es wurde keine Nachricht versendet.';
}); }
function discard() { return perform(async () => {
  await $fetch(base + '/candidate', { method: 'DELETE', body: { revision: config.value!.revision } });
  await load(); notice.value = 'Entwurf verworfen.';
}); }
function activate() { return perform(async () => {
  await $fetch(base + '/activate', { method: 'POST', body: { revision: config.value!.revision, confirm_queued_migration: confirmQueued.value } });
  confirmQueued.value = false; await load(); notice.value = 'Postfach aktiviert. Der Abruf beginnt automatisch.';
}); }
onMounted(() => perform(load));
</script>
<style scoped>
.card { padding: clamp(18px, 3vw, 30px); margin-bottom: 22px; }.card p { line-height: 1.6; }
.mail-form, .status-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; margin-top: 20px; }
.wide { grid-column: 1 / -1; }.connection-kind { margin:20px 0; max-width:420px; }.mail-form h3 { margin: 12px 0 0; }.actions, .checks { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
.checks label, .check { display: flex; gap: 10px; align-items: center; min-height: 44px; }.check { margin: 16px 0; }.status-grid strong, .status-grid span { display: block; overflow-wrap: anywhere; }
.notice { background: var(--surface-subtle); border: 1px solid var(--line); border-radius: 10px; padding: 14px; color: var(--success-text); }
@media (max-width: 640px) { .mail-form, .status-grid { grid-template-columns: minmax(0, 1fr); }.actions > button { flex: 1 1 100%; } }
</style>
