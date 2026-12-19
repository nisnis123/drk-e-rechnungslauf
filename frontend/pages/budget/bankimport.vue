<script setup lang="ts">
import { allowedBudgets, approvalIssue, cents, choice, confirmedDuplicate, euros, excluded, filters, link, matchesFilter, mode, modes,
  needsAllocation, newRow, remaining, returnTotals, rowIndicator, setBudget, status, validate,
  type BankRow, type Bill, type Draft, type Filter, type Result, type Statement } from '~/services/bankImport';
import { invoiceDate } from '~/utils/invoiceDisplay';
import { documentError } from '~/services/outgoingDocument';

import { bankSessionKey, bankSessionLifetime, loadBankSession, storeBankSession } from '~/services/bankSession';
const boardName = useBoardName();

const endpoint = '/api/v1/bank-import';
const api = useApi();
const statement = ref<Statement>();
const file = shallowRef<File>();
const input = ref<HTMLInputElement>();
const cases = {
  review: ['CSV · Nachprüfung · 9 Umsätze', 'Sammelzahlung, Abschlag, Skonto und Vollzahlung, Spende, fehlende Freigaben und Rücklastschrift'],
  csv: ['CSV · 17 Umsätze', 'Zahlendreher, Spende, Sammelzahlung, Skonto, Raten und Ausnahmen'],
  xml: ['camt.053 · 3 Umsätze', 'Spende, Gebühr und ein Umsatz aus der CSV für den Doppelimport-Test'],
};
type Example = keyof typeof cases;
type Examples = Partial<Record<Example,string>>;
const examples = ref<Examples>();
const available = computed(() => (Object.keys(cases) as Example[]).filter(key=>examples.value?.[key]));
const busy = ref(false), error = ref(''), account = ref(''), search = ref(''), approved = ref(false);
const filter = ref<Filter>('all'), active = ref<BankRow>(), expanded = ref<number>();
const step = ref<'upload'|'columns'|'work'|'confirm'|'done'>('upload');
const all = ref<BankRow[]>([]);
const user = useAuth().user;
const owner = user.value?.id ?? '';
const edited = ref<Draft>();
const recovered = ref(false), cacheError = ref(false), offline = ref(false), expired = ref(false);
let created = 0, timer: ReturnType<typeof setTimeout> | undefined;
function clearSession() {
  clearTimeout(timer);
  try { sessionStorage.removeItem(bankSessionKey); } catch { cacheError.value=true; }
}
function expireAt(start:number) {
  created=start;
  clearTimeout(timer);
  timer=setTimeout(()=>{ clearSession(); expired.value=true; },Math.max(0,created+bankSessionLifetime-Date.now()));
}
function persist() {
  if (!owner || user.value?.id!==owner || !statement.value || !['work','confirm'].includes(step.value) || expired.value) return;
  try {
    storeBankSession(sessionStorage,{owner,created,rows:all.value,statement:statement.value,account:account.value,
      expanded:expanded.value,search:search.value,filter:filter.value,
      dialog:active.value ? {position:active.value.position,draft:edited.value || active.value.draft} : undefined});
    cacheError.value=false;
  } catch { cacheError.value=true; }
}
async function refreshPolicy() {
  const snapshot = statement.value;
  if (!snapshot || offline.value) return;
  const policy = await api.get<{require_allocation:boolean}>(endpoint+'/policy').catch(()=>undefined);
  if (policy && statement.value === snapshot) {
    snapshot.require_allocation = policy.require_allocation;
    if (step.value==='confirm' && !canReview.value) changeStep('work');
    persist();
  }
}
function onVisibilityChange() {
  if (document.visibilityState==='visible' && !busy.value && (step.value==='work' || step.value==='confirm')) {
    void refreshPolicy();
  }
}
function connectivity() {
  offline.value=!navigator.onLine;
  if (!offline.value) void refreshPolicy();
}
function closeDialog() { active.value=undefined; edited.value=undefined; }
watch([all,account,filter,search,expanded,active,edited,step],persist,{deep:true});
onBeforeUnmount(()=>{
  persist(); clearTimeout(timer);
  document.removeEventListener('visibilitychange',onVisibilityChange);
  window.removeEventListener('pagehide',persist);
  window.removeEventListener('online',connectivity);
  window.removeEventListener('offline',connectivity);
});
const bills = computed(() => statement.value?.invoices || {});
const budgets = computed(() => statement.value?.budgets || []);
const accounts = computed(() => [...new Map(all.value.map(r => [r.account_key,r.account])).entries()]);
const rows = computed(() => all.value.filter(r => r.account_key === account.value));
const dates = computed(() => rows.value.map(r => r.day).filter(Boolean).sort());
const period = computed(() => dates.value[0]===dates.value.at(-1) ? invoiceDate(dates.value[0]) :
  invoiceDate(dates.value[0]) + ' – ' + invoiceDate(dates.value.at(-1)));
