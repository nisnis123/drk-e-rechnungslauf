<script setup lang="ts">
import { decimal, distributionError, distributionRemainder, distributionTotals, positionCents, shareAmounts, shareInputs, readDistributionSource, type DistributionDraft } from '~/utils/budgetDistribution';
import { invoiceQuantity, invoiceUnit } from '~/utils/invoiceDisplay';
const props = defineProps<{ modelValue: DistributionDraft[]; standardBudget: number | null; total: string; currency: string; metadata: Record<string, unknown> | null; structured: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [DistributionDraft[]] }>();
const expanded = reactive(new Set<string>());
const sourceData = computed(() => readDistributionSource(props.metadata));
const sources = computed(() => sourceData.value.lines);
const needsRefresh = computed(() => {
  if (!props.structured || !sources.value.some(line => line.amount.startsWith('-'))) return false;
  const amounts = new Map(props.modelValue.map(line => [line.position, line.amount]));
  return sources.value.some(source => {
    const saved = amounts.get(source.position);
    return saved === undefined ? source.amount.startsWith('-') : positionCents(saved) !== positionCents(source.amount);
  });
});
const issue = computed(() => distributionError(props.modelValue, props.total, props.standardBudget));
const unassigned = (line: DistributionDraft) => line.shares.length === 1 && !line.shares[0]!.budgetId;
const awaitingBudget = computed(() => !props.standardBudget && props.modelValue.some(unassigned));
const money = (value: string) => { try { return new Intl.NumberFormat('de-DE', { style: 'currency', currency: props.currency || 'EUR' }).format(Number(value.replace(',', '.'))); } catch { return value; } };
const remainder = computed(() => { try { return decimal(distributionRemainder(props.modelValue, props.total)); } catch { return '—'; } });
const budgetTotals = computed(() => {
  if (issue.value) return [];
  const totals = distributionTotals(props.modelValue, props.total, props.standardBudget);
  return [...totals].filter(([,value]) => value > 0n).map(([budget, amount]) => ({ budget, amount: decimal(amount) }));
});
function update(work: (lines: DistributionDraft[]) => void) { const lines = structuredClone(toRaw(props.modelValue)); work(lines); emit('update:modelValue', lines); }
watch(() => props.standardBudget, budget => {
  if (!budget || !props.modelValue.some(unassigned)) return;
  update(lines => {
    for (const line of lines.filter(unassigned)) line.shares[0]!.budgetId = budget;
  });
});
function whole(line: DistributionDraft, budgetId = props.standardBudget): DistributionDraft {
  const value = line.mode === 'quantity' ? line.quantity : line.mode === 'percent' ? '100' : line.amount;
  return { ...line, shares: [{ budgetId, value }] };
}
function restorePositions() {
  // Older drafts omitted returns, which can also shift VAT by a cent on later lines.
  const existing = new Map(structuredClone(toRaw(props.modelValue)).map(line => [line.position, line]));
  emit('update:modelValue', sources.value.map(source => {
    const line = existing.get(source.position);
    if (!line) return whole(source);
    line.amount = source.amount;
    if (line.shares.length === 1) return whole(line, line.shares[0]!.budgetId ?? props.standardBudget);
    if (distributionError([line])) expanded.add(line.position);
    return line;
  }));
}
function add(source?: DistributionDraft) {
  const line = whole(source ?? { position: 'manual:' + crypto.randomUUID(), description: '', amount: '', quantity: '', mode: 'amount', shares: [] });
  expanded.add(line.position); update(lines => lines.push(line));
}
function split(index: number) {
  update(lines => {
    const line = lines[index]!;
    if (line.shares.length === 1) {
      line.shares = shareInputs(line).map((value, i) => ({ budgetId: i === 0 ? line.shares[0]!.budgetId : null, value }));
    }
  });
  expanded.add(props.modelValue[index]!.position);
}
function modeChanged(index: number, event: Event) {
  const mode = (event.target as HTMLSelectElement).value as DistributionDraft['mode'];
  update(lines => {
    const line = lines[index]!;
    const values = shareInputs(line, mode);
    line.mode = mode;
    line.shares.forEach((share, i) => { share.value = values[i]!; });
  });
}
function removeShare(index: number, shareIndex: number) {
  update(lines => {
    const line = lines[index]!;
    line.shares.splice(shareIndex, 1);
    if (line.shares.length === 1) lines[index] = whole(line, line.shares[0]!.budgetId);
  });
}
function changed() { for (const line of props.modelValue) if (line.shares.length === 1) line.shares[0]!.value = line.mode === 'quantity' ? line.quantity : line.mode === 'percent' ? '100' : line.amount; emit('update:modelValue', props.modelValue); }
onMounted(() => {
  if (!props.modelValue.length && props.structured) restorePositions();
  props.modelValue.filter(line => line.shares.length > 1).forEach(line => expanded.add(line.position));
});
</script>
<template>
  <div class="budget-distribution">
    <p class="subtle">Ganze Positionen zuordnen oder einzelne Posten aufteilen. Ein verbleibender Restbetrag wird dem Standardbudget zugeordnet. Das Rechnungsoriginal bleibt erhalten.</p>
    <p v-if="sourceData.invalid.length" class="field-error" role="alert">Betrag oder Steuersatz nicht lesbar bei Position {{ sourceData.invalid.join(', ') }}. Bitte den Restbetrag und die Verteilung mit dem Original abgleichen.</p>
    <p v-if="awaitingBudget" class="subtle" role="status">Wählen Sie oben ein Standardbudget für alle noch offenen ganzen Positionen.</p>
    <div v-if="needsRefresh">
      <p class="subtle">Die Aufteilung weicht vom Original ab. Sie können alle fehlenden Positionen ergänzen und die Bruttobeträge neu berechnen. Ihre Budgetauswahl bleibt erhalten.</p>
      <button type="button" class="secondary-button" @click="restorePositions">Originalpositionen aktualisieren</button>
    </div>
    <p v-if="modelValue.some(line => line.amount.startsWith('-'))" class="subtle">Negative Positionen wie Pfandrückgaben mindern den Betrag des gewählten Budgets. Ordnen Sie die Abzüge zusammen mit den zugehörigen Ausgaben zu.</p>
    <section v-for="(line, index) in modelValue" :key="line.position" class="distribution-position">
      <header><div><strong>{{ index + 1 }} · {{ line.description || 'Neue Position' }}</strong><p class="subtle">{{ line.quantity ? invoiceQuantity(line.quantity) + ' ' + invoiceUnit('C62', line.quantity) + ' · ' : '' }}{{ money(line.amount) }} brutto</p></div><button v-if="!expanded.has(line.position)" type="button" class="secondary-button" @click="split(index)">{{ line.shares.length > 1 ? 'Aufteilung ändern' : 'Aufteilen' }}</button><button v-else type="button" class="secondary-button" :disabled="!!distributionError([line])" @click="expanded.delete(line.position)">Aufteilung übernehmen</button></header>
      <div v-if="line.position.startsWith('manual:')" class="manual-fields"><label class="form-field">Position / Artikel<input v-model="line.description" required maxlength="1000" @input="changed"></label><label class="form-field">Positionsbetrag brutto<input v-model="line.amount" required inputmode="decimal" @input="changed"></label><label class="form-field">Gesamtmenge (optional)<input v-model="line.quantity" inputmode="decimal" @input="changed"></label></div>
      <div v-if="expanded.has(line.position)" class="distribution-editor">
        <label class="form-field">Aufteilen nach<select :value="line.mode" @change="modeChanged(index, $event)"><option value="amount">Betrag</option><option value="quantity" :disabled="!line.quantity">Menge</option><option value="percent">Prozent</option></select></label>
        <p v-if="line.mode === 'quantity' ? line.quantity.startsWith('-') : line.mode === 'amount' && line.amount.startsWith('-')" class="subtle">Bitte die Anteile mit Minuszeichen eingeben.</p>
        <div v-for="(share, shareIndex) in line.shares" :key="shareIndex" class="share-row">
          <BudgetChoice v-model="share.budgetId" :label="'Budget für Anteil ' + (shareIndex + 1)" required @update:model-value="changed" />
          <label class="form-field">{{ line.mode === 'quantity' ? 'Teilmenge' : line.mode === 'percent' ? 'Prozent' : 'Betrag brutto' }}<input v-model="share.value" required inputmode="decimal" :aria-invalid="!!distributionError([line])" @input="changed"></label>
          <output>{{ money(shareAmounts(line)[shareIndex] || '0') }}</output>
          <button v-if="line.shares.length > 1" type="button" class="secondary-button" :aria-label="'Anteil ' + (shareIndex + 1) + ' entfernen'" @click="removeShare(index, shareIndex)">Entfernen</button>
        </div>
        <button type="button" class="secondary-button" @click="update(lines => lines[index]!.shares.push({ budgetId: null, value: '' }))">Budgetanteil hinzufügen</button>
        <p v-if="distributionError([line])" class="field-error" role="alert">{{ distributionError([line]) }}</p><p v-else class="allocation-complete" role="status">Position vollständig zugeordnet</p>
      </div>
      <div v-else class="whole-position"><BudgetChoice v-if="line.shares.length === 1" v-model="line.shares[0]!.budgetId" label="Ganze Position zuordnen" required @update:model-value="changed" /><p v-else class="subtle">{{ line.shares.length }} Budgetanteile · {{ money(line.amount) }}</p></div>
      <button type="button" class="remove-position" @click="update(lines => lines.splice(index, 1))">Position aus der Verteilung entfernen</button>
    </section>
    <div class="distribution-add"><button v-if="!structured" type="button" class="secondary-button" @click="add()">Position ergänzen</button><template v-for="source in sources.filter(s => !modelValue.some(line => line.position === s.position))" :key="source.position"><button type="button" class="secondary-button" @click="add(source)">{{ source.description }} hinzufügen</button></template></div>
    <p v-if="issue && !awaitingBudget" class="field-error" role="alert">{{ issue }}</p>
    <p class="remainder">Restbetrag: <strong>{{ money(remainder) }}</strong><template v-if="remainder !== '0.00' && remainder !== '—' && !remainder.startsWith('-')"> → Standardbudget{{ standardBudget ? ' B' + standardBudget : ' noch auswählen' }}</template></p>
    <dl class="distribution-totals"><template v-for="row in budgetTotals" :key="row.budget"><dt>Budget B{{ row.budget }} · brutto</dt><dd>{{ money(row.amount) }}</dd></template></dl>
  </div>
