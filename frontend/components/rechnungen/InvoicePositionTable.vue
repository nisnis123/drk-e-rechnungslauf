<template>
  <section class="invoice-position-table">
    <h3>Rechnungspositionen <span v-if="positions.length" class="subtle">({{ positions.length }})</span></h3>
    <table v-if="positions.length" class="positions">
      <caption class="sr-only">Positionen aus dem Rechnungsoriginal. Preise und Positionssummen sind netto.</caption>
      <thead><tr><th scope="col">Pos.</th><th scope="col">Beschreibung</th><th scope="col">Menge / Einheit</th><th scope="col">Preis netto</th><th scope="col">USt.</th><th scope="col">Summe netto</th></tr></thead>
      <tbody><tr v-for="(line, index) in positions" :key="index">
        <td><span class="mobile-label">Position</span>{{ line.positionsnummer || '–' }}</td>
        <td class="description"><span class="mobile-label">Beschreibung</span>
          <div>
            <strong v-if="line.artikelname && line.artikelname !== line.artikelnummer" class="multiline">{{ line.artikelname }}</strong>
            <div class="multiline">{{ line.beschreibung || line.artikelnummer || 'Nicht hinterlegt' }}</div>
            <small v-if="line.artikelnummer && line.beschreibung && line.artikelnummer !== line.beschreibung" class="subtle">Art.-Nr. {{ line.artikelnummer }}</small>
            <p v-if="line.rabatt_prozent != null" class="subtle">Rabatt: {{ sourceNumber(line.rabatt_prozent) }} %</p>
          </div>
        </td>
        <td class="number"><span class="mobile-label">Menge / Einheit</span><span>{{ [invoiceQuantity(line.menge), invoiceUnit(line.einheit, line.menge)].filter(Boolean).join(' ') }}</span></td>
        <td class="number"><span class="mobile-label">Preis netto</span>{{ money(line.einzelpreis_netto) }}</td>
        <td class="number"><span class="mobile-label">Umsatzsteuer</span><span>{{ sourceNumber(line.umsatzsteuersatz) }}{{ line.umsatzsteuersatz != null ? ' %' : '' }}<small v-if="line.steuerkategorie" class="subtle">Kategorie {{ line.steuerkategorie }}</small></span></td>
        <td class="number"><span class="mobile-label">Summe netto</span>{{ money(line.positions_gesamtpreis_netto) }}</td>
      </tr></tbody>
    </table>
    <p v-else class="notice">Es sind keine ausgelesenen Positionen hinterlegt. Bitte die Positionen im Original prüfen.</p>
    <dl v-if="showTotals && hasTotals" class="totals" aria-label="Summen aus dem Original">
      <div><dt>Gesamt netto</dt><dd>{{ money(metadata.gesamtbetrag_netto) }}</dd></div>
      <div><dt>Umsatzsteuer</dt><dd>{{ money(metadata.gesamt_umsatzsteuerbetrag) }}</dd></div>
      <div><dt>Gesamt brutto</dt><dd>{{ money(metadata.gesamtbetrag_brutto) }}</dd></div>
      <div class="payable"><dt>Zahlbetrag</dt><dd>{{ money(metadata.zahlbetrag) }}</dd></div>
    </dl>
  </section>
</template>
<script setup lang="ts">
import { computed } from 'vue';
import { invoiceQuantity, invoiceUnit } from '~/utils/invoiceDisplay';
import { sourceNumber, sourceMoney, type InboxMetadata } from '~/utils/inboxPreview';

const props = defineProps<{ metadata: InboxMetadata; showTotals?: boolean }>();
const positions = computed(() => props.metadata.posten || []);
const hasTotals = computed(() => {
  const { gesamtbetrag_netto, gesamt_umsatzsteuerbetrag, gesamtbetrag_brutto, zahlbetrag } = props.metadata;
  return [gesamtbetrag_netto, gesamt_umsatzsteuerbetrag, gesamtbetrag_brutto, zahlbetrag].some(value => value != null && value !== '');
});
const money = (value: string | number | null | undefined) => sourceMoney(value, props.metadata.waehrung);
</script>
<style scoped>
.invoice-position-table { container-type:inline-size; min-width:0; overflow-wrap:anywhere; }
.subtle { color:var(--muted); font-size:.875rem; }
h3 { font-size:1rem; font-weight:650; margin:0 0 12px; }
.multiline { white-space:pre-wrap; }
.notice { padding:14px; border-radius:8px; background:var(--surface-subtle); }
.positions { width: 100%; border-collapse: collapse; font-size: .9rem; table-layout: fixed; }
th, td { padding: 12px 8px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
th { font-size: .8rem; color: var(--muted); } th:first-child { width: 7%; } th:nth-child(2) { width: 30%; } th:nth-child(n+3) { text-align: right; }
.number { text-align: right; font-variant-numeric: tabular-nums; } small { display: block; margin-top: 4px; }
.mobile-label { display: none; }
.totals { margin:18px 0 0 auto; max-width:420px; }
.totals > div { display:flex; justify-content:space-between; gap:18px; padding:8px 0; }
.totals dt { font-size:.85rem; color:var(--muted); }
.totals dd { text-align:right; margin:0; font-weight:550; font-variant-numeric:tabular-nums; }
.payable { border-top:1px solid var(--line); font-weight:700; }
.payable dd { font-weight:inherit; }
@container(max-width:640px) {
  .totals { max-width:none; }
  .positions, tbody, tr, td { display: block; width: 100%; } thead { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; }
  .positions tr { padding: 12px 0; border-bottom: 1px solid var(--line); } .positions td { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); gap: 12px; padding: 6px 0; border: 0; text-align: left; }
  .mobile-label { display: block; color: var(--muted); font-size: .8rem; }
}
</style>
