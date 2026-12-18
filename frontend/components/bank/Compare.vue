<script setup lang="ts">
import { allowedBudgets, cents, confirmedDuplicate, decimal, euros, link, newReturn, part, remaining, setBudget, validate,
  type Bill, type BankRow, type BankBudget, type Draft, type Part } from '~/services/bankImport';
import { invoiceDate } from '~/utils/invoiceDisplay';
import { documentError } from '~/services/outgoingDocument';

const props = defineProps<{ requireAllocation?: boolean; restored?: Draft; row: BankRow; rows: BankRow[]; bills: Record<string,Bill>; budgets: BankBudget[] }>();
const emit = defineEmits<{ editing: [value: Draft]; close: []; save: [value: Draft]; add: [bills: Bill[]] }>();
const dialog = ref<HTMLDialogElement>();
const api = useApi();
const start = props.restored || props.row.draft;
const draft = ref<Draft>({ ...start, parts:start.parts.map(p=>({...p})), manual:start.manual ? {...start.manual} : undefined });
if (props.row.return_token) {
  draft.value.reversal = start.reversal ? {...start.reversal,payments:[...start.reversal.payments]} :
    newReturn(props.row.return_options || [],props.row);
}
watch(draft, value=>emit('editing',value),{deep:true});
const flow = cents(props.row.amount);
const amount = Math.abs(flow);
const query = ref(''), searching = ref(false), error = ref(''), found = ref<string[]>([]);
const list = computed(() => [...new Set([...props.row.suggested, ...found.value])]);
const selected = computed(() => draft.value.parts.map(p => ({ p, b: props.bills[p.id]! })));
const checkingDuplicate = computed(() => props.row.possible && !props.row.blocked && !confirmedDuplicate(props.row));
const budgetOptions = computed(() => allowedBudgets(props.row, props.budgets));
const independentBooking = computed(() => checkingDuplicate.value && !props.row.return_token && !draft.value.parts.length && !props.row.exact);
const invalid = computed(() => {
  if (independentBooking.value && !budgetOptions.value.some(b => b.id === draft.value.manual?.budget_id)) {
    return draft.value.distinct ? 'Budget wählen.' : 'Für eine eigene Buchung bitte ein Budget wählen und die Prüfung bestätigen.';
  }
  if (checkingDuplicate.value && !draft.value.distinct) return 'Für eine eigene Buchung bitte die Prüfung bestätigen.';
  return validate(props.row, props.rows, props.bills, draft.value);
});
const rest = computed(() => amount - draft.value.parts.reduce((n, p) => n + cents(p.amount), 0));
const left = (b: Bill) => remaining(b,props.rows,props.row);
const diff = (p: Part, b: Bill) => left(b) - cents(p.amount);
const eligible = (p: Part, b: Bill) => b.discounts.filter(d =>
  cents(d.amount) === cents(p.amount) && cents(b.outstanding) === left(b) && d.deadline >= props.row.day);
