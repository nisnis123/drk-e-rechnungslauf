<script setup lang="ts">
import { newDocumentLine, type DocumentLine, type TaxDefaults } from '~/services/outgoingDocument';
import { lineNet } from '~/utils/outgoingAmounts';
import { cents, decimal, documentGrossAmounts } from '~/utils/budgetDistribution';
const props = withDefaults(defineProps<{ modelValue: DocumentLine[]; budgets: Record<string, number | null>; standardBudget: number | null; multipleBudgets: boolean; currency: string; defaults?: TaxDefaults; incomeBudget?: boolean }>(), { defaults: undefined, incomeBudget: true });
const emit = defineEmits<{ 'update:modelValue': [DocumentLine[]]; 'update:budgets': [Record<string, number | null>] }>();
const groups = computed(() => {
  const result: { id: string; title: string; lines: DocumentLine[] }[] = [];
  for (const line of props.modelValue) { const id = line.abschnitt_id || ''; const previous = result[result.length - 1]; if (previous?.id === id) previous.lines.push(line); else result.push({ id, title: line.abschnitt || '', lines: [line] }); }
  return result;
});
const sectioned = computed(() => props.modelValue.some(line => !!line.abschnitt_id));
function money(value: bigint) { return new Intl.NumberFormat('de-DE', { style: 'currency', currency: props.currency }).format(Number(decimal(value))); }
const totals = computed(() => {
  try {
    const net = props.modelValue.reduce((sum, line) => sum + cents(lineNet(line)), 0n);
    const gross = documentGrossAmounts(props.modelValue).reduce((sum, value) => sum + cents(value), 0n);
    return { net: money(net), tax: money(gross - net), gross: money(gross) };
  } catch { return { net: '—', tax: '—', gross: '—' }; }
});
function sectionTotal(lines: DocumentLine[]) { try { return new Intl.NumberFormat('de-DE', { style: 'currency', currency: props.currency }).format(Number(decimal(lines.reduce((sum, line) => sum + cents(lineNet(line)), 0n)))); } catch { return '—'; } }
function enableSections() {
  if (sectioned.value) return props.modelValue;
  const id = crypto.randomUUID(); return props.modelValue.map(line => ({ ...line, abschnitt_id: id, abschnitt: 'Leistungen' }));
}
function add() { const lines = enableSections(); const id = crypto.randomUUID(); emit('update:modelValue', [...lines, { ...newDocumentLine(lines.length + 1, props.defaults), abschnitt_id: id, abschnitt: '' }]); }
function rename(id: string, event: Event) { const title = (event.target as HTMLInputElement).value; emit('update:modelValue', props.modelValue.map(line => line.abschnitt_id === id ? { ...line, abschnitt: title } : line)); }
function replaceLines(id: string, lines: DocumentLine[]) { const group = groups.value.find(group => group.id === id)!; const first = props.modelValue.findIndex(line => line.abschnitt_id === id); emit('update:modelValue', [...props.modelValue.slice(0, first), ...lines.map(line => ({ ...line, abschnitt_id: id, abschnitt: group.title })), ...props.modelValue.slice(first + group.lines.length)]); }
function remove(id: string) { const remaining = props.modelValue.filter(line => line.abschnitt_id !== id); emit('update:modelValue', remaining.length ? remaining : [newDocumentLine(1, props.defaults)]); emit('update:budgets', Object.fromEntries(Object.entries(props.budgets).filter(([key]) => key !== id))); }
function move(index: number, direction: number) { const ordered = [...groups.value]; [ordered[index], ordered[index + direction]] = [ordered[index + direction]!, ordered[index]!]; emit('update:modelValue', ordered.flatMap(group => group.lines)); }
watch([() => props.multipleBudgets, sectioned], ([enabled, active]) => { if (enabled && !active) emit('update:modelValue', enableSections()); }, { immediate: true });
</script>
<template>
  <div class="invoice-sections">
    <RechnungenDocumentLines v-if="!sectioned" :model-value="modelValue" :defaults="defaults" :currency="currency" @update:model-value="emit('update:modelValue', $event)" />
    <section v-for="(group, index) in sectioned ? groups : []" :key="group.id" class="invoice-section" :aria-label="group.title || 'Neuer Rechnungsabschnitt'">
      <header class="section-fields"><label class="form-field">Abschnittsüberschrift<input :value="group.title" required maxlength="200" placeholder="z. B. Hausvermietung" @input="rename(group.id, $event)"></label><BudgetChoice v-if="multipleBudgets" :model-value="budgets[group.id] === undefined ? standardBudget : budgets[group.id] ?? null" :label="incomeBudget ? 'Budget intern' : 'Ausgabenbudget intern'" :income="incomeBudget" required @update:model-value="emit('update:budgets', { ...budgets, [group.id]: $event })" /></header>
      <div class="section-lines"><RechnungenDocumentLines :model-value="group.lines" :position-offset="groups.slice(0, index).reduce((sum, item) => sum + item.lines.length, 0)" :defaults="defaults" :currency="currency" @update:model-value="replaceLines(group.id, $event)" /></div>
      <footer><div class="section-tools"><button v-if="index" type="button" class="secondary-button" :aria-label="group.title + ' nach oben verschieben'" @click="move(index, -1)">Nach oben</button><button v-if="index < groups.length - 1" type="button" class="secondary-button" :aria-label="group.title + ' nach unten verschieben'" @click="move(index, 1)">Nach unten</button><button type="button" class="secondary-button" @click="remove(group.id)">Abschnitt entfernen</button></div><span class="section-total">Zwischensumme netto <strong>{{ sectionTotal(group.lines) }}</strong></span></footer>
    </section>
    <button type="button" class="secondary-button" @click="add">Abschnitt hinzufügen</button>
    <p v-if="sectioned" class="subtle">Überschriften und Zwischensummen erscheinen auf der Rechnung. Die Budgetzuordnung bleibt intern.</p>
    <dl class="live-totals" aria-label="Gesamtbetrag der Rechnung"><div><dt>Netto</dt><dd>{{ totals.net }}</dd></div><div><dt>Umsatzsteuer</dt><dd>{{ totals.tax }}</dd></div><div class="gross-total"><dt>Gesamtbetrag brutto</dt><dd>{{ totals.gross }}</dd></div></dl>
  </div>
</template>
<style scoped>
.invoice-sections{display:grid;gap:18px;min-width:0}.invoice-sections>button{justify-self:start}.invoice-section{border:1px solid var(--line);border-radius:12px;min-width:0;overflow:clip;background:var(--surface)}.section-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:18px;padding:18px;background:var(--surface-subtle);align-items:end}.section-lines{padding:18px;min-width:0}.invoice-section footer{display:flex;justify-content:space-between;gap:14px;align-items:center;flex-wrap:wrap;border-top:1px solid var(--line);padding:14px 18px;font-size:13px}.invoice-section footer strong{font-variant-numeric:tabular-nums;margin-left:8px}.section-total{margin-left:auto;text-align:right}.live-totals{justify-self:end;display:grid;gap:10px;min-width:min(100%,320px);max-width:100%;font-size:14px;font-variant-numeric:tabular-nums;border-top:1px solid var(--line);padding-top:18px}.live-totals>div{display:flex;justify-content:space-between;gap:24px}.live-totals dd{text-align:right;margin:0}.gross-total{font-size:16px;font-weight:700}.section-tools{display:flex;gap:8px;flex-wrap:wrap}.section-tools button{font-size:12px;padding:8px 10px}@media(max-width:600px){.section-lines{padding:10px}.section-fields{padding:16px}.invoice-section footer{align-items:start;flex-direction:column}}
</style>
