<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue';
import { asEdit, planCents, format, indicator, previousFor, restore, toRequest, transfer,
  type EditRow, type Plan, type LocalPlan } from '~/utils/budgetPlanning';

const props = defineProps<{ year: number }>();
const emit = defineEmits<{ busy: [saving: boolean] }>();
const api = useApi();
const url = '/api/v1/budget-plans/' + props.year;
const plan = ref<Plan>();
const rows = ref<EditRow[]>([]);
const table = ref<HTMLTableElement>();
const dialog = ref<HTMLDialogElement>();
const mode = ref<'unit' | 'release' | 'reset' | 'discard'>('unit');
const selected = ref<EditRow>();
const search = ref('');
const activeUnits = computed(() => plan.value?.units.filter(u => u.name.toLocaleLowerCase('de').includes(search.value.trim().toLocaleLowerCase('de'))) || []);
const units = computed(() => new Map(plan.value?.units.map(u => [u.id, u])));
const readOnly = computed(() => !plan.value || plan.value.current_year > props.year);
const busy = ref(false);
const local = ref(false);
const failedCache = ref(false);
const conflict = ref(false);
const error = ref('');
const message = ref('');
let storageKey = '';

function cache() {
  if (!plan.value || readOnly.value) return;
  local.value = true;
  message.value = '';
  try {
    const { fingerprint, revision, rows: base } = plan.value;
    localStorage.setItem(storageKey, JSON.stringify({ rows: rows.value, base, revision, fingerprint }));
    failedCache.value = false;
  } catch { failedCache.value = true; }
}
function clearCache() {
  try { localStorage.removeItem(storageKey); failedCache.value = false; }
  catch { failedCache.value = true; }
  local.value = false;
}
function apply(data: Plan, cached?: LocalPlan) {
  const recovered = restore(data, cached);
  rows.value = recovered.rows;
  conflict.value = recovered.conflict;
  local.value = !!cached;
}
async function load() {
  busy.value = true;
  error.value = message.value = '';
  try {
    const result = await api.get<Plan>(url);
    plan.value = result;
    storageKey = 'budget-plan:v1:' + result.actor_id + ':' + result.year;
    let cached: LocalPlan | undefined;
    if (!readOnly.value) {
      try {
        const raw = localStorage.getItem(storageKey);
        if (raw) cached = JSON.parse(raw);
      } catch { failedCache.value = true; }
    }
    apply(result, cached);
    if (cached) message.value = 'Lokale Änderungen wiederhergestellt.';
    else if (result.draft) message.value = 'Serverentwurf geladen.';
  } catch (issue) { error.value = (issue as Error).message || 'Die Budgetplanung konnte nicht geladen werden.'; }
  finally { busy.value = false; }
}
onMounted(load);

const columns = [
  { field:'total_amount', actual:'paid_expense_total', title:'Ausgaben', paid:'Bezahlt', income:false },
  { field:'outgoing_target', actual:'paid_income_total', title:'Einnahmen', paid:'Erhalten', income:true },
] as const;
const display = computed(() => rows.value.map(row => {
  const previous = previousFor(row, plan.value!);
  const values = columns.map(c => {
    const target = previous?.[c.field];
    const actual = previous ? Number(previous[c.actual]) : null;
    return { ...c, target: target == null ? null : Number(target), amount: actual,
      badge: previous && target != null ? indicator(actual!, Number(target), c.income, plan.value!.monitoring) : null };
  });
  return { row, values, unit: units.value.get(row.org_unit_id) };
}));
const kept = computed(() => display.value.filter(item => item.row.action === 'keep'));
const totals = computed(() => columns.map((col,i) => {
  let planned = 0, target = 0, actual = 0;
  let valid = true;
  for (const item of kept.value) {
    const input = item.row[col.field];
    const amount = col.income && !input.trim() ? 0 : planCents(input);
    if (amount === null) valid = false;
    planned += amount || 0;
    target += Math.round((item.values[i]?.target || 0) * 100);
    actual += Math.round((item.values[i]?.amount || 0) * 100);
  }
  return { ...col, planned: valid ? planned : null, target, actual,
    badge: plan.value && indicator(actual, target, col.income, plan.value.monitoring) };
}));
const summary = computed(() => {
  const expense = totals.value[0]!.planned, income = totals.value[1]!.planned;
  const balance = expense === null || income === null ? null : income - expense;
  return [{ title:'Ausgaben', icon:'arrow', value: expense }, { title:'Einnahmen', icon:'arrow', value:income },
    { title:'Saldo', icon:'balance', value: balance }];
});
const removals = computed(() => rows.value.filter(r => r.action !== 'keep'));

