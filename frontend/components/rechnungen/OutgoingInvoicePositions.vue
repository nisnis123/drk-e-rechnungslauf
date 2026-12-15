<script setup lang="ts">
import { computed } from 'vue';
import type { OutgoingPositions } from '~/services/invoiceService';
import { invoiceMoney, invoiceQuantity, invoiceUnit } from '~/utils/invoiceDisplay';

const props = defineProps<{
  positions: OutgoingPositions;
  currency: string;
  net?: number | string;
  tax?: number | string;
  gross: number | string;
  payable?: number | string | null;
}>();

function money(value?: number | string | null) {
  return invoiceMoney(value, props.currency === 'EUR' ? '€' : props.currency);
}
function price(value: string) {
  return money(value.replace(/(\.\d{2}\d*?)0+$/, '$1'));
}
function percent(value: string) {
  return invoiceQuantity(value) + ' %';
}

const showPayable = computed(() => props.payable != null && money(props.payable) !== money(props.gross));
</script>

<template>
  <div class="outgoing-positions">
    <table :class="{ 'has-discount': positions.show_discount }" role="table">
      <caption class="sr-only">Rechnungspositionen und Zwischensummen netto</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">Leistung</th>
          <th scope="col" role="columnheader" class="number">Menge</th>
          <th scope="col" role="columnheader" class="number">Einzelpreis netto</th>
          <th scope="col" role="columnheader" class="number">USt</th>
          <th v-if="positions.show_discount" scope="col" role="columnheader" class="number">Rabatt</th>
          <th scope="col" role="columnheader" class="number">Netto</th>
        </tr>
      </thead>
      <tbody v-for="(group, index) in positions.groups" :key="index" role="rowgroup">
        <tr v-if="group.title" class="section-title-row" role="row">
          <th :colspan="positions.show_discount ? 6 : 5" scope="rowgroup" role="rowheader">{{ group.title }}</th>
        </tr>
        <tr v-for="line in group.positions" :key="line.number" class="position-row" role="row">
          <td class="position-description" role="cell">
            <div class="description">
              <span class="position-number">{{ line.number }}</span>
              <div>
                <div class="description-text">{{ line.description }}</div>
                <p v-if="line.tax_note" class="tax-note">{{ line.tax_note }}</p>
              </div>
            </div>
          </td>
          <td role="cell" class="number"><span class="mobile-label" aria-hidden="true">Menge</span>{{ invoiceQuantity(line.quantity) }} {{ invoiceUnit(line.unit, line.quantity) }}</td>
          <td role="cell" class="number"><span class="mobile-label" aria-hidden="true">Einzelpreis netto</span>{{ price(line.unit_price) }}</td>
          <td role="cell" class="number"><span class="mobile-label" aria-hidden="true">USt</span>{{ percent(line.tax_percent) }}</td>
          <td v-if="positions.show_discount" role="cell" class="number"><span class="mobile-label" aria-hidden="true">Rabatt</span>{{ line.discount_kind === 'amount' ? money(line.discount_value) : percent(line.discount_value) }}</td>
          <td role="cell" class="number line-total"><span class="mobile-label" aria-hidden="true">Netto</span>{{ money(line.net_amount) }}</td>
        </tr>
        <tr v-if="group.title" class="subtotal-row" role="row">
          <th :colspan="positions.show_discount ? 5 : 4" scope="row" role="rowheader">Zwischensumme netto</th>
          <td role="cell" class="number">{{ money(group.subtotal) }}</td>
        </tr>
      </tbody>
    </table>

    <div class="totals-panel" :class="{ 'has-tax-note': positions.tax_note }">
      <dl class="totals">
        <div><dt>Netto</dt><dd class="number">{{ money(net) }}</dd></div>
        <div><dt>Umsatzsteuer</dt><dd class="number">{{ money(tax) }}</dd></div>
        <div class="grand-total"><dt>Rechnungsbetrag</dt><dd class="number">{{ money(gross) }}</dd></div>
        <div v-if="showPayable"><dt>Zahlbetrag</dt><dd class="number">{{ money(payable) }}</dd></div>
      </dl>
      <p v-if="positions.tax_note" class="tax-note shared-tax-note">{{ positions.tax_note }}</p>
    </div>
  </div>
</template>

<style scoped>
.outgoing-positions { container-type: inline-size; min-width: 0; }
table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: .875rem; }
th, td { padding: 10px 6px; text-align: start; vertical-align: top; overflow-wrap: anywhere; }
.number { text-align: end; font-variant-numeric: tabular-nums; }
thead th { border-bottom: 1px solid var(--line); color: var(--muted); font-size: .8rem; }
thead th:nth-child(2) { width: 14%; }
thead th:nth-child(3) { width: 19%; }
thead th:nth-child(4) { width: 10%; }
thead th:last-child { width: 17%; }
.has-discount thead th:nth-child(5) { width: 13%; }
.section-title-row th { background: var(--surface-subtle); font-weight: 700; }
.position-row td { border-bottom: 1px solid var(--line); }
.position-description { min-width: 8ch; }
.description { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; }
.position-number { color: var(--muted); }
.description-text { white-space: pre-wrap; }
.tax-note { margin: 4px 0 0; color: var(--muted); font-size: .8rem; overflow-wrap: anywhere; }
.subtotal-row > * { border-top: 1px solid var(--line); font-weight: 650; }
.subtotal-row th { color: var(--muted); }
.mobile-label { display: none; }

.totals-panel { border-top: 1px solid var(--line); margin-top: 14px; padding-top: 10px; }
.totals { display: grid; gap: 4px; max-width: 300px; margin: 0 0 0 auto; font-size: .875rem; }
.totals > div { display: flex; justify-content: space-between; gap: 10px 16px; }
.totals dd { margin: 0; overflow-wrap: anywhere; }
.grand-total { border-top: 1px solid var(--line); margin-top: 4px; padding-top: 6px; font-weight: 700; }

@container (min-width: 476px) {
  .has-tax-note { display: grid; grid-template-columns: minmax(0, 1fr) minmax(15rem, auto); align-items: end; gap: 16px; }
  .has-tax-note .totals { grid-column: 2; grid-row: 1; width: 100%; }
  .shared-tax-note { grid-column: 1; grid-row: 1; }
}

@container (max-width: 475px) {
  table, tbody, .section-title-row, .section-title-row th { display: block; }
  thead { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; }
  .position-row, .subtotal-row {
    display: grid;
    gap: 5px 16px;
    padding: 9px 8px;
    border-bottom: 1px solid var(--line);
  }
  .position-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .subtotal-row { grid-template-columns: minmax(0, 1fr) auto; column-gap: 8px; }
  .position-row td, .subtotal-row > * { border: 0; padding: 0; }
  .position-description { grid-column: 1 / -1; margin-bottom: 3px; }
  .position-row .number:nth-child(even) { text-align: start; }
  .position-row .line-total { grid-column: 2; text-align: end; font-weight: 650; }
  .has-discount .line-total { grid-column: 1 / -1; display: flex; justify-content: space-between; }
  .mobile-label { display: block; color: var(--muted); font-size: .75rem; font-weight: 400; }
  .totals { max-width: none; }
}
</style>
