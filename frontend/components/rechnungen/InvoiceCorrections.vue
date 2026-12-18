<template>
  <section v-if="visible || error" class="correction-panel detail-card" aria-label="Korrekturen und Zahlungen">
    <header v-if="!outgoing" class="heading">
      <h2>Korrekturen und Zahlungen</h2>
    </header>
    <p v-if="error" class="notice" role="status">{{ error }}</p>
    <template v-if="entry">
      <dl class="balance" aria-live="polite">
        <div><dt>Ursprünglicher Zahlbetrag</dt><dd>{{ money(entry.balance.original) }}</dd></div>
        <div v-if="entry.balance.return_fee && Number(entry.balance.return_fee)"><dt>Weiterberechnete Bankgebühren</dt><dd>+{{ money(entry.balance.return_fee) }}</dd></div>
        <div v-if="entry.balance.discount && Number(entry.balance.discount)"><dt>{{ outgoing ? 'Skonto gewährt' : 'Skonto genutzt' }}</dt><dd>−{{ money(entry.balance.discount) }}</dd></div>
        <div v-if="entry.balance.goodwill && Number(entry.balance.goodwill)"><dt>Erlassener Restbetrag</dt><dd>−{{ money(entry.balance.goodwill) }}</dd></div>
        <div v-if="Number(entry.balance.credit) && !entry.balance.cancelled"><dt>Teilgutschriften</dt><dd>−{{ money(entry.balance.credit) }}</dd></div>
        <div v-if="Number(entry.balance.paid)"><dt>Zahlungen erfasst</dt><dd>{{ money(entry.balance.paid) }}</dd></div>
        <div v-if="Number(entry.balance.offset_in)"><dt>Verrechnet</dt><dd>{{ money(entry.balance.offset_in) }}</dd></div>
        <div v-if="Number(entry.balance.settled)"><dt>Ausgleich erfasst</dt><dd>{{ money(entry.balance.settled) }}</dd></div>
        <div class="result"><dt>{{ Number(entry.balance.refundable) ? outgoing ? 'Rückzahlung an Kunden offen' : 'Rückzahlung vom Lieferanten offen' : 'Offener Betrag' }}</dt>
          <dd>{{ money(Number(entry.balance.refundable) ? entry.balance.refundable : entry.balance.outstanding) }}</dd></div>
      </dl>
      <ul v-if="entry.credits.length" class="credits">
        <li v-for="credit in entry.credits" :key="credit.id">
          <div><strong>{{ credit.kind === 'storno' ? 'Stornorechnung' : 'Teilgutschrift' }} {{ credit.number }}</strong><p class="subtle">{{ money(credit.amount) }} · {{ creditStatus(credit) }}</p></div>
          <NuxtLink v-if="credit.refund_invoice_id" class="secondary-button" :to="`/rechnungen/RechnungseingangEinzelansicht?id=${credit.refund_invoice_id}`">Freigabevorgang öffnen</NuxtLink>
          <RechnungenInvoiceCreditPdf :invoice-id="invoiceId" :credit="credit" />
        </li>
      </ul>
      <details v-if="entry.events.length" class="payment-evidence">
        <summary>Zahlungs- und Ausgleichsnachweise</summary>
        <ul class="credits">
          <li v-for="event in entry.events" :key="event.id">
            <div><strong>{{ eventLabel[event.kind] }} · {{ money(event.amount) }}</strong>
              <p class="subtle">{{ invoiceDate(event.date) }}<template v-if="event.other_number"> · {{ event.other_number }}</template></p>
              <p>{{ event.evidence }}</p>
            </div>
          </li>
        </ul>
      </details>
      <div v-if="entry.balance.correction_pending" class="actions">
        <p class="subtle" role="status">Die Zustellung des Korrekturbelegs ist noch nicht bestätigt.</p>
        <button type="button" class="secondary-button" @click="emit('changed')">Status aktualisieren</button>
      </div>
      <div v-if="!entry.balance.correction_pending" class="actions">
        <p v-if="hasDiscount && entry.can_record_payment && !entry.balance.tracked" class="subtle">Zahlungen mit Skonto bitte im Freigabeprozess beim Bezahldatum bestätigen.</p>
        <button v-if="!outgoing && entry.can_record_payment && !paymentOpen" type="button" class="secondary-button" @click="paymentOpen = true">{{ hasDiscount && !entry.balance.tracked ? 'Teilzahlung erfassen' : 'Zahlung erfassen' }}</button>
        <NuxtLink v-if="Number(entry.manual_refundable ?? entry.balance.refundable)" class="secondary-button" to="/rechnungen/stornos?view=cash">Offene Ausgleiche ansehen</NuxtLink>
      </div>
      <RechnungenInvoiceSettlementForm
        v-if="paymentOpen && entry.can_record_payment" :invoice-id="invoiceId" :version="version"
        :document-date="documentDate" :budget-start-date="budgetStartDate"
        :currency="currency" :maximum="entry.balance.outstanding" payment closable @saved="changed" @close="paymentOpen = false" />
    </template>
  </section>
</template>

<script setup lang="ts">
import type { InvoiceCorrections } from '~/types/invoiceCorrection';
import { creditStatus, invoiceDate, invoiceMoney } from '~/utils/invoiceDisplay';
const props = defineProps<{ invoiceId: string; version: number; currency: string; outgoing: boolean; documentDate?: string; budgetStartDate?: string; hasDiscount?: boolean }>();
const emit = defineEmits<{ changed: [] }>();
const eventLabel = { payment: 'Zahlung', refund: 'Rückzahlung', offset: 'Verrechnung', discount: 'Skonto', goodwill: 'Restverzicht', return:'Zahlungsrückgabe', undo_skonto:'Skonto zurückgenommen' };
const entry = ref<InvoiceCorrections | null>(null), error = ref('');
const paymentOpen = ref(false);
const visible = computed(() => entry.value && (entry.value.can_create_credit || entry.value.can_record_payment ||
  entry.value.balance.tracked || entry.value.balance.correction_pending));
const base = computed(() => `/api/v1/invoice-corrections/invoice/${props.invoiceId}`);
const money = (value: string | number) => invoiceMoney(value, props.currency);
async function load() {
  error.value = '';
  try { entry.value = await $fetch<InvoiceCorrections>(base.value); }
  catch { error.value = 'Korrekturen und Zahlungen konnten nicht geladen werden.'; }
}
function changed() { paymentOpen.value = false; emit('changed'); }
watch(() => [props.invoiceId, props.version], load, { immediate: true });
</script>

<style scoped>
.correction-panel { padding:18px; border:1px solid var(--line); border-radius:12px; background:var(--surface); }
.heading,.actions,.credits li { display:flex; flex-wrap:wrap; align-items:center; gap:8px 14px; }
.heading,.credits li { justify-content:space-between; }
.heading h2 { font-size:1.05rem; }
.balance { display:grid; gap:5px; background:var(--surface-subtle); padding:12px; border-radius:8px; margin:12px 0; }
.balance > div { display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px 12px; }
.balance dt,.subtle { color:var(--muted); font-size:.85rem; }
.result { padding-top:7px; border-top:1px solid var(--line); }
.result dd { font-weight:690; font-variant-numeric:tabular-nums; }
.credits li { padding:10px 0; border-top:1px solid var(--line); }
.payment-evidence { margin:10px 0; overflow-wrap:anywhere; }
.payment-evidence summary { margin-bottom:8px; }
.actions { margin-top:10px; }
</style>
