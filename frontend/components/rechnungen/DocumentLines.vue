<script setup lang="ts">
import { defaultTaxReason, newDocumentLine, type DocumentLine } from '~/services/outgoingDocument';
import { lineNet } from '~/utils/outgoingAmounts';
import { invoiceUnit } from '~/utils/invoiceDisplay';

const props = withDefaults(defineProps<{ modelValue: DocumentLine[]; defaults?: { tax_category: string; tax_rate: string; exemption_reason: string | null }; currency: string; positionOffset?: number }>(), { defaults: undefined, positionOffset: 0 });
const emit = defineEmits<{ 'update:modelValue': [DocumentLine[]] }>();
const modes = reactive(new WeakMap<DocumentLine, 'percent' | 'absolute'>());
const unitCodes = ['H87', 'HUR', 'DAY', 'KGM', 'LTR', 'MTR', 'KMT', 'C62'];
const { units, status: unitStatus, load: loadUnits } = useInvoiceUnitCatalog();
const unitNames = computed(() => new Map(units.value?.map(unit => [unit.code, unit.name])));
const unitEditor = shallowRef<{ line: DocumentLine; field: HTMLSelectElement }>();

onMounted(() => watch(
  () => props.modelValue.some(line => /^[A-Z0-9]{2,3}$/.test(line.einheit) && invoiceUnit(line.einheit) === line.einheit),
  hasCatalogUnit => { if (hasCatalogUnit) loadUnits(); },
  { immediate: true },
));

function storedUnit(line: DocumentLine) {
  const label = invoiceUnit(line.einheit, line.menge);
  return label === line.einheit ? unitNames.value.get(line.einheit) ?? label : label;
}

function changeUnit(line: DocumentLine, event: Event) {
  const field = event.target as HTMLSelectElement;
  if (!field.selectedOptions[0]?.hasAttribute('data-unit-catalog')) {
    line.einheit = field.value;
    return;
  }
  field.value = line.einheit;
  unitEditor.value = { line, field };
  loadUnits();
}

async function closeUnitEditor(code?: string) {
  const editor = unitEditor.value;
  if (!editor) return;
  if (code && props.modelValue.includes(editor.line)) editor.line.einheit = code;
  unitEditor.value = undefined;
  await nextTick();
  editor.field.focus();
}
const taxCategories = [
  { value: 'E', label: 'Steuerbefreit' }, { value: 'S', label: 'Steuerpflichtig' },
  { value: 'Z', label: 'Nullsteuersatz' }, { value: 'AE', label: 'Reverse Charge' },
  { value: 'K', label: 'Innergemeinschaftlich' }, { value: 'G', label: 'Ausfuhr' },
  { value: 'O', label: 'Nicht steuerbar' },
];
function mode(line: DocumentLine) { return modes.get(line) || (Number(line.rabatt_betrag?.replace(',', '.')) ? 'absolute' : 'percent'); }
function changeMode(line: DocumentLine, event: Event) {
  modes.set(line, (event.target as HTMLSelectElement).value as 'percent' | 'absolute');
  line.rabatt_betrag = '0'; line.rabatt_prozent = '0';
}
function taxChanged(line: DocumentLine) {
  if (line.steuerkategorie !== 'S') line.umsatzsteuersatz = '0';
  else if (/^0+(?:[.,]0+)?$/.test(line.umsatzsteuersatz)) line.umsatzsteuersatz = '';
  line.steuerbefreiungsgrund = ['S', 'Z'].includes(line.steuerkategorie) ? null : props.defaults?.tax_category === line.steuerkategorie ? defaultTaxReason(props.defaults.exemption_reason) : '';
}
function taxLabel(line: DocumentLine) { return taxCategories.find(item => item.value === line.steuerkategorie)?.label || 'Steuerkategorie auswählen'; }
function needsReason(line: DocumentLine) { return !!line.steuerkategorie && !['S', 'Z'].includes(line.steuerkategorie); }
function revealInvalidField(event: Event) {
  // Native form validation must also reach required fields in a closed disclosure.
  const details = (event.target as HTMLElement).closest('details');
  if (details) details.open = true;
}
function add() { emit('update:modelValue', [...props.modelValue, newDocumentLine(props.modelValue.length + 1, props.defaults)]); }
function remove(index: number) { emit('update:modelValue', props.modelValue.filter((_, i) => i !== index)); }
// Keep disclosure state and discount mode with the line when another is removed.
const lineKeys = new WeakMap<DocumentLine, number>();
let nextKey = 0;
function lineKey(line: DocumentLine) {
  if (!lineKeys.has(line)) lineKeys.set(line, nextKey++);
  return lineKeys.get(line)!;
}
</script>