function importPrevious() {
  const count = transfer(plan.value!, rows.value);
  if (count) cache();
  message.value = count ? count + ' Vorjahresbudgets in den Entwurf übernommen.' : 'Keine weiteren Budgets zur Übernahme vorhanden.';
}
async function add() {
  const row = asEdit({ name:'', id:null, previous_budget_id:null, org_unit_id: rows.value.at(-1)?.org_unit_id || plan.value?.units[0]?.id || 0,
    total_amount: 0, outgoing_target: null, action:'keep', can_delete:true });
  rows.value.push(row);
  cache();
  await nextTick();
  table.value?.querySelector<HTMLInputElement>('tbody tr:last-child .name')?.focus();
}
function remove(row: EditRow) {
  if (row.action !== 'keep') row.action = 'keep';
  else if (!row.id) rows.value = rows.value.filter(r => r !== row);
  else row.action = row.can_delete ? 'delete' : 'archive';
  cache();
}
function normalize(row: EditRow, field: 'total_amount'|'outgoing_target') {
  const value = planCents(row[field]);
  if (value !== null && row[field] !== format(value / 100)) {
    row[field] = format(value / 100);
    cache();
  }
}
function navigateColumn(event: KeyboardEvent) {
  if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const field = event.target;
  if (!(field instanceof HTMLElement) || !field.dataset.field) return;
  const up = event.key === 'ArrowUp';
  if (!up && event.key !== 'ArrowDown' && !(event.key === 'Enter' && field instanceof HTMLInputElement)) return;

  event.preventDefault();
  const direction = up ? 'previousElementSibling' : 'nextElementSibling';
  let row = field.closest('tr')?.[direction];
  while (row) {
    const target = row.querySelector<HTMLElement>(`[data-field="${field.dataset.field}"]:enabled`);
    if (target) {
      target.focus();
      target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      return;
    }
    row = row[direction];
  }
}
function open(action: typeof mode.value, row?: EditRow) {
  selected.value = row;
  search.value = '';
  mode.value = action;
  nextTick(() => { dialog.value?.showModal(); dialog.value?.querySelector('input')?.focus(); });
}
function setUnit(id: number) {
  selected.value!.org_unit_id = id;
  dialog.value?.close();
  cache();
}
function reset() {
  dialog.value?.close();
  clearCache();
  error.value = '';
  if (mode.value === 'discard') {
    apply({ ...plan.value!, draft: null });
    cache();
    message.value = 'Aktive Budgets geladen. Zum Ersetzen des Serverentwurfs als Entwurf speichern.';
  } else {
    void load();
  }
}
async function save(release: boolean) {
  if (!plan.value || busy.value || conflict.value || readOnly.value) return;
  dialog.value?.close();
  error.value = message.value = '';
  try {
    const payload = rows.value.map(r => {
      if (r.action === 'keep') return toRequest(r);
      return { ...plan.value!.rows.find(s => s.id === r.id), action:r.action };
    });
    busy.value = true;
    emit('busy',true);
    const result = await api.put<Plan>(url, { rows:payload, release, revision:plan.value.revision, fingerprint:plan.value.fingerprint });
    clearCache();
    plan.value = result;
    apply(result);
    message.value = release ? 'Budgets freigegeben.' : 'Entwurf auf dem Server gespeichert.';
  } catch (issue) {
    error.value = (issue as Error).message || 'Speichern fehlgeschlagen.';
  } finally { busy.value = false; emit('busy',false); }
}
</script>

