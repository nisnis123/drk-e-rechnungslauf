<script setup lang="ts">
import type { InboxMetadata } from '~/utils/inboxPreview';
import { activationPayload, conditionKeys, fields, invoiceConditions, referenceKeys, ruleLabel, ruleSummary,
  selectedConditions, usableReference, type InboxRule, type ReferenceKey, type RuleKey } from '~/utils/inboxRules';

interface Target { id: number; name: string; organization: string }
interface Allocation { reservation_id: string; buyer_reference: string }
interface Trial { label: string; result: 'match' | 'miss' | 'conflict' }
const props = defineProps<{ source?: InboxMetadata; sender?: string | null; initialBudget?: number | null; rule?: InboxRule; fromInvoice?: boolean }>();
const emit = defineEmits<{ saved: [id: string]; pending: [value: boolean]; close: [] }>();
const existing = props.rule;
const bound = existing?.generated ? existing.buyer_reference : null;
const base = '/api/v1/inbox/rules';
const id = useId();
const targets = ref<Target[]>([]);
const budgetId = ref<number | null>(null);
const target = computed(() => targets.value.find(b => b.id === budgetId.value));
const pending = ref('');
const extraFields = ref<HTMLDetailsElement>();
const error = ref('');
const loadFailed = ref(false);
const saved = ref(false);
const trials = ref<Trial[]>([]);
const conflict = ref('');
const limited = ref(false);
const label = ref(existing?.label ?? '');
const main = ref<ReferenceKey>(bound || (existing?.buyer_reference && !existing.order_reference) ? 'buyer_reference' : 'order_reference');
const other = computed<ReferenceKey>(() => main.value === 'order_reference' ? 'buyer_reference' : 'order_reference');
const combine = ref(!!existing?.order_reference && !!existing.buyer_reference);
const manual = reactive({ order_reference: existing?.order_reference ?? '', buyer_reference: existing?.buyer_reference ?? '',
  seller_id: existing?.seller_id ?? '', sender: existing?.sender ?? '' });
const requests = new Map<number, string>();
const allocations = new Map<number, Allocation>();
const issued = ref<Allocation>();
const sourceValues = computed(() => invoiceConditions(props.source || {}, props.sender));
const chosen = ref<RuleKey[]>(sourceValues.value.order_reference ? ['order_reference'] :
  sourceValues.value.buyer_reference ? ['buyer_reference'] : []);
const available = computed(() => conditionKeys.filter(key => sourceValues.value[key]));
const contacts = computed(() => [
  { title: 'Kontaktperson', code: 'BT-56', value: props.source?.kunde_kontakt_name },
  { title: 'Telefon', code: 'BT-57', value: props.source?.kunde_telefon },
  { title: 'Kontakt-E-Mail', code: 'BT-58', value: props.source?.kunde_kontakt_email },
].filter(item => item.value));
const references = computed<ReferenceKey[]>(() => combine.value ? [main.value, other.value] : [main.value]);
const generated = computed(() => references.value.includes('buyer_reference') ? issued.value : undefined);
const conditions = computed(() => props.source
  ? selectedConditions(sourceValues.value, chosen.value)
  : selectedConditions({ ...manual, buyer_reference: generated.value?.buyer_reference ?? manual.buyer_reference },
    [...references.value, 'seller_id', 'sender']));
const body = computed(() => ({ ...conditions.value, budget_id: budgetId.value, label: label.value.trim() || null,
  ...(existing ? { version: existing.version, active: existing.active } : {}),
  ...(props.source ? { example: sourceValues.value } : {}),
  reservation_id: generated.value?.reservation_id }));
const hasReference = computed(() => referenceKeys.some(key => conditions.value[key]));
const invalid = computed(() => referenceKeys.some(key => conditions.value[key] && !usableReference(conditions.value[key])));
const incomplete = computed(() => combine.value && referenceKeys.some(key => !conditions.value[key]));
const ready = computed(() => target.value && hasReference.value && !invalid.value && !incomplete.value && !pending.value && !saved.value);
const changed = computed(() => existing
  ? (budgetId.value !== null && budgetId.value !== existing.budget_id) || label.value !== existing.label
    || conditionKeys.some(key => conditions.value[key] !== existing[key]) || incomplete.value
  : !!(budgetId.value || label.value || conditionKeys.some(key => conditions.value[key])));