<template>
  <div class="positions" @invalid.capture="revealInvalidField">
    <p class="subtle">Preise sind netto. Komma oder Punkt sind möglich, ohne Tausendertrennzeichen. Ein Rabatt in {{ currency }} gilt für die gesamte Position.</p>
    <table class="position-table">
      <caption class="sr-only">Rechnungspositionen bearbeiten</caption>
      <colgroup><col class="col-description"><col class="col-quantity"><col class="col-unit"><col class="col-price"><col class="col-discount"><col class="col-net"><col class="col-action"></colgroup>
      <thead><tr><th scope="col">Leistung / Artikel</th><th scope="col" class="number-heading">Menge</th><th scope="col">Einheit</th><th scope="col" class="number-heading">Einzelpreis</th><th scope="col">Rabatt</th><th scope="col" class="number-heading">Netto {{ currency }}</th><th scope="col"><span class="sr-only">Aktion</span></th></tr></thead>
      <tbody v-for="(line, i) in modelValue" :key="lineKey(line)" data-invoice-line>
        <tr class="entry-row">
          <td class="description"><label><span class="mobile-label">Position {{ positionOffset + i + 1 }} · Leistung / Artikel</span><textarea v-model="line.beschreibung" name="beschreibung" :aria-label="`Position ${positionOffset + i + 1}: Leistung`" required maxlength="1000" rows="1" placeholder="Leistung oder Artikel beschreiben" /></label></td>
          <td><label><span class="mobile-label">Menge</span><input v-model="line.menge" name="menge" class="numeric" :aria-label="`Position ${positionOffset + i + 1}: Menge`" inputmode="decimal" required pattern="[0-9]+([.,][0-9]{1,6}0*)?"></label></td>
          <td>
            <label>
              <span class="mobile-label">Einheit</span>
              <select name="einheit" :aria-label="`Position ${positionOffset + i + 1}: Einheit`" @change="changeUnit(line, $event)">
                <option v-if="!unitCodes.includes(line.einheit)" :value="line.einheit" selected>{{ storedUnit(line) }}</option>
                <option v-for="code in unitCodes" :key="code" :value="code" :selected="code === line.einheit">{{ invoiceUnit(code) }}</option>
                <option value="_catalog" data-unit-catalog>Sonstiges</option>
              </select>
            </label>
          </td>
          <td class="price-cell"><label><span class="mobile-label">Einzelpreis netto · {{ currency }}</span><input v-model="line.einzelpreis_netto" name="einzelpreis_netto" class="numeric" :aria-label="`Position ${positionOffset + i + 1}: Einzelpreis netto in ${currency}`" inputmode="decimal" required pattern="[0-9]+([.,][0-9]{1,6}0*)?"></label></td>
          <td class="discount-cell">
            <span class="mobile-label">Rabatt</span>
            <div class="discount-control">
              <input v-if="mode(line) === 'percent'" v-model="line.rabatt_prozent" name="rabatt_prozent" class="numeric" :aria-label="`Position ${positionOffset + i + 1}: Rabatt in Prozent`" inputmode="decimal" required pattern="[0-9]+([.,][0-9]{1,2}0*)?">
              <input v-else v-model="line.rabatt_betrag" name="rabatt_betrag" class="numeric" :aria-label="`Position ${positionOffset + i + 1}: Rabatt als Betrag in ${currency}`" inputmode="decimal" required pattern="[0-9]+([.,][0-9]{1,2}0*)?">
              <select :value="mode(line)" :aria-label="`Position ${positionOffset + i + 1}: Rabattart`" @change="changeMode(line, $event)"><option value="percent">%</option><option value="absolute">{{ currency }}</option></select>
            </div>
          </td>
          <td class="net"><span class="mobile-label">Positionssumme netto · {{ currency }}</span><output :aria-label="`Position ${positionOffset + i + 1}: Nettosumme in ${currency}`">{{ lineNet(line) }}</output></td>
          <td class="action-cell"><button class="remove-button" type="button" :disabled="modelValue.length === 1" :aria-label="`Position ${positionOffset + i + 1} entfernen`" :title="modelValue.length === 1 ? 'Mindestens eine Position ist erforderlich' : `Position ${positionOffset + i + 1} entfernen`" @click="remove(i)"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" /></svg><span class="mobile-label">Entfernen</span></button></td>
        </tr>
        <tr class="tax-row"><td colspan="7">
          <details class="tax-details">
            <summary>
              <span class="tax-summary">
                <span class="position-number">{{ positionOffset + i + 1 }}</span>
                <span>{{ taxLabel(line) }}<span v-if="line.steuerkategorie && line.steuerkategorie !== 'E'"> · {{ line.umsatzsteuersatz || '–' }} %</span><span v-if="needsReason(line)" :class="{ 'missing-reason': !line.steuerbefreiungsgrund?.trim() }"> · {{ line.steuerbefreiungsgrund?.trim() || 'Begründung fehlt' }}</span></span>
              </span>
              <span class="edit-tax">Steuerangaben <span class="when-closed">bearbeiten</span><span class="when-open">schließen</span><span aria-hidden="true" class="chevron">⌄</span></span>
            </summary>
            <div class="tax-fields" :class="{ 'tax-exempt': line.steuerkategorie === 'E' }">
              <label>Steuerkategorie<select v-model="line.steuerkategorie" name="steuerkategorie" :aria-label="`Position ${positionOffset + i + 1}: Steuerkategorie`" required @change="taxChanged(line)"><option value="" disabled>Bitte wählen</option><option v-for="item in taxCategories" :key="item.value" :value="item.value">{{ item.label }}</option></select></label>
              <label v-if="line.steuerkategorie && line.steuerkategorie !== 'E'">Umsatzsteuer in Prozent<input v-model="line.umsatzsteuersatz" name="umsatzsteuersatz" :aria-label="`Position ${positionOffset + i + 1}: Umsatzsteuer in Prozent`" inputmode="decimal" required :readonly="line.steuerkategorie !== 'S'" pattern="[0-9]+([.,][0-9]{1,2}0*)?"></label>
              <RechnungenTaxReasonSelect v-if="needsReason(line)" v-model="line.steuerbefreiungsgrund" :category="line.steuerkategorie" :label="`Position ${positionOffset + i + 1}: Begründung der Steuerbehandlung`" class="tax-reason" />
            </div>
          </details>
        </td></tr>
      </tbody>
    </table>
    <button type="button" class="secondary-button add-position" :disabled="modelValue.length >= 200" @click="add">+ Position hinzufügen</button>
    <RechnungenInvoiceUnitDialog