</template>
<style scoped>
.distribution-totals{display:grid;grid-template-columns:1fr auto;gap:10px;font-size:13px;margin:0}.distribution-totals dd{margin:0;font-variant-numeric:tabular-nums}
.budget-distribution{display:grid;gap:16px;margin-top:16px;min-width:0}.distribution-position{border:1px solid var(--line);border-radius:10px;min-width:0;background:var(--surface)}.distribution-position header{padding:16px;display:flex;gap:14px;justify-content:space-between;align-items:center;flex-wrap:wrap}.distribution-position strong{overflow-wrap:anywhere}.distribution-position header p{margin:5px 0 0}.distribution-editor,.manual-fields,.whole-position{padding:16px;border-top:1px solid var(--line);display:grid;gap:14px;min-width:0}.share-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(90px,.45fr);gap:12px;align-items:end}.share-row output{font-variant-numeric:tabular-nums}.share-row button{justify-self:end}.manual-fields{grid-template-columns:repeat(2,minmax(0,1fr))}.manual-fields>:first-child{grid-column:1/-1}.remove-position{font-size:12px;color:var(--muted);padding:10px 16px;text-align:left}.field-error{color:var(--danger-text);font-size:13px;margin:0}.allocation-complete{color:var(--success-text);font-size:13px;margin:0}.remainder{border-top:1px solid var(--line);padding-top:14px;font-size:13px}.distribution-add{display:flex;gap:10px;flex-wrap:wrap}@media(max-width:500px){.share-row,.manual-fields{grid-template-columns:minmax(0,1fr)}.manual-fields>:first-child{grid-column:auto}.share-row button{justify-self:start}}
</style>