function change(p: Part) { p.discount_index = null; p.overpayment = false; }
function add(b: Bill) {
  delete draft.value.manual;
  const available = rest.value > 0 ? rest.value : left(b);
  draft.value.parts.push(part(b, Math.min(available, left(b))));
}
function choose(id: number) {
  if (!id) { delete draft.value.manual; return; }
  setBudget(props.row, id, draft.value);
}
async function search() {
  if (query.value.trim().length < 2) { error.value = 'Mindestens zwei Zeichen eingeben.'; return; }
  searching.value = true; error.value = '';
  try {
    const data = await api.get<Bill[]>('/api/v1/bank-import/search', { q:query.value.trim(), incoming:flow>0 });
    emit('add',data);
    found.value = data.map(b => b.id);
    if (!data.length) error.value = 'Keine offene Rechnung gefunden.';
  } catch (e) { error.value = documentError(e); }
  finally { searching.value = false; }
}
function toggleDuplicate() {
  if (checkingDuplicate.value && draft.value.distinct) return;
  emit('save', { ...props.row.draft, selected:false, distinct:false, confirmedDuplicate:!confirmedDuplicate(props.row) });
}
function apply() {
  if (invalid.value) return;
  emit('save',{ ...draft.value, selected:true, reviewed:true, confirmedDuplicate:false });
}
function highlight(a: string, b: string) {
  if (!props.row.reason.includes('Tippfehler') || !b) return [a, '', ''];
  const words = a.split(/\s+/);
  const number = words.find(t => t.length === b.length && [...t].filter((c,i) => c !== b[i]).length <= 2);
  if (!number) return [a, '', ''];
  let from = 0, to = b.length;
  while (from < to && b[from] === number[from]) from++;
  while (to > from && b[to-1] === number[to-1]) to--;
  const i = a.indexOf(number);
  return [a.slice(0,i+from), a.slice(i+from,i+to), a.slice(i+to)];
}
const purpose = computed(() => highlight(props.row.purpose,props.bills[props.row.suggested[0] || '']?.number || ''));
onMounted(() => dialog.value?.showModal());
onBeforeUnmount(() => dialog.value?.close());
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="bank-compare" aria-labelledby="compare-title" @cancel.prevent="emit('close')">
      <header class="spread">
        <h2 id="compare-title">{{ row.return_token ? 'Rückgabe prüfen' : 'Umsatz prüfen' }}</h2>
        <button type="button" class="secondary-button" aria-label="Schließen" @click="emit('close')"><AppIcon name="close" /></button>
      </header>
      <div class="columns">
        <section>
          <p class="page-eyebrow">Kontoauszug · Pos. {{ row.position+1 }}</p>
          <h3>{{ row.party || 'Gegenpartei fehlt' }}</h3>
          <div class="figure" :class="{ credit:flow>0 }">{{ row.currency==='EUR' ? euros(flow,true) : row.amount+' '+row.currency }}</div>
          <p class="subtle">{{ invoiceDate(row.day) }} · {{ row.account }}</p>
          <div class="box">
            <small>Verwendungszweck</small>
            {{ purpose[0] || (!row.purpose ? 'Keine Angabe' : '') }}<mark v-if="purpose[1]">{{ purpose[1] }}</mark>{{ purpose[2] }}
          </div>
          <p class="subtle">{{ ({transfer:"Überweisung",direct_debit:"Lastschrift",other:"Sonstige Zahlung"} as Record<string,string>)[row.method] }}</p>
          <p v-if="row.other" class="subtle">Gegenkonto {{ row.other }}</p>
          <p v-if="row.reference" class="subtle">Referenz {{ row.reference }}</p>
          <p v-if="row.value_day && row.value_day !== row.day" class="subtle">Valuta {{ invoiceDate(row.value_day) }}</p>
          <p v-if="row.reason || row.blocked" class="message" :class="{ positive:row.auto }">{{ row.blocked || row.reason }}</p>
          <NuxtLink v-if="row.targets?.budget_id" :to="'/budget/buchungen?budget='+row.targets.budget_id" target="_blank">Bisherige Buchung im Journal prüfen</NuxtLink>
          <template v-if="!row.return_options?.length">
            <NuxtLink v-for="i in row.targets?.invoices" :key="i.id" :to="link(i)" target="_blank">{{ i.number ? 'Möglicher Originalbeleg · '+i.number : 'Zugehörigen Beleg prüfen' }}</NuxtLink>
          </template>
          <template v-if="row.return_token">
            <p v-if="row.original_amount">Ursprünglicher Betrag <strong>{{ euros(cents(row.original_amount)) }}</strong></p>
            <p v-if="row.return_fee">Bankgebühr <strong>{{ euros(cents(row.return_fee)) }}</strong></p>
            <p class="subtle">Nur für zurückgegebene Zahlungen. Eine Erstattung zu einer Gutschrift oder einem Storno bitte separat prüfen.</p>
            <NuxtLink to="/rechnungen/stornos?view=cash" target="_blank">Korrekturen und Rückzahlungen öffnen</NuxtLink>
          </template>
          <div v-if="checkingDuplicate" class="duplicate-choice">
            <p>Bestätigte Dopplungen werden beim Import ausgelassen.</p>
            <label class="tick"><input v-model="draft.distinct" type="checkbox">Ich habe die Übereinstimmung geprüft. Dies ist eine eigene, bisher nicht erfasste Zahlung.</label>
          </div>
          <p v-if="row.result?.error" class="message">{{ row.result.error }}</p>
        </section>
        <section v-if="confirmedDuplicate(row)">
          <h3>Dopplung bestätigt</h3>
          <p>Dieser Umsatz wird nicht erneut gebucht.</p>
          <button type="button" class="secondary-button" @click="toggleDuplicate">Dopplung aufheben</button>
        </section>
        <section v-else-if="row.blocked">
          <h3>Ausgeschlossen</h3>
          <p>Dieser Umsatz wird beim Import ausgelassen.</p>
          <template v-if="row.reversal">
            <h3>Rückgabe abgleichen</h3>
            <p v-if="row.original_amount">Ursprünglicher Einzug <strong>{{ euros(cents(row.original_amount)) }}</strong></p>
            <p v-if="row.return_fee">Ausgewiesene Gebühr <strong>{{ euros(cents(row.return_fee)) }}</strong></p>
            <p>Prüfe zuerst den ursprünglichen Einzug. Kläre den offenen Betrag am Beleg und erfasse eine ausgewiesene Bankgebühr separat. Die Rückgabe löst kein automatisches Storno aus.</p>
            <NuxtLink to="/rechnungen/stornos?view=cash" target="_blank">Korrekturen und Rückzahlungen öffnen</NuxtLink>
            <NuxtLink to="/budget/buchungen" target="_blank">Ursprüngliche Zahlung im Journal prüfen</NuxtLink>
          </template>
        </section>
        <section v-else-if="row.return_token && draft.reversal">
          <BankReturnFields v-model="draft.reversal" :row="row" :rows="rows" :day="row.day" :options="row.return_options || []" :outgoing="flow<0" :budgets="budgets" />
        </section>
        <section v-else>
          <div class="spread">
            <h3>{{ draft.manual ? 'Manuelle Buchung' : selected.length > 1 ? 'Aufteilung' : 'Rechnung' }}</h3>
            <button v-if="draft.manual" class="text-btn" @click="choose(0)">Rechnung suchen</button>
          </div>
          <template v-if="!draft.manual">
            <div v-for="{p,b} in selected" :key="p.id" class="bill">
              <div class="spread">
                <NuxtLink :to="link(b)" target="_blank">{{ b.number }}</NuxtLink>
                <button class="text-btn" @click="draft.parts = draft.parts.filter(x=>x.id!==p.id)">Entfernen</button>
              </div>
              <p v-if="b.early" class="message">{{ row.method==='direct_debit'?'Lastschrift vor Freigabe. Die sachliche Prüfung bleibt offen.':'Die Freigabe fehlt. Die Zahlung wird dokumentiert, das oberste Gremium informiert und der Freigabeprozess weitergeführt.' }}</p>
              <p v-else-if="b.approved && b.approved>row.day && row.method!=='direct_debit'" class="message">Erst am {{ invoiceDate(b.approved) }} freigegeben. Das oberste Gremium wird informiert.</p>
              <strong>{{ b.party || 'Ohne Namensangabe' }}</strong>
              <p class="subtle">{{ b.description }} · {{ invoiceDate(b.issued) }}</p>
              <p v-if="b.party && row.party && b.party.toLowerCase() !== row.party.toLowerCase()" class="message">Name weicht ab. Bitte vor der Übernahme abgleichen.</p>
              <div class="spread">
                <div><small>Noch offen</small><strong>{{ euros(left(b)) }}</strong></div>
                <label class="form-field portion">Anteil in EUR<input v-model="p.amount" inputmode="decimal" @input="change(p)"></label>
              </div>
              <label v-if="diff(p,b) < 0 && b.outgoing" class="tick"><input v-model="p.overpayment" type="checkbox">Überzahlung von {{ euros(-diff(p,b)) }} tatsächlich erhalten.</label>
              <template v-if="diff(p,b) > 0">
                <label v-for="discount in eligible(p,b)" :key="discount.index" class="tick">
                  <input v-model="p.discount_index" type="checkbox" :true-value="discount.index" :false-value="null">
                  {{ Number(discount.percent).toLocaleString('de-DE') }} % Skonto abziehen · {{ euros(cents(discount.deduction)) }} bis {{ invoiceDate(discount.deadline) }}
                </label>
                <p v-if="p.discount_index === null" class="message">Teilzahlung · {{ euros(diff(p,b)) }} bleiben offen.</p>
              </template>
              <label v-if="b.supplier_credit" class="tick"><input v-model="p.reduction" type="checkbox" :disabled="b.reduction!==null">Lieferantengutschrift als Ausgabenminderung</label>
            </div>
            <div v-if="selected.length" class="spread subtotal">
              <strong>{{ rest === 0 ? 'Vollständig verteilt' : 'Noch zu verteilen' }}</strong>
              <span>{{ euros(rest) }}</span>
              <button v-if="selected.length===1 && rest" class="text-btn" @click="selected[0]!.p.amount = decimal(amount); change(selected[0]!.p)">Gesamtbetrag einsetzen</button>
            </div>
            <form class="lookup" @submit.prevent="search">
              <label class="form-field">Weitere Rechnung suchen<input v-model="query" placeholder="Nummer, Name oder Betrag" maxlength="120"></label>
              <button class="secondary-button" aria-label="Suchen" :disabled="searching"><AppIcon name="search" /></button>
            </form>
            <p v-if="error" class="message">{{ error }}</p>
            <template v-for="id in list" :key="id">
              <div v-if="!draft.parts.some(p=>p.id===id) && bills[id]" class="bill">
                <NuxtLink :to="link(bills[id]!)" target="_blank">{{ bills[id]!.number }}</NuxtLink>
                <div class="spread"><span>{{ bills[id]!.party }} · {{ euros(left(bills[id]!)) }}</span>
                  <button v-if="!bills[id]!.blocked && left(bills[id]!)>0" class="text-btn" @click="add(bills[id]!)">Hinzufügen</button>
                </div>
                <p v-if="bills[id]!.blocked" class="message">{{ bills[id]!.blocked }}</p>
              </div>
            </template>
          </template>
          <AutocompleteChoice
            v-if="!row.exact && !draft.parts.length" label="Ohne Rechnung ins Budget" kind="budget"
            :options="budgetOptions" :model-value="draft.manual?.budget_id ?? null"
            placeholder="Budget suchen …" @update:model-value="id=>choose(id ?? 0)">
            <template #option="{item}">{{ item.name }} · B{{ item.id }}</template>
          </AutocompleteChoice>
          <BankManualFields v-if="draft.manual" v-model="draft.manual" :expense="flow < 0" />
        </section>
      </div>
      <footer class="spread" :class="{ 'duplicate-footer':checkingDuplicate }">
        <button v-if="!row.blocked && !requireAllocation && !confirmedDuplicate(row)" class="text-btn" @click="emit('save',{selected:false,reviewed:true,distinct:false,parts:[]})">Auslassen</button>
        <span v-if="!row.blocked && !confirmedDuplicate(row)" id="compare-hint" class="subtle" role="status">{{ invalid }}</span>
        <button v-if="row.blocked || confirmedDuplicate(row)" class="secondary-button" @click="emit('close')">Schließen</button>
        <div v-else-if="checkingDuplicate" class="duplicate-actions">
          <button type="button" class="secondary-button" :disabled="!!invalid" aria-describedby="compare-hint" @click="apply">
            {{ independentBooking ? 'Eigenständige Buchung' : row.return_token ? 'Rückgabe übernehmen' : 'Rechnung zuordnen' }}
          </button>
          <button type="button" class="primary-button" :disabled="draft.distinct" :autofocus="!draft.distinct" @click="toggleDuplicate">
            <AppIcon name="copy" />Dopplung bestätigen
          </button>
        </div>
        <button v-else class="primary-button" :disabled="!!invalid" @click="apply"><AppIcon name="check" />{{ row.return_token ? 'Rückgabe übernehmen' : 'Zuordnung übernehmen' }}</button>
      </footer>
    </dialog>
  </Teleport>
