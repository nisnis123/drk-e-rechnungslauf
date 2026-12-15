<template>
  <div class="invoice-document-preview">
    <template v-if="!positionsOnly">
    <p class="subtle">Ausgelesene Angaben aus dem importierten Original. Beträge und Mengen werden mit ihrer ursprünglichen Genauigkeit angezeigt.</p>
    <p v-if="report?.status !== 'gueltig' || report?.partial_profile" class="notice">Die Angaben sind noch nicht vollständig technisch bestätigt. Bitte den Prüfbericht und das Original berücksichtigen.</p>
    <dl class="invoice-facts">
      <div><dt>{{ metadata.dokumenttyp === '381' ? 'Gutschriftsnummer' : 'Rechnungsnummer' }}</dt><dd>{{ metadata.rechnungsnummer || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Rechnungsdatum</dt><dd>{{ invoiceDate(metadata.rechnungsdatum) }}</dd></div>
      <div><dt>Fällig am</dt><dd>{{ invoiceDate(metadata.faelligkeitsdatum) }}</dd></div>
      <div><dt>Käuferreferenz</dt><dd>{{ metadata.kundennummer || 'Nicht hinterlegt' }}</dd></div>
      <div v-if="metadata.bestellnummer"><dt>Bestellnummer</dt><dd>{{ metadata.bestellnummer }}</dd></div>
      <div v-if="metadata.leistung_beginn || metadata.leistung_ende"><dt>Leistungszeitraum</dt><dd>{{ invoiceDate(metadata.leistung_beginn) }} – {{ invoiceDate(metadata.leistung_ende) }}</dd></div>
    </dl>
    <div class="parties">
      <section><h3>Lieferant</h3><p><strong>{{ metadata.lieferant_name || 'Nicht hinterlegt' }}</strong></p><p>{{ metadata.lieferant_adresse }}</p><p>{{ [metadata.lieferant_plz, metadata.lieferant_ort].filter(Boolean).join(' ') }}</p><p>{{ metadata.lieferant_land }}</p><p>{{ metadata.lieferant_email }}</p></section>
      <section><h3>Rechnungsempfänger</h3><p><strong>{{ metadata.kunde_name || 'Nicht hinterlegt' }}</strong></p><p>{{ metadata.kunde_adresse }}</p><p>{{ [metadata.kunde_plz, metadata.kunde_ort].filter(Boolean).join(' ') }}</p><p>{{ metadata.kunde_land }}</p><p>{{ metadata.kunde_email }}</p></section>
    </div>
    <section v-if="metadata.rechnungstexte?.length || metadata.betreff" class="invoice-texts" aria-label="Rechnungstexte">
      <h3>Rechnungstexte</h3>
      <template v-if="metadata.rechnungstexte?.length">
        <p v-for="(note, index) in metadata.rechnungstexte" :key="index" class="multiline">{{ note.text }}</p>
      </template>
      <p v-else class="multiline">{{ metadata.betreff }}</p>
    </section>
    </template>
    <h3>Rechnungspositionen <span class="subtle">({{ positions.length }})</span></h3>
    <table v-if="positions.length" class="positions">
      <caption class="sr-only">Positionen aus dem Rechnungsoriginal. Preise und Positionssummen sind netto.</caption>
      <thead><tr><th scope="col">Pos.</th><th scope="col">Beschreibung</th><th scope="col">Menge / Einheit</th><th scope="col">Preis netto</th><th scope="col">USt.</th><th scope="col">Summe netto</th></tr></thead>
      <tbody><tr v-for="(line, index) in positions" :key="index">
        <td><span class="mobile-label">Position</span>{{ line.positionsnummer || '–' }}</td>
        <td class="description"><span class="mobile-label">Beschreibung</span><div class="multiline">{{ line.beschreibung || 'Nicht hinterlegt' }}<p v-if="line.rabatt_prozent != null" class="subtle">Rabatt: {{ sourceNumber(line.rabatt_prozent) }} %</p></div></td>
        <td class="number"><span class="mobile-label">Menge / Einheit</span><span>{{ [invoiceQuantity(line.menge), invoiceUnit(line.einheit, line.menge)].filter(Boolean).join(' ') }}</span></td>
        <td class="number"><span class="mobile-label">Preis netto</span>{{ money(line.einzelpreis_netto) }}</td>
        <td class="number"><span class="mobile-label">Umsatzsteuer</span><span>{{ sourceNumber(line.umsatzsteuersatz) }}{{ line.umsatzsteuersatz != null ? ' %' : '' }}<small v-if="line.steuerkategorie" class="subtle">Kategorie {{ line.steuerkategorie }}</small></span></td>
        <td class="number"><span class="mobile-label">Summe netto</span>{{ money(line.positions_gesamtpreis_netto) }}</td>
      </tr></tbody>
    </table>
    <p v-else class="notice">Es sind keine ausgelesenen Positionen hinterlegt. Bitte die Positionen im Original prüfen.</p>
    <template v-if="!positionsOnly">
    <dl class="totals">
      <div><dt>Gesamt netto</dt><dd>{{ money(metadata.gesamtbetrag_netto) }}</dd></div>
      <div><dt>Umsatzsteuer</dt><dd>{{ money(metadata.gesamt_umsatzsteuerbetrag) }}</dd></div>
      <div><dt>Gesamt brutto</dt><dd>{{ money(metadata.gesamtbetrag_brutto) }}</dd></div>
      <div class="payable"><dt>Zahlbetrag</dt><dd>{{ money(metadata.zahlbetrag) }}</dd></div>
    </dl>
    <details class="payment"><summary>Zahlungsangaben und Steuerdaten</summary><dl class="invoice-facts">
      <div><dt>Kontoinhaber</dt><dd>{{ metadata.kontoname || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>IBAN</dt><dd>{{ metadata.iban || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>BIC</dt><dd>{{ metadata.bic || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Bank</dt><dd>{{ metadata.bankname || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>USt-IdNr.</dt><dd>{{ metadata.ust_idnr || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Steuernummer</dt><dd>{{ metadata.steuernummer || 'Nicht hinterlegt' }}</dd></div>
      <div v-if="metadata.skonto_prozent != null"><dt>Skonto</dt><dd>{{ sourceNumber(metadata.skonto_prozent) }} %<template v-if="metadata.skonto_tage != null"> innerhalb von {{ sourceNumber(metadata.skonto_tage) }} Tagen</template></dd></div>
    </dl><p class="multiline">{{ metadata.zahlungsbedingung_text || 'Keine Zahlungsbedingungen hinterlegt.' }}</p></details>
    </template>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue';
import { invoiceDate, invoiceQuantity, invoiceUnit } from '~/utils/invoiceDisplay';
import { sourceNumber, sourceMoney, type InboxMetadata } from '~/utils/inboxPreview';
import type { DocumentValidationReport } from '~/types/documentValidation';

const props = defineProps<{ metadata: InboxMetadata; positionsOnly?: boolean; report?: DocumentValidationReport }>();
const positions = computed(() => props.metadata.posten || []);
const money = (value: string | number | null | undefined) => sourceMoney(value, props.metadata.waehrung);
</script>
<style scoped>
.invoice-document-preview { container-type: inline-size; min-width: 0; overflow-wrap: anywhere; }
.invoice-document-preview > p, .invoice-document-preview > div, .invoice-document-preview > dl, .invoice-document-preview > details { margin-bottom: 18px; }
.subtle { color: var(--muted); font-size: .875rem; }
summary { cursor: pointer; padding: 16px; font-weight: 650; background: var(--surface-subtle); }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: -3px; }
h3 { font-size: 1rem; font-weight: 650; margin: 0 0 12px; }
.invoice-facts, .parties { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 24px; }
dt { font-size: .85rem; color: var(--muted); } dd { margin: 4px 0 0; font-weight: 550; }
.parties p { margin: 4px 0; } .multiline { white-space: pre-wrap; }
.invoice-texts { margin-bottom: 24px; }.invoice-texts p + p { margin-top: 16px; }
.positions { width: 100%; border-collapse: collapse; font-size: .9rem; table-layout: fixed; }
th, td { padding: 12px 8px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
th { font-size: .8rem; color: var(--muted); } th:first-child { width: 7%; } th:nth-child(2) { width: 30%; } th:nth-child(n+3) { text-align: right; }
.number { text-align: right; font-variant-numeric: tabular-nums; } small { display: block; margin-top: 4px; }
.mobile-label { display: none; } .totals { margin-top: 18px; margin-left: auto; max-width: 420px; }
.totals > div { display: flex; justify-content: space-between; gap: 18px; padding: 8px 0; } .totals dd { text-align: right; margin: 0; font-variant-numeric: tabular-nums; }
.payable { border-top: 1px solid var(--line); font-weight: 700; } .payment > dl, .payment > p { margin-top: 16px; }
.notice { padding: 14px; border-radius: 8px; background: var(--surface-subtle); }
@container(max-width:640px) {
  .positions, tbody, tr, td { display: block; width: 100%; } thead { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; }
  .positions tr { padding: 12px 0; border-bottom: 1px solid var(--line); } .positions td { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); gap: 12px; padding: 6px 0; border: 0; text-align: left; }
  .mobile-label { display: block; color: var(--muted); font-size: .8rem; } .totals { max-width: none; }
}
@container(max-width:420px) { .invoice-facts, .parties { grid-template-columns: minmax(0, 1fr); } }
</style>