<template>
  <section class="budget-planning" aria-label="Sammelbearbeitung" :aria-busy="busy">
    <p v-if="error" role="alert" class="error-box">{{ error }} <button class="text-button" :disabled="busy" @click="load">Neu laden</button></p>
    <p v-if="!plan && busy" role="status">Die Planung wird geladen …</p>
    <template v-if="plan">
      <div class="tools">
        <span class="state">{{ readOnly ? 'Abgeschlossen' : local ? 'Lokaler Entwurf' : plan.draft ? 'Serverentwurf' : 'Budgetstand' }}</span>
        <span v-if="message" role="status" class="subtle">{{ message }}</span>
        <div v-if="!readOnly" class="actions">
          <button class="secondary-button" :disabled="busy" @click="importPrevious"><AppIcon name="copy" /> Aus {{ year - 1 }} übernehmen</button>
          <button class="secondary-button add" :disabled="busy" @click="add"><AppIcon name="plus" /> Neues Budget</button>
        </div>
      </div>
      <p v-if="failedCache" role="alert" class="error-box">Der lokale Speicher ist nicht verfügbar. Bitte den Entwurf auf dem Server sichern.</p>
      <div v-if="conflict" class="conflict" role="alert">
        Budgets oder Entwurf wurden zwischenzeitlich geändert. Neue Buchungen können eine Löschung verhindern. Bitte die zusammengeführten Zeilen prüfen.
        <button class="secondary-button" @click="conflict = false">Änderungen geprüft</button>
        <button class="secondary-button" @click="open('discard')">Aktive Budgets laden</button>
      </div>
      <div class="summary">
        <div v-for="(item,i) in summary" :key="item.title">
          <span class="symbol"><AppIcon :name="item.icon" /></span>
          <div><small>{{ item.title }} {{ year }}</small>
            <strong>{{ item.value === null ? '–' : (i === 2 && item.value > 0 ? '+' : '') + format(item.value / 100) + ' €' }}</strong>
          </div>
        </div>
      </div>
      <div class="sheet">
        <table ref="table" aria-label="Planungstabelle in Euro">
          <thead>
            <tr class="groups">
              <th colspan="3"><AppIcon name="organization" /> Budgets <span>· in €</span></th>
              <th v-for="c in columns" :key="c.field" :colspan="c.income && !readOnly ? 4 : 3"><AppIcon name="arrow" :class="c.income ? 'income' : 'expense'" /> {{ c.title }}</th>
            </tr>
            <tr>
              <th>ID</th><th class="left">Org.-Einheit ↑</th><th class="left">Budgetname ↑</th>
              <template v-for="c in columns" :key="c.field">
                <th class="divider">Plan {{ year - 1 }}</th><th>{{ c.paid }} {{ year - 1 }}</th>
                <th class="plan">Plan {{ year }} <AppIcon v-if="!readOnly" name="edit" /></th>
              </template>
              <th v-if="!readOnly" aria-label="Aktionen" />
            </tr>
          </thead>
          <tbody @input="cache" @keydown="navigateColumn">
            <tr v-if="!rows.length"><td class="empty" :colspan="readOnly ? 9 : 10">
              Für {{ year }} sind noch keine Budgets vorhanden.
              <template v-if="!readOnly">Übernehmen Sie Vorjahresbudgets oder legen Sie ein neues Budget an.</template>
            </td></tr>
            <tr v-for="{row, values, unit} in display" :key="row.key" :class="{ removed:row.action !== 'keep' }">
              <td class="id">{{ row.id || 'Neu' }}</td>
              <td class="left org">
                <button data-field="org_unit_id" :disabled="readOnly || busy || row.action !== 'keep'" :title="unit?.name" :style="{paddingLeft: Math.min(unit?.depth || 0,5) * 10 + 'px'}" @click="open('unit',row)">
                  <span>{{ unit?.depth ? '└ ' : '' }}{{ unit?.name || 'Einheit wählen' }}</span><AppIcon v-if="!readOnly" name="chevron" />
                </button>
              </td>
              <td class="left">
                <input v-model="row.name" class="name" data-field="name" :aria-label="'Budgetname ' + (row.id || 'neu')" :title="row.name" maxlength="100" placeholder="Budgetname" :disabled="readOnly || busy || row.action !== 'keep'">
                <small v-if="row.action !== 'keep'">{{ row.action === 'archive' ? 'Wird archiviert' : 'Wird gelöscht' }}</small>
                <small v-else-if="row.plan_status === 'provisional'">Vorläufig</small>
                <small v-else-if="row.plan_status === 'carried'">Aus Vorjahr</small>
              </td>
              <template v-for="cell in values" :key="cell.field">
                <td class="divider old">{{ cell.target == null ? '–' : format(cell.target) }}</td>
                <td>{{ cell.amount == null ? '–' : format(cell.amount) }}
                  <span v-if="cell.badge" class="rate" :class="cell.badge.color">{{ cell.badge.label }}</span>
                </td>
                <td class="plan">
                  <input
                    v-model="row[cell.field]" inputmode="decimal" :data-field="cell.field" :aria-label="cell.title + ' ' + year + ' ' + row.name" :placeholder="cell.income ? '–' : '0'"
                    :aria-invalid="!!(row[cell.field] || !cell.income) && planCents(row[cell.field]) === null" :disabled="readOnly || busy || row.action !== 'keep'"
                    @focus="($event.target as HTMLInputElement).select()" @blur="normalize(row,cell.field)">
                </td>
              </template>
              <td v-if="!readOnly" class="operation">
                <button :disabled="busy" :title="row.action !== 'keep' ? 'Rückgängig' : row.can_delete ? 'Löschen' : 'Archivieren'" :aria-label="(row.action !== 'keep' ? 'Rückgängig' : row.can_delete ? 'Löschen' : 'Archivieren') + ' ' + row.name" @click="remove(row)">
                  <AppIcon :name="row.action !== 'keep' ? 'undo' : row.can_delete ? 'trash' : 'archive'" />
                </button>
              </td>
            </tr>
          </tbody>
          <tfoot v-if="rows.length">
            <tr><th colspan="3" class="left">Gesamt <span>· {{ kept.length }} Budgets</span></th>
              <template v-for="c in totals" :key="c.field">
                <td class="divider">{{ format(c.target / 100) }}</td>
                <td>{{ format(c.actual / 100) }} <span v-if="c.badge" class="rate" :class="c.badge.color">{{ c.badge.label }}</span></td>
                <td class="plan">{{ c.planned == null ? '–' : format(c.planned / 100) }}</td>
              </template>
              <td v-if="!readOnly" />
            </tr>
          </tfoot>
        </table>
      </div>
      <footer v-if="!readOnly">
        <span v-if="local && !failedCache" class="saved"><AppIcon name="checked" /> Lokal gespeichert</span>
        <button class="text-button" :disabled="busy || !local" @click="open('reset')"><AppIcon name="undo" /> Zurücksetzen</button>
        <div class="actions">
          <button class="secondary-button" :disabled="busy || conflict" @click="save(false)"><AppIcon name="document" /> Entwurf speichern</button>
          <button class="primary-button" :disabled="busy || conflict || !rows.length" @click="open('release')"><AppIcon name="send" /> Speichern &amp; freigeben</button>
        </div>
      </footer>
      <dialog ref="dialog" :aria-label="mode === 'unit' ? 'Organisationseinheit wählen' : 'Änderungen bestätigen'">
        <template v-if="mode === 'unit'">
          <h2>Organisationseinheit wählen</h2>
          <input v-model="search" type="search" aria-label="Einheit suchen" placeholder="Einheit suchen …" @keydown.enter.prevent="activeUnits.length === 1 && setUnit(activeUnits[0]!.id)">
          <div class="options">
            <button v-for="u in activeUnits" :key="u.id" :style="{ paddingLeft: (10 + u.depth * 14) + 'px' }" @click="setUnit(u.id)">
              {{ u.name }} <AppIcon v-if="selected?.org_unit_id === u.id" name="check" />
            </button>
            <p v-if="!activeUnits.length">Keine passende Einheit gefunden.</p>
          </div>
        </template>
        <template v-else-if="mode === 'release'">
          <h2>Haushalt {{ year }} freigeben?</h2>
          <p>Alle {{ kept.length }} verbleibenden Budgets werden freigegeben. Verantwortliche erhalten für neue und geänderte Budgets eine E-Mail.</p>
          <p v-for="r in removals" :key="r.key">{{ r.name }} wird {{ r.action === 'delete' ? 'endgültig gelöscht' : 'archiviert' }}.</p>
        </template>
        <template v-else><h2>Änderungen zurücksetzen?</h2>
          <p>Die lokale Kopie wird entfernt. {{ mode === 'discard' ? 'Sie starten mit den aktiven Budgets.' : 'Der letzte Serverstand wird geladen.' }}</p>
        </template>
        <div class="actions">
          <button class="secondary-button" @click="dialog?.close()">Abbrechen</button>
          <button v-if="mode !== 'unit'" class="primary-button" @click="mode === 'release' ? save(true) : reset()">{{ mode === 'release' ? 'Jetzt freigeben' : 'Zurücksetzen' }}</button>
        </div>
      </dialog>
    </template>
  </section>