defineExpose({ changed });
const summary = computed(() => ruleSummary(conditions.value));
const targetName = computed(() => target.value ? 'B' + target.value.id + ' · ' + target.value.name : '');
const additional = computed(() => [conditions.value.seller_id, conditions.value.sender,
  conditions.value[other.value]].filter(Boolean).length);
const outcome = computed(() => ({ match: targetName.value, miss: 'Regel greift nicht', conflict: 'Sekretariat prüft' }));

watch(budgetId, () => { issued.value = undefined; });
watch(body, () => { trials.value = []; conflict.value = ''; error.value = ''; });
async function perform(action: string, work: () => Promise<void>) {
  if (pending.value) return;
  pending.value = action;
  emit('pending', true);
  error.value = '';
  try { await work(); }
  catch (e) {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    error.value = typeof detail === 'string' ? detail : 'Die Anfrage ist fehlgeschlagen. Bitte erneut versuchen.';
  } finally { pending.value = ''; emit('pending', false); }
}
function load() {
  return perform('Budgets werden geladen …', async () => {
    loadFailed.value = true;
    const result = await $fetch<{ items: Target[] }>(base + '/targets');
    targets.value = result.items;
    budgetId.value = targets.value.find(b => b.id === (existing?.budget_id ?? props.initialBudget))?.id ?? null;
    loadFailed.value = false;
  });
}
onMounted(load);
function generate() {
  const budget = budgetId.value;
  if (!budget || bound) return;
  return perform('Käuferreferenz wird reserviert …', async () => {
    if (!requests.has(budget)) requests.set(budget, crypto.randomUUID());
    const allocation = allocations.get(budget) ?? await $fetch<Allocation>(base + '/buyer-reference', {
      method: 'POST', retry: 0, body: { budget_id: budget, request_id: requests.get(budget) },
    });
    allocations.set(budget, allocation);
    if (budget === budgetId.value) issued.value = allocation;
  });
}
function test() {
  if (!ready.value) return;
  if (trials.value.length) { trials.value = []; return; }
  return perform('Regel wird getestet …', async () => {
    const sample = existing ? { ...body.value, rule_id: existing.id } : body.value;
    const result = await $fetch<{ cases: Trial[]; conflict?: string; limited?: boolean }>(base + '/preview', { method: 'POST', body: sample });
    conflict.value = result.conflict || '';
    trials.value = conflict.value ? [] : result.cases;
    limited.value = !!result.limited;
  });
}
function save() {
  if (!ready.value || conflict.value) return;
  return perform('Regel wird gespeichert …', async () => {
    const result = await $fetch<{ id: string }>(base + '/' + (existing?.id ?? 'new'), { method: 'PUT', retry: 0, body: body.value });
    saved.value = true;
    emit('saved', result.id);
  });
}
function toggle() {
  if (!existing) return;
  return perform('Status wird geändert …', async () => {
    await $fetch(base + '/' + existing.id, { method: 'PUT', retry: 0, body: activationPayload(existing) });
    emit('saved', existing.id);
  });
}
</script>