const selected = computed(() => rows.value.filter(r => r.draft.selected && !excluded(r)).sort((a,b) => a.day.localeCompare(b.day) || a.position-b.position));
const errors = computed(() => new Map(selected.value.map(r => [r.position,validate(r,rows.value,bills.value)])));
const invalid = computed(() => selected.value.filter(r=>errors.value.get(r.position)).length);
const manualCount = computed(() => selected.value.filter(r=>r.draft.manual).length);
const manualExpenses = computed(() => selected.value.some(r=>r.draft.manual && cents(r.amount)<0));
const requireAllocation = computed(() => !!statement.value?.require_allocation);
const duplicates = computed(() => rows.value.filter(confirmedDuplicate));
const incomplete = (r:BankRow) => needsAllocation(r,errors.value.get(r.position));
const outstanding = computed(() => rows.value.filter(incomplete).length);
const canReview = computed(() => !!selected.value.length && !invalid.value && (!requireAllocation.value || !outstanding.value));
const inFilter = (r:BankRow, key:Filter) => key==='open' && requireAllocation.value ? incomplete(r) : matchesFilter(r,key);
const skipped = computed(() => rows.value.filter(r=>!excluded(r) && !r.draft.selected).length);
const billCount = computed(() => new Set(selected.value.flatMap(r=>(r.draft.reversal?.payments || r.draft.parts).map(p=>p.id))).size);
const returnCount = computed(()=>selected.value.filter(r=>r.draft.reversal).length);
const returnLabel = (r:BankRow) => [...new Set((r.draft.reversal?.payments || r.return_options || []).map(p=>p.number))].join(' · ');
const early = (row:BankRow) => approvalIssue(row,bills.value)==='early';
const late = (row:BankRow) => approvalIssue(row,bills.value)==='late';
const caution = (row:BankRow) => !!approvalIssue(row,bills.value);
const warnings = computed(()=>selected.value.filter(r=>caution(r) && r.method!=='direct_debit').length);
const failed = computed(() => selected.value.filter(r=>r.result?.error).length);
const visible = computed(() => rows.value.filter(r =>
  inFilter(r, filter.value) &&
  [r.party,r.purpose,r.reference,r.amount,euros(cents(r.amount)),returnLabel(r),...r.suggested.map(id=>bills.value[id]?.number),
    ...r.draft.parts.map(p=>bills.value[p.id]?.number),budgetFor(r)?.name].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())));
const eligible = (r: BankRow) => !excluded(r) && (r.return_token ? !!r.draft.reversal && r.draft.reviewed :
  !!r.draft.manual || (!!r.draft.parts.length && (r.auto || r.draft.reviewed)));
const selectable = computed(() => visible.value.filter(eligible));
const checked = computed(() => selectable.value.length > 0 && selectable.value.every(r=>r.draft.selected));
const mixed = computed(() => !checked.value && selectable.value.some(r=>r.draft.selected));
const total = (sign:number) => selected.value.reduce((sum,r) => sum + (sign*cents(r.amount)>0 ? cents(r.amount) : 0),0);
const budgetFor = (r: BankRow) => budgets.value.find(b => b.id===r.draft.manual?.budget_id);
const excess = (r: BankRow) => {
  const b = budgetFor(r);
  return b && cents(r.amount)<0 && cents(b.remaining) + selected.value.reduce((n,x) =>
    n + (x.draft.manual?.budget_id === b.id ? Math.min(0,cents(x.amount)) : 0),0) < 0;
};
const fields = { account:'Auftragskonto', day:'Buchungstag', value_day:'Valuta', status:'Buchungsstatus', amount:'Betrag mit Vorzeichen',
  debit:'Alternativ · Soll', credit:'Alternativ · Haben', currency:'Währung', party:'Gegenpartei', other:'Gegenkonto', purpose:'Verwendungszweck',
  type:'Buchungstext', reference:'End-to-End-Referenz', return_amount:'Rücklastschriftbetrag' };