</template>

<style scoped>
.budget-planning{--blue:color-mix(in srgb,#4388ff 10%,var(--surface));--ink:color-mix(in srgb,#2470ef 45%,var(--heading));font-size:13px;font-variant-numeric:tabular-nums;color:var(--text);min-width:0}
.tools,.actions,footer,.saved,.text-button,.symbol,.summary>div,.conflict{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.actions{margin-left:auto}.tools{margin:8px 0}.tools button,footer button,.actions button{font-size:13px;padding:9px 13px;border-radius:9px}
.tools .add{background:var(--heading);color:var(--surface)}.state{border-radius:16px;border:1px solid var(--line);padding:4px 10px;color:var(--muted);background:var(--surface);font-size:12px}
svg{width:16px;height:16px;flex-shrink:0;display:inline-block;vertical-align:middle}
.summary{display:grid;grid-template-columns:repeat(3,1fr);margin:18px 0}
.summary>div{padding:0 16px}.summary>div+div{border-left:1px solid var(--line)}
.symbol{height:36px;width:36px;border-radius:12px;border:1px solid var(--line);justify-content:center;background:var(--surface)}
.expense,.summary>div:first-child svg{transform:rotate(-45deg);color:var(--danger-text)}
.income,.summary>div:nth-child(2) svg{transform:rotate(135deg);color:var(--success-text)}
.summary small,th span,.old,.id,.saved{color:var(--muted);font-weight:500}.summary strong{display:block;color:var(--heading);font-size:20px;line-height:1.28}
.sheet{max-height:max(290px,calc(100dvh - 321px));overflow:auto;border:1px solid var(--line);border-radius:14px;background:var(--surface);scroll-padding-block:82px 50px}
table{width:100%;border-collapse:separate;border-spacing:0;white-space:nowrap;line-height:1.4;text-align:right}
thead,tfoot{position:sticky;z-index:2}thead{top:0}tfoot{bottom:0}
th,td{padding:7px 8px;vertical-align:middle;text-align:right;background:var(--surface);border-bottom:1px solid color-mix(in srgb,var(--line) 75%,transparent)}
thead th{font-size:12px;color:var(--muted);background:var(--surface-subtle)}
.groups th{text-align:left;font-size:13px;color:var(--heading);padding:10px 12px;background:var(--surface)}.groups svg{margin-right:3px}
.divider,.groups th+th{border-left:1px solid var(--line)}
tfoot :is(td,th){background:var(--surface-subtle);font-weight:650;border-top:1px solid var(--line);padding-block:13px;border-bottom:0}
.left{text-align:left}.id{font-size:11px;width:42px}
.plan{background:var(--blue);color:var(--ink);font-weight:650}
thead .plan,tfoot .plan{background:color-mix(in srgb,#4388ff 15%,var(--surface))}
thead .plan svg{width:12px;height:12px}
tbody tr:hover td:not(.plan){background:var(--surface-subtle)}
tbody .plan{padding-inline:3px;width:10%}
tbody input,.org button{background:transparent;width:100%;min-width:92px;padding:8px 5px;text-overflow:ellipsis;border:1px solid transparent;border-radius:6px;color:inherit;text-align:right;font-size:13px;font-weight:600;box-shadow:none}
tbody input.name{min-width:122px;text-align:left;color:var(--heading)}td small{display:block;color:var(--muted);padding:0 5px}
tbody :is(input,button):enabled:hover{border-color:var(--field-border)}
tbody :is(input,button){outline-offset:-2px}
tbody input:focus{outline:2px solid var(--accent-text);background:var(--surface)}tbody input[aria-invalid=true]{outline:2px solid var(--danger-text)}
.org{width:16%}.org button{min-width:125px;display:flex;align-items:center;gap:4px;text-align:left;font-weight:500;color:var(--muted)}
.org span{display:block;width:0;flex:1;overflow:hidden;text-overflow:ellipsis}.org svg{width:13px}
.operation{width:38px;text-align:center;padding:3px}.operation button{padding:7px;color:var(--muted);border:1px solid transparent;border-radius:7px}
.operation button:hover{color:var(--danger-text);background:var(--danger-bg)}
.rate{display:inline-block;min-width:54px;padding:3px 4px;margin-left:4px;border-radius:6px;text-align:center;font-size:11px;font-weight:650;background:var(--surface-subtle)}
.rate:before{content:'';display:inline-block;width:5px;height:5px;border-radius:50%;vertical-align:2px;margin-right:3px;background:currentColor}
.green{color:var(--success-text);background:var(--success-bg)}.yellow,.conflict{color:var(--warning-text);background:var(--warning-bg)}.orange{color:var(--budget-orange-text,#9b410b);background:var(--budget-orange-bg,#fff0e3)}.red{color:var(--danger-text);background:var(--danger-bg)}
.saved svg{color:var(--success-text)}.removed td:not(.operation){opacity:.6}.removed input{text-decoration:line-through}
.empty{text-align:center;padding:40px 10px;color:var(--muted);white-space:normal}.conflict{padding:12px;border-radius:10px}
footer{padding:14px 0}.text-button{color:var(--muted)}button:disabled{opacity:.55;cursor:default}tbody :disabled{opacity:1}
dialog{background:var(--surface);border:1px solid var(--line);color:var(--text);border-radius:16px;width:min(460px,94vw);padding:22px;margin:auto;font-size:14px}
dialog::backdrop{background:#0d19296b}dialog h2{font-size:18px;margin:0 0 12px}dialog p{margin-block:8px}
dialog .actions{margin-top:20px;justify-content:flex-end}dialog input{width:100%;border:1px solid var(--field-border);background:var(--surface);padding:10px;border-radius:8px}
.options{margin-top:10px;max-height:42vh;overflow:auto}.options button{display:flex;width:100%;justify-content:space-between;padding:10px;border-radius:6px}.options button:hover{background:var(--surface-subtle)}
@media(max-width:1100px){th,td{padding-inline:5px}.summary>div{padding:0 8px}.sheet{max-height:max(310px,calc(100dvh - 360px))}}
@media(max-width:720px){.symbol{display:none}.summary strong{font-size:15px}.summary>div{padding:0 5px}.summary small{font-size:10px}.actions{margin-left:0}.tools button,footer button,.actions button{padding:8px;font-size:12px}.summary{margin:12px 0}.sheet{max-height:56dvh}}
</style>
