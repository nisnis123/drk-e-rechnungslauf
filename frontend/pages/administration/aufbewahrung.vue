<script setup lang="ts">
type Years = { invoices: number; ledger: number; correspondence: number };
type Kind = 'invoices' | 'ledger' | 'inbox' | 'outbox';
type Scope = 'all' | 'year' | 'invoice' | 'budget' | 'inbox' | 'outbox';
type Hold = { id: string; scope: Scope; target_id: string; kind: string; reason: string; created_at: string };
type Run = { id: string; created_at: string; kind: Kind; examined: number; deleted: number; blocked: number; policy_revision: number };
type State = { revision: number; enabled: boolean; years: Years; defaults: Years; holds: Hold[]; runs: Run[]; last_run_at: string | null; next_run_at: string | null; last_error: string | null };
type Candidate = { kind: Kind; scope: Scope; id: string; label: string; eligible: boolean; delete_from: string | null; reasons: string[] };
type Preview = { items: Candidate[]; next: string | null; revision: number };
const base = '/api/v1/admin/retention';
const ledgerBudgetEndpoint = base + '/budgets';
const holdBudgetEndpoint = base + '/hold-budgets';
const state = ref<State | null>(null);
const draft = reactive({ enabled: false, years: { invoices: 8, ledger: 10, correspondence: 6 } as Years });
const error = ref('');
const notice = ref('');
const busy = ref(false);
const resetPending = ref(false);
const runPending = ref(false);
const kind = ref<Kind>('invoices');
const target = ref('');
const preview = ref<Preview | null>(null);
const hold = reactive({ scope: 'all' as Scope, target_id: '', kind: 'examination', reason: '' });
const releaseId = ref('');
const releaseReason = ref('');
const fields: { key: keyof Years; label: string; detail: string }[] = [
  { key: 'invoices', label: 'Rechnungen und Belege', detail: 'Originaldateien, Positionen und Rechnungshistorie' },
  { key: 'ledger', label: 'Buchungsjournale', detail: 'Buchungen und Stornos abgeschlossener, archivierter Budgets' },
  { key: 'correspondence', label: 'Geschäftskorrespondenz', detail: 'Abgeschlossene Eingangs- und versandte Ausgangsnachrichten' },
];
const names: Record<Kind, string> = { invoices: 'Rechnungen', ledger: 'Buchungsjournale', inbox: 'Posteingang', outbox: 'Postausgang' };
const scopes: Record<Scope, string> = { all: 'Gesamter Bestand', year: 'Kalenderjahr', invoice: 'Rechnung', budget: 'Budget einschließlich Journal und Belegen', inbox: 'Eingangsnachricht', outbox: 'Ausgangsnachricht' };
const dirty = computed(() => state.value && (draft.enabled !== state.value.enabled || JSON.stringify(draft.years) !== JSON.stringify(state.value.years)));
const valid = computed(() => state.value && fields.every(({ key }) => Number.isInteger(draft.years[key]) && draft.years[key] >= state.value!.defaults[key] && draft.years[key] <= 100));
function timestamp(value: string | null) { return value ? new Date(value.endsWith('Z') ? value : value + 'Z').toLocaleString('de-DE') : 'Noch kein Lauf'; }
function replace(value: State, keepDraft = false) { state.value = value; if (!keepDraft) { draft.enabled = value.enabled; draft.years = { ...value.years }; } }
async function perform(action: () => Promise<void>) {
  busy.value = true; error.value = ''; notice.value = '';
  try { await action(); } catch (e: unknown) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    error.value = typeof detail === 'string' ? detail : 'Die Aktion konnte nicht ausgeführt werden. Eingaben prüfen oder neu laden.';
  } finally { busy.value = false; }
}
async function load() { await perform(async () => { replace(await $fetch<State>(base)); preview.value = null; }); }
async function check(after?: string) {
  await perform(async () => { preview.value = await $fetch<Preview>(base + '/preview', { query: { kind: kind.value, target: target.value.trim() || undefined, after } }); });
}
async function save() {
  await perform(async () => { replace(await $fetch<State>(base, { method: 'PUT', body: { revision: state.value!.revision, ...draft } })); preview.value = null; notice.value = 'Aufbewahrungsregeln gespeichert.'; });
}
async function standard() {
  await perform(async () => { replace(await $fetch<State>(base + '/standard', { method: 'POST', body: { revision: state.value!.revision } })); resetPending.value = false; preview.value = null; notice.value = 'Gesetzliche Standardfristen übernommen. Bestehende Sperren bleiben aktiv.'; });
}
function prepareHold(row: Candidate) { hold.scope = row.scope; hold.target_id = row.id; document.getElementById('hold-reason')?.focus(); }
async function addHold() {
  await perform(async () => { replace(await $fetch<State>(base + '/holds', { method: 'POST', body: { revision: state.value!.revision, ...hold } }), true); hold.reason = ''; preview.value = null; notice.value = 'Löschsperre gesetzt. Sie gilt bis zur begründeten Aufhebung.'; });
}
async function release() {
  await perform(async () => { replace(await $fetch<State>(`${base}/holds/${releaseId.value}/release`, { method: 'POST', body: { revision: state.value!.revision, reason: releaseReason.value } }), true); releaseId.value = ''; releaseReason.value = ''; preview.value = null; notice.value = 'Löschsperre aufgehoben. Die regulären Fristen gelten weiterhin.'; });
}
async function run() {
  await perform(async () => {
    const result = await $fetch<{ deleted: number; examined: number }>(base + '/run', { method: 'POST', body: { revision: state.value!.revision } });
    replace(await $fetch<State>(base)); runPending.value = false; preview.value = null;
    notice.value = `${result.examined} Datensätze geprüft, ${result.deleted} gelöscht. Weitere Pakete verarbeitet der Hintergrunddienst.`;
  });
}
onMounted(load);
</script>