const columns = ref<Record<string,number>>({});
const profile = reactive({ account:'', booked:false, eur:false });
const saveProfile = ref(false);
const profileKey = ref('');
async function read(next: File, custom=false) {
  if (busy.value) return;
  error.value = '';
  if (!next.size || next.size > 4*1024*1024) { error.value='Bitte eine Datei mit maximal 4 MB wählen.'; return; }
  busy.value = true;
  file.value = next;
  try {
    const body = new FormData();
    body.append('file',next);
    if (custom) body.append('profile',JSON.stringify({ ...profile, columns:Object.fromEntries(Object.entries(columns.value).filter(([,n])=>n>=0)) }));
    const data = await $fetch<Statement>(endpoint+'/preview',{ method:'POST', body });
    statement.value = data;
    if (!data.rows.length) {
      step.value = 'columns';
      if (custom) { error.value='Bitte Konto, Datum, Zweck und Betrag oder Soll und Haben sowie Status und Währung angeben.'; return; }
      columns.value = data.columns || {};
      Object.assign(profile,{account:'',booked:false,eur:false});
      saveProfile.value = false;
      const hash = await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(data.headers)));
      profileKey.value = 'bank-layout-' + Array.from(new Uint8Array(hash)).join('-');
      try {
        const saved = localStorage.getItem(profileKey.value);
        if (saved) { columns.value = JSON.parse(saved); saveProfile.value = true; }
      } catch { /* local storage is optional */ }
      return;
    }
    if (custom && profileKey.value) {
      try {
        if (saveProfile.value) localStorage.setItem(profileKey.value,JSON.stringify(columns.value));
        else localStorage.removeItem(profileKey.value);
      } catch { /* continue with the reviewed mapping */ }
    }
    all.value = data.rows.map(row=>newRow(row,data.invoices));
    data.rows = [];
    file.value = undefined;
    profile.account = '';
    account.value = accounts.value.length===1 ? accounts.value[0]![0] : '';
    expireAt(Date.now());
    step.value = 'work';
  } catch (e) { error.value = documentError(e); }
  finally { busy.value = false; }
}
function reset() {
  if (step.value==='work' && !window.confirm('Prüfliste und gespeicherte Zuordnungen dieses Imports verwerfen?')) return;
  clearSession(); closeDialog(); recovered.value=false; expired.value=false; cacheError.value=false;
  statement.value=undefined; file.value=undefined; all.value=[]; step.value='upload';
  profile.account=''; columns.value={}; profileKey.value='';
  filter.value='all'; account.value=''; search.value=''; error.value=''; approved.value=false; expanded.value=undefined;
}
function demo(format:Example, download=false) {
  const data = examples.value?.[format];
  if (!data) return;
  const name = format==='review' ? 'Bankimport-Nachpruefung.csv' : 'Bankimport-Demo.'+format;
  const sample = new File([data],name,{ type:format==='xml'?'application/xml':'text/csv' });
  if (!download) { void read(sample); return; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(sample); a.download = sample.name; a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
function pick(event: Event) {
  const el=event.target as HTMLInputElement;
  if (el.files?.[0]) void read(el.files[0]);
  el.value='';
}
function budget(row:BankRow,id:number) {
  if (!id && !row.draft.manual) return;
  setBudget(row,id);
  expanded.value = id && (cents(row.amount)<0 || validate(row,rows.value,bills.value)) ? row.position : undefined;
  if (id && !inFilter(row,filter.value) && expanded.value===row.position) filter.value='all';
}
function selectAll() {
  const on=!checked.value;
  for (const r of [...selectable.value]) r.draft.selected=on;
}
function save(draft:Draft) {
  if (active.value) active.value.draft=draft;
  closeDialog(); expanded.value=undefined;
}
function addBills(items:Bill[]) {
  for (const b of items) if (!bills.value[b.id]) bills.value[b.id]=b;
}
const badgeIcons = { duplicate:'copy', ready:'check', review:'alert', locked:'lock', open:'minus', returned:'undo' };
function badgeState(row:BankRow) {
  const state = status(row);
  if (state==='locked') return state;
  if (row.return_token && state!=='duplicate') return 'returned';
  if (state==='ready' && (caution(row) || errors.value.get(row.position))) return 'review';
  return state;
}
function tag(row:BankRow) {
  if (row.blocked) return row.blocked.includes('vorgemerkt') ? 'Vorgemerkt' : row.blocked.includes('importiert') ? 'Erfasst' : 'Gesperrt';
  if (confirmedDuplicate(row) || status(row)==='duplicate') return 'Dopplung';
  if (row.return_token) return 'Rückgabe';
  if (errors.value.get(row.position)) return 'Ergänzen';
  if (early(row) && row.draft.selected) return 'Nachprüfung';
  if (late(row) && row.draft.selected) return 'Nachträglich';
  if (row.draft.selected && row.donation_budget_id && row.draft.manual?.budget_id===row.donation_budget_id) return 'Spende';
  if (row.draft.selected) return row.draft.manual ? 'Budget' : row.draft.reviewed ? 'Bestätigt' : 'Eindeutig';
  return status(row)==='review' ? 'Prüfen' : 'Offen';
}
function changeStep(next: 'work'|'confirm'|'done') {
  if (next==='confirm' && !canReview.value) return;
  step.value=next; approved.value=false; error.value='';
  window.scrollTo({top:0});
}
async function submit() {
  if (!approved.value || busy.value || !canReview.value || offline.value || expired.value) return;
  busy.value=true; error.value='';
  try {
    const entries = [...selected.value];
    const results = await api.post<Result[]>(endpoint+'/confirm',{
      confirmed:true, rows:entries.map(r=>choice(r,rows.value,bills.value)),
      duplicates:duplicates.value.map(r=>r.return_token || r.token),
    });
    entries.forEach((r,i)=>r.result=results[i]);
    clearSession();
    changeStep('done');
    all.value=entries;
    file.value=undefined;
    for (const r of all.value) { delete r.token; delete r.return_token; }
  } catch (e) {
    await refreshPolicy();
    error.value=documentError(e);
  } finally { busy.value=false; }
}
onMounted(async()=>{
  connectivity();
  document.addEventListener('visibilitychange',onVisibilityChange);
  window.addEventListener('pagehide',persist);
  window.addEventListener('online',connectivity);
  window.addEventListener('offline',connectivity);
  try {
    const saved=loadBankSession(sessionStorage,owner,Date.now());
    if (saved) {
      statement.value=saved.statement; all.value=saved.rows; account.value=saved.account;
      filter.value=saved.filter; search.value=saved.search; expanded.value=saved.expanded;
      if (saved.dialog) { active.value=all.value[saved.dialog.position]; edited.value=saved.dialog.draft; }
      expireAt(saved.created);
      step.value='work'; recovered.value=true;
      void refreshPolicy();
    }
  } catch { cacheError.value=true; }
  examples.value=await api.get<Examples>(endpoint+'/examples').catch(()=>undefined);
});
</script>

<template>
  <div class="workspace-page bank-page">
    <WorkspacePageHeader compact-topic>
      <p class="page-eyebrow">Kasse · Bankimport</p>
      <h1 class="page-title">{{ step==='work'?'Bankumsätze zuordnen':step==='confirm'?'Auswahl prüfen':step==='done'?'Buchungsergebnis':'Bankumsätze importieren' }}</h1>
      <template #description>
        <p v-if="step==='upload'" class="page-description">Bereits erfolgte Zahlungen mit offenen Rechnungen abgleichen oder direkt einem Budget zuordnen.</p>
        <p v-else-if="step==='columns'" class="page-description">CSV-Spalten für {{ file?.name }} zuordnen</p>
        <p v-else-if="rows.length" class="page-description">{{ rows[0]?.account }} · {{ statement?.format }} · {{ period }}</p>
        <p v-else class="page-description">{{ statement?.format }} · {{ accounts.length }} Konten im Auszug</p>
      </template>
      <template v-if="step!=='upload' && step!=='confirm'" #actions>
        <button class="secondary-button" :disabled="busy" @click="reset"><AppIcon name="upload" />{{ step==='done'?'Neuer Import':'Datei wechseln' }}</button>
      </template>
    </WorkspacePageHeader>
    <div v-if="step==='work' || step==='confirm'" class="session-note" role="status">
      <span v-if="expired" class="warning">Die Vorschau ist abgelaufen. Bitte die Datei erneut einlesen.</span>
      <span v-else-if="cacheError" class="warning">Zwischenspeichern fehlgeschlagen. Bitte den Tab offen lassen.</span>
      <span v-else>{{ recovered?'Prüfliste wiederhergestellt. Bitte Auswahl erneut prüfen.':'In diesem Tab zwischengespeichert · Vorschau zwei Stunden gültig' }}</span>
      <span v-if="offline"> Offline · Die Zuordnung bleibt möglich. Zum Buchen wieder verbinden.</span>
    </div>
    <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    <template v-if="step==='upload'">
      <section class="surface-card start">
        <div class="drop" @dragover.prevent @drop.prevent="($event.dataTransfer?.files[0]) && read($event.dataTransfer.files[0])">
          <span class="symbol"><AppIcon name="upload" /></span>
          <h2>Kontoauszug hier ablegen</h2>
          <p class="subtle">CSV oder camt.053 (XML) · bis 4 MiB und 500 Umsätze</p>
          <input ref="input" type="file" accept=".csv,.xml,.camt,.053" hidden @change="pick">
          <button type="button" class="primary-button" :disabled="busy" @click="input?.click()">{{ busy ? 'Umsätze werden geprüft …' : 'Datei auswählen' }}</button>
        </div>
        <div class="steps">
          <div><AppIcon name="checked" /><strong>Treffer prüfen</strong><p>Nur eindeutige Treffer sind vorausgewählt.</p></div>
          <div><AppIcon name="wallet" /><strong>Optional zuordnen</strong><p>Spenden oder Gebühren direkt im Budget erfassen.</p></div>
          <div><AppIcon name="lock" /><strong>Auswahl bestätigen</strong><p>Erst danach wird gebucht. Es erfolgt keine Überweisung.</p></div>
        </div>
      </section>
      <section v-if="examples" class="surface-card examples">
        <div class="spread"><h2>Testfälle im Demo-Verein</h2><span class="badge">Beispieldaten</span></div>
        <p>Die Beispiele buchen in die lokale Testinstanz. Zum Ausprobieren ohne Buchung vor der verbindlichen Bestätigung abbrechen.</p>
        <div v-for="format in available" :key="format" class="spread example">
          <div><strong>{{ cases[format][0] }}</strong>
            <p class="subtle">{{ cases[format][1] }}</p>
          </div>
          <div class="actions">
            <button class="secondary-button" :disabled="busy" @click="demo(format,true)"><AppIcon name="download" />Herunterladen</button>
            <button class="secondary-button" :disabled="busy" @click="demo(format)">Beispiel laden <AppIcon name="arrow" /></button>
          </div>
        </div>
      </section>
    </template>
    <form v-else-if="step==='columns'" class="surface-card mapping" @submit.prevent="file && read(file,true)">
      <h2>Spalten prüfen</h2>
      <div class="form-grid">
        <label v-for="(label,key) in fields" :key="key" class="form-field">{{ label }}
          <select v-model="columns[key]">
            <option :value="-1">Nicht zugeordnet</option>
            <option v-for="(name,i) in statement?.headers" :key="i" :value="i">{{ i+1 }} · {{ name }}</option>
          </select>
        </label>
      </div>
      <label v-if="!(Number(columns.account)>=0)" class="form-field">Eigenes Konto (IBAN)<input v-model="profile.account" required maxlength="50"></label>
      <label v-if="!(Number(columns.status)>=0)" class="tick"><input v-model="profile.booked" required type="checkbox">Dieser Auszug enthält nur gebuchte Umsätze.</label>
      <label v-if="!(Number(columns.currency)>=0)" class="tick"><input v-model="profile.eur" required type="checkbox">Alle Beträge sind in EUR.</label>
      <label class="tick"><input v-model="saveProfile" type="checkbox">Spaltenzuordnung für dieses Format auf diesem Gerät merken</label>
      <button class="primary-button" :disabled="busy">Vorschau erstellen</button>
    </form>
    <template v-else-if="step==='work'">
      <label v-if="accounts.length>1" class="form-field account">Ein Konto für diesen Import auswählen
        <select v-model="account"><option value="">Bitte wählen</option><option v-for="([key,label],i) in accounts" :key="key" :value="key">{{ i+1 }} · {{ label }}</option></select>
      </label>
      <section v-if="account" class="surface-card ledger" aria-label="Prüfliste">
        <div class="toolbar spread">
          <div class="filters"><button v-for="(label,key) in filters" :key="key" :aria-pressed="filter===key" @click="filter=key">
            {{ label }} <span>{{ rows.filter(r=>inFilter(r,key)).length }}</span>
          </button></div>
          <label class="find"><AppIcon name="search" /><input v-model="search" type="search" placeholder="Umsätze suchen" aria-label="Umsätze suchen"></label>
        </div>
        <div class="line heading">
          <input type="checkbox" aria-label="Alle buchbaren Treffer im Filter" :checked="checked" :indeterminate="mixed" :disabled="!selectable.length" @change="selectAll">
          <span>Datum</span><span>Umsatz / Verwendungszweck</span><span class="right">Betrag</span><span>Zuordnung</span><span>Status</span><span />
        </div>
        <p v-if="!visible.length" class="empty">Keine Umsätze in dieser Ansicht.</p>
        <div v-for="r in visible" :key="r.position" class="statement-row" :data-indicator="rowIndicator(r,bills,errors.get(r.position))">
          <div class="line entry">
            <div class="check">
              <input v-if="eligible(r)" v-model="r.draft.selected" type="checkbox" :aria-label="'Umsatz '+(r.position+1)+' auswählen'">
              <AppIcon v-else-if="excluded(r)" :name="confirmedDuplicate(r)?'copy':'lock'" />
            </div>
            <span class="date" :title="invoiceDate(r.day)">{{ r.day ? invoiceDate(r.day).slice(0,6) : '–' }}</span>
            <button class="party" @click="active=r">
              <span class="direction" :class="{ credit:cents(r.amount)>0 }"><AppIcon :name="cents(r.amount)>0?'inbox':'send'" /></span>
              <span><strong>{{ r.party || 'Gegenpartei fehlt' }}</strong><small>{{ r.purpose || 'Kein Verwendungszweck' }}</small></span>
            </button>
            <strong class="amount right" :class="{ plus:cents(r.amount)>0 }">{{ r.currency==='EUR' ? euros(cents(r.amount),true) : r.amount+' '+r.currency }}</strong>
            <div class="target">
              <template v-if="confirmedDuplicate(r)">
                <strong>Dopplung bestätigt</strong>
                <small>Wird nicht erneut gebucht.</small>
                <button class="mini" @click="r.draft.confirmedDuplicate=false">Rückgängig</button>
              </template>
              <button v-else-if="r.return_token" class="assignment" @click="active=r">
                <strong>{{ returnLabel(r) || 'Rückgabe zuordnen' }}</strong>
                <small>{{ r.draft.reversal && r.draft.selected ? 'Geprüft · '+euros(returnTotals(r.draft.reversal,rows,r.day).outstanding)+' wieder offen' :
                  r.draft.reviewed ? 'Ausgelassen' : r.reason }}
                  <template v-if="cents(r.draft.reversal?.fee || r.return_fee || '0')>0"> · {{ euros(cents(r.draft.reversal?.fee || r.return_fee || '0')) }} Gebühr</template>
                </small>
              </button>
              <template v-else-if="!r.blocked && !r.exact && (!r.draft.parts.length || !r.draft.reviewed)">
                <button v-if="r.suggested.length && !r.draft.manual" class="assignment" @click="active=r">
                  <strong>{{ r.suggested.length===1 ? bills[r.suggested[0]!]?.number : 'Vorschläge prüfen' }}</strong>
                  <small>{{ r.reason }}</small>
                </button>
                <AutocompleteChoice
                  class="budget-search" kind="budget" :label="'Budget für '+(r.party || 'Position '+(r.position+1))"
                  placeholder="Budget zuordnen …" :options="allowedBudgets(r,budgets)" :model-value="r.draft.manual?.budget_id ?? null"
                  @update:model-value="id=>budget(r,id ?? 0)">
                  <template #option="{item}">{{ item.name }} · B{{ item.id }}</template>
                </AutocompleteChoice>
                <small v-if="r.donation_budget_id && r.draft.manual?.budget_id===r.donation_budget_id" class="subtle">Spende erkannt · Standardbudget</small>
                <button
                  v-if="r.draft.manual" class="mini fields-toggle" :aria-expanded="expanded===r.position"
                  @click="expanded=expanded===r.position?undefined:r.position">
                  {{ expanded===r.position?'Angaben einklappen':'Angaben bearbeiten' }}
                  <AppIcon name="chevron" />
                </button>
                <button v-else-if="!r.suggested.length" class="mini" @click="active=r">{{ r.possible?'Doppelbuchung prüfen':'Rechnung suchen' }}</button>
              </template>
              <button v-else class="assignment" @click="active=r">
                <strong v-if="r.blocked">{{ r.blocked }}</strong>
                <strong v-else-if="r.draft.parts.length>1">{{ r.draft.parts.length }} Rechnungen</strong>
                <strong v-else-if="r.draft.parts[0]">{{ bills[r.draft.parts[0].id]?.number }}</strong>
                <strong v-else>{{ r.suggested.length===1 ? bills[r.suggested[0]!]?.number : 'Zuordnung prüfen' }}</strong>
                <small v-if="early(r)" class="early">{{ r.method==='direct_debit'?'Lastschrift · Sachprüfung offen':'Freigabe fehlt · Hinweis an '+boardName }}</small>
                <small v-else-if="late(r)" class="early">Erst nach Zahlung freigegeben<template v-if="r.method!=='direct_debit'"> · Hinweis an {{ boardName }}</template></small>
                <small v-else-if="!r.blocked && !(r.possible && r.draft.distinct)">{{ r.draft.reviewed && r.draft.parts.length ? 'Manuell bestätigt' : r.reason }}</small>
              </button>
              <small v-if="r.possible && r.draft.distinct">Als separate Zahlung bestätigt</small>
            </div>
            <button
              class="badge" :class="badgeState(r)" aria-haspopup="dialog"
              :title="status(r)==='duplicate' ? 'Mögliche Dopplung im Direktvergleich prüfen' : 'Direktvergleich öffnen'"
              @click="active=r">
              <AppIcon :name="badgeIcons[badgeState(r)]" />{{ tag(r) }}
            </button>
            <button
              class="details-button" title="Direktvergleich öffnen" aria-haspopup="dialog"
              :aria-label="'Direktvergleich für Position '+(r.position+1)+' öffnen'" @click="active=r">
              <AppIcon name="more" />
            </button>
          </div>
          <div v-if="!excluded(r) && r.draft.manual && (expanded===r.position || (r.draft.selected && (errors.get(r.position) || excess(r) || (budgetFor(r)?.locked && cents(r.amount)<0))))" class="inline">
            <BankManualFields v-if="expanded===r.position" v-model="r.draft.manual" :expense="cents(r.amount)<0" />
            <label v-if="r.possible" class="tick"><input v-model="r.draft.distinct" type="checkbox">Gleichen Betrag am selben Tag geprüft. Dies ist eine separate Zahlung.</label>
            <p v-if="excess(r)" class="warning">Diese Auswahl überschreitet das verfügbare Budget. Bereits erfolgte Zahlungen können trotzdem erfasst werden.</p>
            <p v-if="budgetFor(r)?.locked && cents(r.amount)<0" class="warning">Budget gesperrt. Bitte die vorhandene Freigabe durch {{ boardName }} dokumentieren.</p>
            <p v-if="errors.get(r.position)" class="warning">{{ errors.get(r.position) }}</p>
          </div>
          <p v-else-if="errors.get(r.position)" class="warning">{{ errors.get(r.position) }}</p>
        </div>
      </section>
      <footer v-if="account" class="surface-card totals spread">
        <div class="metrics" aria-live="polite">
          <span><small>Ausgewählt</small><strong>{{ selected.length }} von {{ rows.length }}</strong></span>
          <span><small>Eingänge</small><strong class="plus">{{ euros(total(1),true) }}</strong></span>
          <span><small>Ausgänge</small><strong>{{ euros(total(-1)) }}</strong></span>
        </div>
        <div v-if="requireAllocation" class="allocation-rule" aria-live="polite">
          <small>Vollständige Zuordnung erforderlich</small>
          <button v-if="outstanding" class="mini" @click="filter='open';search=''">{{ outstanding }} {{ outstanding===1?'offenen Umsatz':'offene Umsätze' }} anzeigen</button>
          <strong v-else class="plus">Keine offenen Umsätze</strong>
        </div>
        <button v-else-if="invalid" class="mini" @click="filter='ready';search=''">{{ invalid }} {{ invalid===1?'Zuordnung':'Zuordnungen' }} ergänzen</button>
        <button class="primary-button" :disabled="!canReview" @click="changeStep('confirm')">Auswahl prüfen <AppIcon name="arrow" /></button>
      </footer>
      <BankCompare v-if="active" :require-allocation="requireAllocation" :row="active" :rows="rows" :bills="bills" :budgets="budgets" :restored="edited" @editing="edited=$event" @save="save" @add="addBills" @close="closeDialog" />
    </template>
    <section v-else class="surface-card recap">
      <template v-if="step==='confirm'">
        <h2>{{ selected.length }} {{ selected.length===1?'Umsatz':'Umsätze' }} · {{ billCount }} {{ billCount===1?'Rechnung':'Rechnungen' }} · {{ manualCount }} {{ manualCount===1?'Budgetbuchung':'Budgetbuchungen' }}</h2>
        <p>Eingänge <strong class="plus">{{ euros(total(1),true) }}</strong> · Ausgänge <strong>{{ euros(total(-1)) }}</strong></p>
        <p v-if="returnCount" class="warning">{{ returnCount }} {{ returnCount===1?'Rückgabe öffnet':'Rückgaben öffnen' }} die betroffenen Zahlungen wieder. Die ursprünglichen Buchungen bleiben im Verlauf erhalten.</p>
        <p v-if="warnings" class="warning">Bei {{ warnings }} {{ warnings===1?'Belastung fehlte':'Belastungen fehlte' }} die vollständige Freigabe am Buchungstag. Das oberste Gremium erhält einen Hinweis in der nächsten Info-Mail.</p>
        <p v-if="duplicates.length" class="subtle">{{ duplicates.length===1?'Eine bestätigte Dopplung wird':duplicates.length+' bestätigte Dopplungen werden' }} nicht erneut gebucht.</p>
        <p class="subtle"><template v-if="skipped">{{ skipped===1?'Ein weiterer Umsatz wird':skipped+' weitere Umsätze werden' }} ungebucht verworfen. </template>Die App löst keine Bankzahlung aus.</p>
      </template>
      <h2 v-else role="status">{{ selected.length-failed }} von {{ selected.length }} {{ selected.length===1?'Umsatz':'Umsätzen' }} gebucht</h2>
      <div v-for="r in selected" :key="r.position" class="review-line">
        <div><strong>{{ r.draft.manual?.counterparty || r.party || 'Ohne Name' }}</strong><small>{{ invoiceDate(r.day) }} · Pos. {{ r.position+1 }}</small></div>
        <div>
          <template v-if="r.draft.reversal">
            <strong>Rückgabe<template v-if="!r.result?.error"> · {{ euros(returnTotals(r.draft.reversal,rows,r.day,r.position).outstanding) }} wieder offen</template></strong>
            <NuxtLink v-for="p in r.draft.reversal.payments" :key="p.id+p.payment_id" :to="link(p)" target="_blank">{{ p.number }} · {{ euros(cents(p.amount)) }}</NuxtLink>
            <small v-if="cents(r.draft.reversal.fee)">Gebühr {{ euros(cents(r.draft.reversal.fee)) }} · {{ r.draft.reversal.bookFee ? budgets.find(b=>b.id===r.draft.reversal?.budgetId)?.name : 'ohne Budgetbuchung' }}
              <template v-if="r.draft.reversal.payments[0]?.outgoing"> · Weiterberechnung im Vorgang entscheiden</template>
            </small>
            <NuxtLink v-if="r.result?.targets?.booking_id" :to="'/budget/buchungen?budget='+r.result.targets.budget_id">Gebührenbuchung #{{ r.result.targets.booking_id }}</NuxtLink>
          </template>
          <template v-if="r.draft.manual">
            <NuxtLink v-if="r.result?.targets" :to="'/budget/buchungen?budget='+r.draft.manual.budget_id">{{ budgetFor(r)?.name }} · #{{ r.result.targets.booking_id }}</NuxtLink>
            <strong v-else>{{ budgetFor(r)?.name }}</strong>
            <small>{{ r.draft.manual.description }} · {{ r.draft.manual.reference }}</small>
            <small v-if="r.draft.manual.authorization_reference">{{ r.draft.manual.authorization_reference }}</small>
          </template>
          <div v-for="p in r.draft.parts" :key="p.id">
            <NuxtLink :to="link(bills[p.id]!)" target="_blank">{{ bills[p.id]!.number }}</NuxtLink>
            <small>{{ modes[mode(p,remaining(bills[p.id]!,rows,r))] }} · {{ euros(cents(p.amount)) }}{{ p.reduction?' · Ausgabenminderung':'' }}</small>
          </div>
          <small v-if="r.possible && r.draft.distinct">Als separate Zahlung bestätigt</small>
          <small v-if="early(r)" class="early">{{ r.method==='direct_debit'?'Lastschrift · Sachprüfung bleibt offen':'Nachprüfung offen · Hinweis an '+boardName }}</small>
          <small v-else-if="late(r)" class="early">Nachträglich freigegeben<template v-if="r.method!=='direct_debit'"> · Hinweis an {{ boardName }}</template></small>
          <p v-if="r.result?.error" class="warning">{{ r.result.error }}</p>
          <strong v-if="r.result?.targets" class="plus">Gebucht</strong>
        </div>
        <strong class="amount right">{{ euros(cents(r.amount),true) }}</strong>
      </div>
      <template v-if="step==='confirm'">
        <label class="tick"><input v-model="approved" type="checkbox" :disabled="busy">
          <span>Ich habe Konto und Zuordnungen geprüft. Die Zahlungen sind erfolgt und noch nicht erfasst. <template v-if="manualExpenses">Für alle manuellen Ausgaben liegt die angegebene Buchungsgrundlage vor.</template></span>
        </label>
        <div class="spread">
          <button class="secondary-button" :disabled="busy" @click="changeStep('work')">Zurück zur Zuordnung</button>
          <button class="primary-button" :disabled="!approved || busy || offline || expired || !canReview" @click="submit">{{ busy ? 'Wird gebucht …' : 'Auswahl verbindlich buchen' }}</button>
        </div>
      </template>
      <p v-else-if="failed">Bitte die Datei zur erneuten Prüfung einlesen. Bereits gebuchte Zeilen sind gesperrt.</p>
    </section>
  </div>
</template>

<style scoped>
.session-note{color:var(--muted);font-size:12px;line-height:1.55;margin-bottom:12px}
.bank-page{container:bank / inline-size;font-size:14px;overflow-wrap:anywhere}
.bank-page h2{color:var(--heading);font-size:21px;font-weight:650;letter-spacing:-.02em}
.bank-page svg{width:17px;height:17px;flex-shrink:0}
.bank-page input[type=checkbox]{width:17px;height:17px;accent-color:var(--accent);flex-shrink:0;cursor:pointer}
.bank-page button:disabled{opacity:.55;cursor:not-allowed}
.bank-page small{color:var(--muted);font-size:12px;line-height:1.45;display:block;margin-top:3px}
.bank-page .error-box,.account{margin-bottom:20px}
.spread,.filters,.actions,.metrics,.tick,.find,.party,.badge{display:flex;align-items:center;gap:10px}
.spread,.actions{flex-wrap:wrap}.spread{justify-content:space-between}
.tick{align-items:flex-start;font-size:13px;line-height:1.5}.tick input{margin-top:2px}
.start,.mapping,.examples,.recap{padding:clamp(16px,2.4cqw,30px);display:grid;gap:20px}
.drop{border:1.5px dashed var(--field-border);background:var(--canvas);padding:clamp(22px,5cqw,54px) 18px;border-radius:12px;display:grid;justify-items:center;text-align:center;gap:10px}
.drop:hover{border-color:var(--accent)}.drop button{margin-top:10px}
.symbol{display:grid;place-items:center;width:52px;height:52px;border-radius:15px;background:var(--accent-soft);color:var(--accent-text);margin-bottom:5px}
.symbol svg{width:25px;height:25px}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:22px;padding:8px 0}
.steps div{display:grid;grid-template-columns:22px 1fr;gap:4px 8px;align-items:center}
.steps p{grid-column:2;color:var(--muted);font-size:13px}
.steps svg{color:var(--muted)}
.examples{margin-top:22px;gap:12px}.example{padding-top:15px;border-top:1px solid var(--line)}
.example>div:first-child{flex:1 1 270px}.mapping>button{justify-self:end}
.ledger{--status-width:116px;min-width:0}.toolbar{padding:13px 15px;gap:14px}.filters{gap:4px;flex-wrap:wrap}
.filters button{display:inline-flex;align-items:center;gap:7px;min-height:36px;border-radius:8px;font-size:12px;font-weight:600;padding:6px 9px;border:1px solid transparent;color:var(--muted)}
.filters button:hover{background:var(--surface-subtle)}.filters span{background:var(--surface-subtle);font-size:11px;padding:2px 6px;border-radius:6px}
.filters [aria-pressed=true]{color:var(--accent-text);background:var(--accent-soft);border-color:var(--accent-line)}
.filters [aria-pressed=true] span{background:var(--surface)}
.find{border:1px solid var(--line);border-radius:8px;padding:8px 10px;color:var(--muted);width:min(100%,205px);gap:6px}
.find input{background:transparent;min-width:0;width:100%;font-size:13px;color:var(--text);border:none}
.line{display:grid;align-items:center;grid-template-columns:21px 48px minmax(0,1.35fr) minmax(102px,auto) minmax(195px,1fr) var(--status-width) 28px;gap:clamp(9px,1.4cqw,22px);padding:13px 16px;border-top:1px solid var(--line)}
.heading{background:var(--surface-subtle);color:var(--muted);font-size:11.5px;font-weight:600;padding-block:10px}
.line>*{min-width:0}.entry{min-height:77px}.entry:hover{background:color-mix(in srgb,var(--surface-subtle) 55%,var(--surface))}
.entry .party,.assignment{text-align:left;font-size:13px;line-height:1.45}
.entry .party:hover strong,.assignment:hover strong{color:var(--accent-text);text-decoration:underline}
.party>span:last-child{min-width:0}.party small,.assignment small{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.direction{display:grid;place-items:center;width:33px;height:33px;border-radius:9px;color:var(--info-text);background:var(--info-bg);flex-shrink:0}
.direction.credit,.ready{color:var(--success-text);background:var(--success-bg)}.right{text-align:right}
.amount,.date,.metrics{font-variant-numeric:tabular-nums}.date,.check,.details-button{color:var(--muted);font-size:12px}.amount{font-size:14px;white-space:nowrap}.plus{color:var(--success-text)}
.badge{font-size:11.5px;font-weight:620;gap:5px;padding:6px 7px;justify-self:start;border-radius:7px;white-space:nowrap}
.entry .badge{width:var(--status-width);justify-content:flex-start;text-align:left}
.badge svg{width:14px;height:14px}.open,.locked,.examples .badge{background:var(--surface-subtle);color:var(--muted)}
.review,.warning{background:var(--warning-bg);color:var(--warning-text)}.warning{padding:9px 14px;font-size:13px;border-radius:7px}
.statement-row{position:relative}
.statement-row::before{content:"";position:absolute;inset:1px auto 0 0;width:3px;background:var(--indicator);pointer-events:none}
.statement-row[data-indicator="pending"]{--indicator:var(--warning-line)}
.statement-row[data-indicator="ready"]{--indicator:color-mix(in srgb,var(--success-line) 65%,var(--success-text))}
.statement-row[data-indicator="excluded"]{--indicator:var(--field-border)}
.statement-row[data-indicator="unapproved"]{--indicator:color-mix(in srgb,var(--danger-line) 45%,var(--danger-text))}
.statement-row[data-indicator="unapproved"] .badge.review{color:var(--danger-text);background:var(--danger-bg)}
.allocation-rule{font-size:13px}.allocation-rule strong{display:block;margin-top:4px}
.badge.duplicate{color:var(--warning-text);background:var(--warning-bg);box-shadow:inset 0 0 0 1px var(--warning-line)}
.badge.duplicate:hover{box-shadow:inset 0 0 0 1px currentColor}
.badge.returned{background:var(--warning-bg);color:var(--warning-text)}
.statement-row[data-indicator="ready"] .badge.returned{background:var(--success-bg);color:var(--success-text)}
.details-button{display:grid;place-items:center;min-height:36px;border-radius:8px}.details-button:hover{background:var(--surface-hover)}
.details-button svg{width:20px;height:20px;stroke-width:3}
.fields-toggle{display:inline-flex;align-items:center;gap:4px}
.fields-toggle svg{width:14px;height:14px}
.fields-toggle[aria-expanded=true] svg{transform:rotate(180deg)}
.early,.bank-page small.early{color:var(--danger-text);font-weight:600}
.budget-search :deep(.choice-label){position:absolute;clip-path:inset(50%);height:1px;width:1px;overflow:hidden}
.budget-search :deep(input){font-size:13px;min-height:38px;padding-block:8px}
.budget-search :deep(.suggestions){font-size:13px;min-width:min(300px,100%);z-index:40}
.budget-search :deep(.subtle){font-size:11px}
.mini,.recap a{color:var(--accent-text);font-size:12px;font-weight:580}.mini{padding:4px 0 0}.mini:hover,.recap a:hover{text-decoration:underline}
.inline{display:grid;gap:12px;padding:16px;background:var(--canvas);border-top:1px solid var(--line)}
.totals{position:sticky;bottom:10px;z-index:5;margin-top:15px;padding:15px 20px;box-shadow:0 6px 22px #172a450f}
.metrics{gap:clamp(15px,3cqw,40px);flex-wrap:wrap}.metrics span{display:grid;gap:3px}.metrics strong{font-size:15px}
.empty{padding:38px;text-align:center;color:var(--muted)}
.recap{max-width:920px;margin:auto}.review-line{padding-top:15px;border-top:1px solid var(--line);display:grid;grid-template-columns:1fr 1.25fr minmax(100px,auto);gap:16px;align-items:center;font-size:13px}
.review-line>div:nth-child(2){display:grid;gap:6px}
@container bank (max-width:960px){
  .line{grid-template-columns:18px 40px minmax(0,1fr) 91px minmax(160px,.9fr) var(--status-width) 22px;padding-inline:12px;gap:9px}
  .direction{display:none}.entry .amount{font-size:13px}.find{flex:1 1 140px}.toolbar{gap:8px}
}
@container bank (max-width:730px){
  .steps,.mapping .form-grid{grid-template-columns:1fr}
  .heading span{display:none}.heading{display:flex}.heading:after{content:"Alle buchbaren Treffer der Ansicht"}
  .entry{grid-template-columns:20px minmax(0,1fr) auto;grid-template-areas:"check day day" "check party amount" ". target badge" ". target arrow";gap:7px 10px}
  .check{grid-area:check}.date{grid-area:day}.party{grid-area:party}.amount{grid-area:amount}
  .target{grid-area:target}.badge{grid-area:badge;justify-self:end}.details-button{grid-area:arrow;justify-self:end;min-height:24px;width:32px}
  .budget-search :deep(input){min-height:40px}.totals{padding:11px 14px;bottom:4px}.totals button{flex-grow:1}.metrics{flex:1 1 290px;justify-content:space-between;gap:6px}
  .metrics strong{font-size:13px}.metrics small{font-size:11px}
  .review-line{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"party amount" "details details";gap:8px}
  .review-line>div:nth-child(2){grid-area:details}.filters button{padding:6px;min-height:40px}
}
@container bank (max-width:410px){
  .entry{grid-template-areas:"check day amount" ". party party" ". target target" ". badge arrow"}
  .entry .badge{justify-self:start}.actions{width:100%}.actions button{flex:1 1 130px}
}
</style>