v-if="unitEditor" :units="units ?? null" :status="unitStatus"
                                 :current-code="unitCodes.includes(unitEditor.line.einheit) ? undefined : unitEditor.line.einheit"
                                 :quantity="unitEditor.line.menge" @retry="loadUnits" @select="closeUnitEditor($event)" @close="closeUnitEditor()" />
  </div>
</template>

<style scoped>
.positions{container-type:inline-size;display:grid;gap:16px;min-width:0}
.position-table{width:100%;border-collapse:collapse;table-layout:fixed}
.col-quantity{width:8%}.col-unit{width:11%}.col-price{width:12%}.col-discount{width:17%}.col-net{width:12%}.col-action{width:48px}
.position-table th{text-align:left;font-size:12px;color:var(--muted);padding:0 6px 12px;font-weight:600}.position-table th.number-heading{text-align:right}
.position-table td{padding:14px 6px 0;vertical-align:top}.position-table tbody{border-top:1px solid var(--line)}
.position-table :deep(:is(input,select,textarea)){display:block;box-sizing:border-box;width:100%;min-width:0;height:44px;min-height:44px;margin:0;border:1px solid var(--field-border);border-radius:8px;background:var(--surface);padding:10px;font:inherit;font-size:14px;line-height:22px;font-weight:400}
.position-table textarea{height:auto;resize:vertical;field-sizing:content;max-height:220px}.position-table :deep(select){padding:8px 6px}.position-table label{display:block}
.numeric,.net{font-variant-numeric:tabular-nums;text-align:right}
.discount-control{display:grid;grid-template-columns:minmax(0,1fr) 65px;gap:0}.discount-control input{border-radius:8px 0 0 8px}.discount-control select{border-radius:0 8px 8px 0;border-left:0;background-color:var(--surface-subtle)}
.net output{display:block;min-height:44px;padding:10px 0;font-size:16px;line-height:24px;font-weight:700;overflow-wrap:anywhere}
.remove-button{display:flex;align-items:center;justify-content:center;gap:8px;min-height:44px;width:100%;padding:8px;border:0;border-radius:8px;background:none;color:var(--muted)}.remove-button svg{width:19px;height:19px;flex-shrink:0}.remove-button:hover:not(:disabled){color:var(--danger-text);background:var(--danger-bg)}.remove-button:disabled{opacity:.4;cursor:default}
.position-table .tax-row td{padding:4px 6px 14px}.tax-details{min-width:0}.tax-details summary{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:44px;padding:6px 0;font-size:12px;line-height:1.5;cursor:pointer;color:var(--muted);font-weight:400}.tax-details summary::-webkit-details-marker{display:none}
.tax-summary{display:flex;align-items:baseline;gap:8px;min-width:0;overflow-wrap:anywhere}.position-number{display:inline-flex;justify-content:center;align-items:center;min-width:22px;height:22px;border-radius:6px;background:var(--surface-subtle);font-size:11px;font-weight:700;flex-shrink:0}.missing-reason{color:var(--danger-text);font-weight:600}
.edit-tax{display:flex;align-items:center;gap:4px;color:var(--accent-text);font-weight:600;flex-shrink:0}.chevron{font-size:18px;margin-left:4px}.when-open{display:none}.tax-details[open] .when-open{display:inline}.tax-details[open] .when-closed{display:none}.tax-details[open] .chevron{transform:rotate(180deg)}
.tax-fields{display:grid;grid-template-columns:minmax(180px,1fr) minmax(140px,.6fr) minmax(0,2fr);gap:16px;padding:16px;background:var(--surface-subtle);border-radius:10px}.tax-fields>label,.tax-fields :deep(.form-field){display:grid;align-content:start;gap:6px;font-size:12px;font-weight:600;color:var(--muted)}.position-table input[readonly]{background:var(--surface-subtle);color:var(--muted)}
.tax-fields.tax-exempt{grid-template-columns:minmax(180px,1fr) minmax(0,2.6fr)}
.mobile-label{display:none}.add-position{justify-self:start}
@container(max-width:900px){
  .position-table colgroup,.position-table thead{display:none}.position-table,.position-table tbody,.position-table tr,.position-table td{display:block;width:100%}.position-table tbody{border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:16px}.position-table tbody:last-child{margin-bottom:0}
  .position-table .entry-row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.position-table td{padding:0}.description{grid-column:1/-1}.mobile-label{display:block;font-size:12px;font-weight:600;margin-bottom:6px;color:var(--muted)}
  .position-table :deep(:is(input,select,textarea)){font-size:16px}.discount-control{grid-template-columns:minmax(0,1fr) 85px}.numeric{text-align:left}.net{text-align:left;align-self:center}.net output{padding:0;min-height:24px}.action-cell{align-self:end}.remove-button{width:auto;margin-left:auto}.remove-button .mobile-label{margin:0;color:inherit}
  .position-table .tax-row td{padding:12px 0 0;margin-top:12px;border-top:1px solid var(--line)}.tax-details summary{align-items:start;flex-direction:column;gap:8px}.edit-tax{min-height:32px}.tax-fields{grid-template-columns:repeat(2,minmax(0,1fr));padding:12px;gap:12px}.tax-reason{grid-column:1/-1}
  .tax-fields.tax-exempt{grid-template-columns:minmax(0,1fr)}
}
@container(max-width:420px){.price-cell,.discount-cell{grid-column:1/-1}}
@container(max-width:260px){.position-table .entry-row,.tax-fields{grid-template-columns:minmax(0,1fr)}.position-table tbody{padding:12px}.remove-button{margin-left:0}.description,.price-cell,.discount-cell{grid-column:auto}.edit-tax{flex-wrap:wrap}}
</style>
