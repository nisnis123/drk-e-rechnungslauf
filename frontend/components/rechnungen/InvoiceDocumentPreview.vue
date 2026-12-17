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
    <InvoicePositionTable v-if="!hidePositions" :metadata="metadata" :show-totals="!positionsOnly" />
    <details v-if="!positionsOnly" class="payment"><summary>Zahlungsangaben und Steuerdaten</summary><dl class="invoice-facts">
      <div><dt>Kontoinhaber</dt><dd>{{ metadata.kontoname || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>IBAN</dt><dd>{{ metadata.iban || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>BIC</dt><dd>{{ metadata.bic || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Bank</dt><dd>{{ metadata.bankname || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>USt-IdNr.</dt><dd>{{ metadata.ust_idnr || 'Nicht hinterlegt' }}</dd></div>
      <div><dt>Steuernummer</dt><dd>{{ metadata.steuernummer || 'Nicht hinterlegt' }}</dd></div>
      <div v-if="metadata.skonto_prozent != null"><dt>Skonto</dt><dd>{{ sourceNumber(metadata.skonto_prozent) }} %<template v-if="metadata.skonto_tage != null"> innerhalb von {{ sourceNumber(metadata.skonto_tage) }} Tagen</template></dd></div>
    </dl><p class="multiline">{{ metadata.zahlungsbedingung_text || 'Keine Zahlungsbedingungen hinterlegt.' }}</p></details>
  </div>
</template>
<script setup lang="ts">
import InvoicePositionTable from './InvoicePositionTable.vue';
import { invoiceDate } from '~/utils/invoiceDisplay';
import { sourceNumber, type InboxMetadata } from '~/utils/inboxPreview';
import type { DocumentValidationReport } from '~/types/documentValidation';

defineProps<{ metadata: InboxMetadata; positionsOnly?: boolean; hidePositions?: boolean; report?: DocumentValidationReport }>();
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
.invoice-position-table:not(:last-child) { margin-bottom:18px; }
.payment > dl, .payment > p { margin-top: 16px; }
.notice { padding: 14px; border-radius: 8px; background: var(--surface-subtle); }
@container(max-width:420px) { .invoice-facts, .parties { grid-template-columns: minmax(0, 1fr); } }
</style>