<template>
  <section class="rule-editor" :aria-labelledby="id + '-title'">
    <header>
      <span class="symbol"><AppIcon :name="source ? 'document' : 'workflow'" /></span>
      <div>
        <p class="page-eyebrow">{{ source ? 'Geprüfte E-Rechnung' : 'Zuordnungsregel' }}</p>
        <h2 :id="id + '-title'">{{ source ? 'Regel aus Rechnung erstellen' : existing ? 'Regel bearbeiten' : 'Budget automatisch zuordnen' }}</h2>
      </div>
      <button v-if="source" type="button" class="secondary-button close" aria-label="Schließen" :disabled="!!pending" @click="emit('close')"><AppIcon name="close" /></button>
    </header>
    <div v-if="saved" class="done" role="status">
      <strong><AppIcon name="checked" />Regel gespeichert</strong>
      <p>{{ summary }} → {{ targetName }}</p>
      <p>Die Regel gilt für künftige Importe. Bereits eingegangene Rechnungen bleiben unverändert.</p>
      <AdminCopyValue v-if="generated" label="Käuferreferenz für das Lieferantenportal (BT-10)" :value="generated.buyer_reference" />
      <button type="button" class="secondary-button" @click="emit('close')">{{ fromInvoice || source ? 'Zurück zur Rechnung' : 'Weitere Regel anlegen' }}</button>
    </div>
    <form v-else :aria-busy="!!pending" @submit.prevent="save">
      <fieldset :disabled="!!pending" class="editor-fields">
        <div v-if="existing" class="caption state">
          <strong>{{ existing.active ? 'Aktiv' : 'Inaktiv' }} · {{ existing.label }}</strong>
          <button type="button" class="secondary-button" :disabled="changed" @click="toggle">{{ existing.active ? 'Deaktivieren' : 'Aktivieren' }}</button>
        </div>
        <label class="form-field budget">Zielbudget *
          <select v-model="budgetId" required :disabled="!!bound">
            <option :value="null">{{ existing && !targets.some(b => b.id === existing?.budget_id) ? existing.budget_name + ' · nicht buchbar' : 'Budget auswählen' }}</option>
            <option v-for="b in targets" :key="b.id" :value="b.id">B{{ b.id }} · {{ b.name }} · {{ b.organization }}</option>
          </select>
        </label>
        <p v-if="!pending && !loadFailed && !targets.length" class="subtle">Zurzeit gibt es kein buchbares Budget.</p>
        <template v-if="source">
          <div class="original">
            <div class="caption"><strong>{{ source.lieferant_name || 'E-Rechnung' }}</strong><span>{{ source.rechnungsnummer }}</span></div>
            <p class="subtle">Wählen Sie die Angaben, die bei künftigen Rechnungen gleich bleiben. Eine Bestellnummer oder Käuferreferenz genügt.</p>
            <label v-for="key in available" :key="key" class="source-field">
              <input v-model="chosen" type="checkbox" :value="key">
              <span>{{ fields[key].label }} <code v-if="fields[key].code">{{ fields[key].code }}</code></span>
              <strong>{{ sourceValues[key] }}</strong>
            </label>
            <details v-if="contacts.length">
              <summary>Kontakt beim Käufer · nur zur Information</summary>
              <p v-for="{ title, code, value } in contacts" :key="code" class="subtle">{{ title }} <code>{{ code }}</code> {{ value }}</p>
            </details>
          </div>
          <label class="form-field">Regelname (optional)<input v-model="label" maxlength="100" :placeholder="ruleLabel(conditions)"></label>
        </template>
        <template v-else>
          <fieldset v-if="!bound">
            <legend>Woran erkennen Sie die Rechnung?</legend>
            <div class="pair">
              <label v-for="key in referenceKeys" :key="key" class="choice" :class="{ selected: main === key }">
                <input v-model="main" :name="id + '-primary'" type="radio" :value="key">
                <span><strong>{{ fields[key].label }} <code>{{ fields[key].code }}</code></strong>
                  <small>{{ fields[key].hint }}</small></span>
              </label>
            </div>
          </fieldset>
          <div v-for="key in references" :key="key" class="entry">
            <template v-if="bound && key === 'buyer_reference'">
              <AdminCopyValue label="Käuferreferenz (BT-10)" :value="bound" />
              <p class="subtle">Die erzeugte Käuferreferenz und das zugehörige Budget sind fest mit dieser Regel verbunden.</p>
            </template>
            <template v-else>
              <label v-if="key !== main" :for="id + key">Zusätzlich {{ fields[key].label }} <code>{{ fields[key].code }}</code></label>
              <div class="entry-row">
                <input
                  v-if="key !== 'buyer_reference' || !generated" :id="id + key" v-model="manual[key]" :aria-label="fields[key].label + ' ' + fields[key].code"
                  :placeholder="key === 'buyer_reference' ? 'Käuferreferenz eingeben' : 'Bestellnummer oder Bezeichnung eingeben'"
                  maxlength="100" autocomplete="off" spellcheck="false"
                >
                <template v-if="key === 'buyer_reference'">
                  <template v-if="generated">
                    <output :id="id + key">{{ generated.buyer_reference }}</output>
                    <button type="button" class="secondary-button" @click="issued = undefined"><AppIcon name="undo" />Manuell</button>
                  </template>
                  <button v-else type="button" class="secondary-button" :disabled="!budgetId" @click="generate"><AppIcon name="plus" />ID erzeugen</button>
                </template>
              </div>
              <p v-if="key === 'buyer_reference'" class="subtle">{{ generated ? 'Interne ID reserviert. Nach dem Speichern in BT-10 beim Lieferanten hinterlegen. Keine Leitweg-ID.' : 'Vorhandene Referenz eingeben oder nach der Budgetwahl eine interne ID reservieren.' }}</p>
            </template>
          </div>
          <details ref="extraFields" class="more" :open="!!existing">
            <summary><AppIcon name="filter" />Weitere Bedingungen und Regelname{{ additional ? ' (' + additional + ')' : '' }}<AppIcon name="chevron" /></summary>
            <label class="combine"><input v-model="combine" type="checkbox">Auch {{ fields[other].label }} ({{ fields[other].code }}) abgleichen</label>
            <div class="pair">
              <label class="form-field"><span>Lieferantenkennung <code>BT-29</code></span><input v-model="manual.seller_id" placeholder="Alle Lieferanten" maxlength="100"></label>
              <label class="form-field">Mailabsender<input v-model="manual.sender" type="email" placeholder="Alle Absender" maxlength="254" autocomplete="off" @invalid="extraFields?.setAttribute('open', '')"></label>
            </div>
            <label class="form-field">Regelname (optional)<input v-model="label" maxlength="100" :placeholder="ruleLabel(conditions)"></label>
          </details>
        </template>
        <div class="summary" aria-live="polite">
          <AppIcon name="arrow" />
          <div>
            <strong v-if="invalid">Bitte eine konkrete Referenz ohne Platzhalter wie „NA“ eingeben.</strong>
            <strong v-else-if="incomplete">Bitte beide Referenzen eintragen oder die zusätzliche Bedingung abwählen.</strong>
            <strong v-else-if="!hasReference">Eine Bestellnummer (BT-13) oder Käuferreferenz (BT-10) genügt.</strong>
            <strong v-else>{{ summary }} → {{ targetName || 'Zielbudget auswählen' }}</strong>
            <p class="subtle">Alle angegebenen Werte müssen exakt stimmen. {{ conditions.sender ? 'Der Mailabsender ist festgelegt.' : 'Der Mailabsender darf wechseln.' }}</p>
          </div>
        </div>
        <div v-if="trials.length" class="trials" role="status">
          <strong>{{ source ? 'Probelauf mit dieser Rechnung' : 'Probelauf mit Beispielrechnungen' }}</strong>
          <p v-for="trial in trials" :key="trial.label"><span>{{ trial.label }}</span><strong :class="trial.result">{{ outcome[trial.result] }}</strong></p>
          <p v-if="trials.some(row => row.result === 'conflict')" class="conflict">Für diese Angaben greift auch eine Regel mit einem anderen Zielbudget. Die Zuordnung bleibt zur Prüfung offen.</p>
          <p v-if="source" class="subtle">Der Test berücksichtigt auch die übrigen Angaben dieser Rechnung. Nur ausgewählte Bedingungen werden gespeichert.</p>
          <p v-else class="subtle">Nur die eingetragenen Werte werden simuliert. Weitere Angaben auf echten Rechnungen können zusätzliche Regeln auslösen.</p>
          <p v-if="limited" class="subtle">Die Simulation zeigt Ihren Zuständigkeitsbereich. Die Kollisionsprüfung berücksichtigt alle Regeln.</p>
        </div>
        <p v-if="conflict" class="error-box" role="alert">{{ conflict }}</p>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
        <button v-if="loadFailed && !pending" type="button" class="secondary-button" @click="load">Budgets erneut laden</button>
        <p v-if="pending" class="subtle" role="status">{{ pending }}</p>
        <footer>
          <button v-if="existing && changed" type="button" class="secondary-button" @click="emit('close')">Verwerfen</button>
          <button type="button" class="secondary-button" :disabled="!ready" :aria-expanded="!!trials.length" @click="test"><AppIcon name="search" />{{ trials.length ? 'Test schließen' : 'Regel testen' }}</button>
          <button type="submit" class="primary-button" :disabled="!ready || !!conflict"><AppIcon name="check" />{{ existing ? 'Änderungen speichern' : 'Regel speichern' }}</button>
        </footer>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.rule-editor { container-type:inline-size; min-width:0; color:var(--text); overflow-wrap:anywhere; }