<template>
  <div class="workspace-page retention-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Administration</p><h1 class="page-title">Aufbewahrung &amp; Löschung</h1></div>
      <template #description><p class="page-description">Fristen festlegen, Prüfungen und Streitfälle schützen und Löschläufe nachvollziehen.</p></template>
      <template #actions><button class="secondary-button" :disabled="busy" @click="load">Neu laden</button></template>
    </WorkspacePageHeader>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="!state && !error">Löschverwaltung wird geladen …</p>
    <template v-if="state">
      <section class="panel" aria-labelledby="policy-title">
        <h2 id="policy-title">Aufbewahrungsfristen</h2>
        <p>Die Frist beginnt am Ende des maßgeblichen Kalenderjahres (Deutschland). Neuere Nachweise und längere Fristen verknüpfter Daten verlängern die Aufbewahrung. Offene Vorgänge bleiben geschützt.</p>
        <form @submit.prevent="save">
          <div class="periods">
            <label v-for="field in fields" :key="field.key" class="form-field"><strong>{{ field.label }}</strong><small>{{ field.detail }}</small>
              <span class="year-input"><input v-model.number="draft.years[field.key]" type="number" required step="1" :min="state.defaults[field.key]" max="100" :disabled="busy" :aria-label="`${field.label}: Jahre`"> Jahre</span>
              <small>Gesetzlicher Mindestwert: {{ state.defaults[field.key] }} Jahre</small>
            </label>
          </div>
          <p>Kürzere Fristen sind gesperrt. Jeder Löschlauf prüft die gespeicherten Mindestfristen erneut und bricht bei ungültigen Werten ohne Löschung ab.</p>
          <label class="toggle"><input v-model="draft.enabled" type="checkbox" :disabled="busy"> Automatische Löschung aktivieren (täglicher Prüflauf)</label>
          <p v-if="draft.enabled && !state.enabled" class="notice">Mit dem Speichern wird die endgültige Löschung fälliger, ungesperrter Daten aktiviert. Prüfen Sie vorher die Vorschau und setzen Sie nötige Sperren.</p>
          <div class="actions"><button class="primary-button" :disabled="busy || !valid || !dirty">Einstellungen speichern</button><button type="button" class="secondary-button" :disabled="busy" @click="resetPending = !resetPending">Standard übernehmen</button></div>
        </form>
        <div v-if="resetPending" class="confirmation"><p>Die Fristen auf 8, 10 und 6 Jahre zurücksetzen? Längere eigene Fristen werden ersetzt. Aktivierung und Löschsperren bleiben erhalten.</p><button class="primary-button" :disabled="busy" @click="standard">Standardfristen bestätigen</button> <button class="secondary-button" @click="resetPending = false">Abbrechen</button></div>
      </section>

      <section class="panel" aria-labelledby="holds-title">
        <h2 id="holds-title">Löschsperren für Prüfungen und Streitfälle</h2>
        <p>Sperren schützen auch zugehörige Belege und Nachweise. Eine Jahressperre erfasst Daten, deren dokumentierter Zeitraum dieses Jahr umfasst. Sperren laufen nicht automatisch ab.</p>
        <form class="hold-form" @submit.prevent="addHold">
          <label class="form-field">Geltungsbereich<select v-model="hold.scope" :disabled="busy" @change="hold.target_id = ''"><option v-for="(name, scope) in scopes" :key="scope" :value="scope">{{ name }}</option></select></label>
          <AutocompleteChoice
            v-if="hold.scope === 'budget'" label="Budget" kind="budget" required :disabled="busy"
            :endpoint="holdBudgetEndpoint" :resolve-url="holdBudgetEndpoint" placeholder="Budgetname oder B-Nummer …"
            :model-value="hold.target_id ? Number(hold.target_id) : null"
            @update:model-value="hold.target_id = $event == null ? '' : String($event)" />
          <label v-else-if="hold.scope !== 'all'" class="form-field">{{ hold.scope === 'year' ? 'Kalenderjahr' : 'Datensatz-ID' }}<input v-model="hold.target_id" required maxlength="100" :disabled="busy" :inputmode="['year', 'invoice'].includes(hold.scope) ? 'numeric' : 'text'"></label>
          <label class="form-field">Anlass<select v-model="hold.kind" :disabled="busy"><option value="examination">Offene Prüfung</option><option value="dispute">Offener Streitfall</option></select></label>
          <label class="form-field wide">Begründung / Aktenzeichen<textarea id="hold-reason" v-model="hold.reason" required minlength="5" maxlength="500" rows="2" :disabled="busy" /></label>
          <button class="primary-button" :disabled="busy || hold.reason.trim().length < 5">Löschsperre setzen</button>
        </form>
        <p v-if="!state.holds.length">Keine manuell gesetzten Löschsperren.</p>
        <ul v-else class="hold-list"><li v-for="item in state.holds" :key="item.id"><div><strong>{{ scopes[item.scope] }}{{ item.scope === 'all' ? '' : ` · ${item.target_id}` }}</strong><p>{{ item.reason }}</p><small>{{ item.kind === 'dispute' ? 'Streitfall' : 'Prüfung' }} · Seit {{ timestamp(item.created_at) }}</small></div><button class="secondary-button" :disabled="busy" @click="releaseId = item.id; releaseReason = ''">Aufheben</button></li></ul>
        <form v-if="releaseId" class="confirmation" @submit.prevent="release"><label class="form-field">Warum ist die Prüfung oder der Streitfall abgeschlossen?<textarea v-model="releaseReason" required minlength="5" maxlength="500" rows="2" /></label><div class="actions"><button class="primary-button" :disabled="busy || releaseReason.trim().length < 5">Sperre begründet aufheben</button><button type="button" class="secondary-button" @click="releaseId = ''">Abbrechen</button></div></form>
      </section>

      <section class="panel" aria-labelledby="preview-title">
        <h2 id="preview-title">Vorschau prüfen</h2>
        <p>Die Vorschau verwendet die gespeicherten Regeln und löscht nichts. Verknüpfte Journale und Nachrichten werden vor Rechnungen geprüft; eine abhängige Rechnung kann deshalb erst im nächsten Paket oder Prüflauf fällig werden.</p>
        <p v-if="dirty" class="notice">Es gibt ungespeicherte Einstellungen. Die Vorschau verwendet weiterhin die gespeicherten Werte.</p>
        <form class="actions" @submit.prevent="check()"><label class="form-field">Datenart<select v-model="kind" @change="preview = null; target = ''"><option v-for="(name, value) in names" :key="value" :value="value">{{ name }}</option></select></label>
          <AutocompleteChoice
            v-if="kind === 'ledger'" label="Budget (optional)" kind="budget" :disabled="busy"
            :endpoint="ledgerBudgetEndpoint" :resolve-url="ledgerBudgetEndpoint" placeholder="Budgetname oder B-Nummer …"
            :model-value="target ? Number(target) : null"
            @update:model-value="target = $event == null ? '' : String($event); preview = null" />
          <label v-else class="form-field">ID suchen (optional)<input v-model="target" maxlength="100"></label>
          <button class="secondary-button" :disabled="busy">Vorschau laden</button>
        </form>
        <div v-if="preview" class="table-scroll"><table><thead><tr><th>Datensatz</th><th>Frühestens löschbar</th><th>Prüfung</th><th>Aktion</th></tr></thead><tbody><tr v-for="row in preview.items" :key="row.id"><td>{{ row.label }}<small class="id">ID: {{ row.id }}</small></td><td>{{ row.delete_from || 'Unbekannt' }}</td><td><strong v-if="row.eligible">Zur Löschung fällig</strong><ul v-else><li v-for="reason in row.reasons" :key="reason">{{ reason }}</li></ul></td><td><button class="secondary-button" :disabled="busy" @click="prepareHold(row)">Sperren</button></td></tr><tr v-if="!preview.items.length"><td colspan="4">Keine passenden Datensätze vorhanden.</td></tr></tbody></table></div>
        <button v-if="preview?.next" class="secondary-button" :disabled="busy" @click="check(preview!.next!)">Weitere Datensätze</button>
      </section>

      <section class="panel" aria-labelledby="runs-title">
        <h2 id="runs-title">Löschläufe</h2>
        <p><strong>{{ state.enabled ? 'Automatische Löschung aktiviert' : 'Automatische Löschung pausiert' }}</strong> · Letztes Paket: {{ timestamp(state.last_run_at) }}</p>
        <p v-if="state.last_error" class="error-box" role="alert">Der letzte Lauf ist fehlgeschlagen. Das betroffene Paket wurde vollständig zurückgerollt. Einstellungen und Hintergrunddienst prüfen.</p>
        <button class="secondary-button" :disabled="busy || !state.enabled || !!dirty" @click="runPending = !runPending">Nächstes Löschpaket ausführen</button>
        <div v-if="runPending" class="confirmation"><p>Das nächste Paket jetzt endgültig löschen? Fristen, offene Vorgänge und Sperren werden unmittelbar vor der Löschung erneut geprüft.</p><button class="primary-button" :disabled="busy" @click="run">Löschlauf bestätigen</button> <button class="secondary-button" @click="runPending = false">Abbrechen</button></div>
        <div class="table-scroll"><table><thead><tr><th>Zeitpunkt</th><th>Datenart</th><th>Geprüft</th><th>Gelöscht</th><th>Aufbewahrt</th></tr></thead><tbody><tr v-for="item in state.runs" :key="item.id"><td>{{ timestamp(item.created_at) }}</td><td>{{ names[item.kind] }}</td><td>{{ item.examined }}</td><td>{{ item.deleted }}</td><td>{{ item.blocked }}</td></tr><tr v-if="!state.runs.length"><td colspan="5">Bisher keine Löschläufe.</td></tr></tbody></table></div>
        <p class="muted">Die Routine bereinigt die Anwendungsdatenbank. Externe Postfächer und Sicherungskopien benötigen eigene Aufbewahrungsregeln. Benutzerkonten, Adressbuch, Vorlagen und allgemeine Sicherheitsereignisse werden hier nicht automatisch gelöscht.</p>
      </section>
    </template>
  </div>