</template>

<style scoped>
.bank-compare{color:var(--text);background:var(--surface);width:min(920px,calc(100vw - 28px));max-width:none;max-height:90dvh;padding:0;border:1px solid var(--line);border-radius:16px;margin:auto;box-shadow:0 20px 70px #14223c35;font-size:14px;overflow-wrap:anywhere;overscroll-behavior:contain}
.bank-compare::backdrop{background:#121d3080;backdrop-filter:blur(3px)}
header,footer{padding:15px 23px;position:sticky;background:var(--surface);z-index:1}
header{top:0;border-bottom:1px solid var(--line)}footer{bottom:0;border-top:1px solid var(--line)}
footer .subtle{max-width:45%}.spread{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.columns{display:grid;grid-template-columns:42% 58%}.columns section{display:flex;flex-direction:column;gap:14px;padding:24px;min-width:0}
.columns section:first-child{background:var(--canvas);border-right:1px solid var(--line)}
h2{font-size:23px}h3{font-size:17px;font-weight:650}p{margin:0}.figure{font-size:25px;font-weight:650;font-variant-numeric:tabular-nums}.credit,.subtotal{color:var(--success-text)}
.box,.bill{padding:14px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
.bill{display:grid;gap:8px}.box{white-space:pre-wrap}small{display:block;color:var(--muted);margin-bottom:5px;font-size:12px}
.message{background:var(--warning-bg);color:var(--warning-text);padding:11px 13px;border-radius:8px;font-size:13px}
.duplicate-choice{display:grid;gap:12px;font-size:13px;line-height:1.5}
.duplicate-footer .subtle{flex:1 1 190px;max-width:none;text-align:center}
.duplicate-actions{display:flex;gap:10px;margin-left:auto}
.positive{background:var(--success-bg);color:var(--success-text)}mark{color:var(--warning-text);background:var(--warning-bg);font-weight:750;text-decoration:underline}
.bank-compare button:disabled{opacity:.55;cursor:not-allowed}
.tick{display:flex;gap:10px;align-items:baseline;font-size:13px}.tick input{accent-color:var(--accent);flex-shrink:0}
.portion{width:128px}.text-btn,a{color:var(--accent-text);font-weight:650;font-size:13px}.text-btn:hover,a:hover{text-decoration:underline}
.lookup{display:flex;gap:9px;align-items:flex-end}.lookup label{flex:1}
@media(max-width:720px){.columns{display:block}.columns section{padding:16px}.columns section:first-child{border-right:none}footer .subtle{max-width:100%}footer,header{padding:12px 16px}}
@media(max-width:550px){.duplicate-actions{width:100%}.duplicate-actions button{flex:1;min-width:0;padding:10px 6px}.duplicate-actions svg{flex-shrink:0}}
</style>