header, footer, .caption, .trials p { display:flex; align-items:center; justify-content:space-between; gap:12px; }
header { justify-content:flex-start; margin-bottom:22px; }
footer { flex-wrap:wrap; }
.symbol { display:grid; place-items:center; width:46px; height:46px; flex:none; border-radius:12px; background:var(--accent-soft); color:var(--accent-text); }
.symbol svg { width:24px; height:24px; }
.close { flex:none; margin-left:auto; padding-inline:12px; }
h2 { color:var(--heading); font-size:1.28rem; line-height:1.25; font-weight:680; letter-spacing:-.03em; margin-top:4px; }
fieldset, form, .entry, .original, .pair>* { min-width:0; padding:0; margin:0; border:0; }
.editor-fields { display:grid; gap:18px; font-size:14px; }
.budget select, .entry-row input, output { width:100%; min-width:0; font-size:15px; }
legend { font-size:14px; margin-bottom:10px; font-weight:620; }
.pair { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
.choice, .source-field, .combine { display:flex; align-items:center; cursor:pointer; gap:10px; }
.choice { padding:13px; align-items:flex-start; border-radius:10px; border:1px solid var(--field-border); }
.choice:hover, .choice.selected { border-color:var(--accent); }
.choice.selected, .source-field:has(:checked) { background:var(--accent-soft); }
.choice small { display:block; font-size:12px; color:var(--muted); margin-top:3px; }
.choice strong, .source-field span { font-weight:620; }
input[type=radio], input[type=checkbox] { width:17px; height:17px; margin-top:2px; flex:none; accent-color:var(--accent); }
code { display:inline-block; padding:1px 5px; background:var(--info-bg); color:var(--info-text); font-size:11.5px; border-radius:4px; white-space:nowrap; }
.entry { display:grid; gap:7px; }
.entry label, .form-field, .combine { font-size:13px; }
.entry-row { display:flex; gap:8px; align-items:stretch; }
.entry-row input, output { padding:11px 12px; border-radius:8px; border:1px solid var(--field-border); background:var(--surface); font-family:ui-monospace,monospace; }
.entry-row input::placeholder { font-family:system-ui,sans-serif; font-size:14px; }
output { background:var(--success-bg); color:var(--success-text); border-color:var(--success-line); font-weight:600; }
.entry-row button { flex:none; }
.more { margin-block:-6px; }
summary { min-height:40px; outline-offset:3px; cursor:pointer; font-size:13px; font-weight:590; color:var(--muted); display:flex; gap:8px; align-items:center; list-style:none; }
summary::-webkit-details-marker { display:none; }
summary svg,.summary svg,.done svg { flex:none; width:17px; height:17px; }
summary svg:last-child { margin-left:auto; }
details[open] summary svg:last-child { transform:rotate(180deg); }
.more .pair { margin:15px 0; align-items:end; }
.combine { padding:6px 0; }
.summary { display:flex; align-items:flex-start; gap:10px; background:var(--surface-subtle); padding:14px; border-radius:10px; }
.summary svg { margin-top:2px; }
.summary p { margin-top:3px; }
.trials p { gap:6px; flex-wrap:wrap; border-top:1px solid var(--line); margin-top:7px; padding-top:7px; font-size:13px; }
.trials .match { color:var(--success-text); }
.trials .conflict { color:var(--warning-text); }
.original { border:1px solid var(--line); border-radius:12px; padding:12px; }
.original>.subtle { margin:4px 0 12px; }
.caption { flex-wrap:wrap; gap:4px; }
.source-field { display:grid; grid-template-columns:auto minmax(0,1fr) minmax(0,1fr); border-radius:7px; padding:10px; font-size:13px; }
.source-field strong { font-family:ui-monospace,monospace; font-weight:500; text-align:right; }
.original details { border-top:1px solid var(--line); margin-top:8px; }
.original details p { margin-top:5px; }
.done { display:grid; gap:12px; font-size:14px; }
.done>strong { display:flex; gap:6px; align-items:center; color:var(--success-text); }
.done>button { justify-self:start; }
.rule-editor :deep(.copy-row input) { padding:10px; min-height:43px; border-radius:8px; }
.state { background:var(--surface-subtle); padding:10px 14px; border-radius:10px; gap:10px; }
.state strong { flex:1 1 200px; min-width:0; }
.state button { min-height:38px; }
@container (max-width:450px) {
  .pair { grid-template-columns:minmax(0,1fr); gap:9px; }
  .choice { padding:10px 12px; }
  .source-field { grid-template-columns:auto minmax(0,1fr); gap:4px 10px; }
  .source-field input { grid-row:1/3; }
  .source-field strong { grid-column:2; text-align:left; }
  h2 { font-size:18px; }
  .entry-row { flex-direction:column; }
  .symbol { width:38px; height:38px; }
}
@container (max-width:360px) {
  footer { flex-direction:column; align-items:stretch; }
  .symbol { display:none; }
}
</style>