</template>

<style scoped>
.retention-page { max-width: 1280px; }
.panel { background: var(--surface, #fff); border: 1px solid var(--line); border-radius: 14px; padding: 24px; margin: 20px 0; }
h2 { font-size: 1.3rem; font-weight: 700; margin-bottom: 12px; }
p { margin: 10px 0; line-height: 1.6; }
.periods { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin: 24px 0; }
.form-field { display: flex; flex-direction: column; gap: 8px; }
.year-input { display: flex; align-items: center; gap: 8px; }
.year-input input { max-width: 100px; }
input:not([type=checkbox]), select, textarea { border: 1px solid var(--field-border); border-radius: 7px; padding: 10px; background: var(--surface, #fff); color: inherit; }
.toggle { display: flex; align-items: center; gap: 10px; margin: 20px 0; }
.actions { display: flex; align-items: end; gap: 12px; flex-wrap: wrap; margin: 18px 0; }
.hold-form { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin: 20px 0; }
.wide { grid-column: 1 / -1; }
.hold-list { padding: 0; list-style: none; }
.hold-list li { display: flex; justify-content: space-between; align-items: start; gap: 16px; padding: 16px 0; border-top: 1px solid var(--line); }
.confirmation, .notice { border-left: 4px solid var(--warning-line); background: var(--warning-bg); color: var(--warning-text); padding: 14px; margin: 18px 0; }
.table-scroll { overflow-x: auto; margin: 20px 0; }
table { width: 100%; text-align: left; border-collapse: collapse; }
th, td { padding: 12px; border-bottom: 1px solid var(--line); vertical-align: top; }
td ul { padding-left: 16px; }
small, .muted { color: var(--muted); }
.id { display: block; overflow-wrap: anywhere; }
@media (max-width: 800px) { .periods, .hold-form { grid-template-columns: 1fr; } .panel { padding: 18px; } }
</style>
