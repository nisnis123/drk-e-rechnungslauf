<script setup lang="ts">
import { formatCurrency, type Budget } from '~/services/budgetService';
import { documentError } from '~/services/outgoingDocument';
import { invoiceDate, invoiceMoney, invoiceTimestamp } from '~/utils/invoiceDisplay';
import { canReverseJournalEntry, journalInvoiceLink, journalStatus, type BudgetJournal, type BudgetJournalItem } from '~/utils/budgetJournal';
import type { BudgetDetailFigures } from '~/utils/budgetCharts';
const boardName = useBoardName();

type Kind = 'expense' | 'income';
type Booking = BudgetJournalItem;
interface JournalYears {
  current_year: number;
  years: number[];
  linked_budgets: Record<number, number>;
}

const api = useApi(), route = useRoute(), router = useRouter();
const budgetId = computed(() => Number(route.query.budget) || null);
const budget = ref<Budget | null>(null);
const options = ref<JournalYears | null>(null);
const year = ref<number>(new Date().getFullYear());
const resolving = ref(false);
const budgetQuery = computed(() => ({ page_size: 25, fiscal_year: year.value }));
const missingTransfer = computed(() => !budgetId.value && options.value && Object.keys(options.value.linked_budgets).length > 0);
const past = computed(() => options.value && year.value < options.value.current_year);
const journal = ref<BudgetJournal | null>(null), loading = ref(false), busy = ref(false), error = ref(''), success = ref('');
// Provisional budgets also require board approval, but have not hit a spending limit.
const spendingLock = computed(() => budget.value?.monitoring?.state === 'red' ? budget.value.monitoring : null);
const selectionHint = computed(() => {
  if (missingTransfer.value) return {
    icon: 'info', title: `Keine eindeutige Übernahme für ${year.value}`,
    text: 'Wählen Sie ein anderes Budget oder wechseln Sie zurück zum bisherigen Geschäftsjahr.',
  };
  if (past.value) return {
    icon: 'calendar', title: `Buchungen aus ${year.value}`,
    text: 'Dieses Geschäftsjahr ist schreibgeschützt. Über die Jahresauswahl können Sie übernommene Budgets vergleichen.',
  };
  if (journal.value?.is_archived) return {
    icon: 'archive', title: 'Archiviertes Budget',
    text: 'Sie können die bisherigen Buchungen einsehen. Für neue Buchungen muss die Kasse das Budget reaktivieren.',
  };
  const status = budget.value?.plan_status ?? budget.value?.monitoring?.state;
  if (status === 'provisional') return {
    icon: 'clock', title: 'Vorläufige Haushaltsführung',
    text: 'Ausgangsrechnungen sind möglich. ' + boardName.value + ' muss jede Eingangsrechnung freigeben. Manuelle Buchungen sind erst nach der Budgetfreigabe durch die Kasse möglich.',
  };
  if (status === 'carried') return {
    icon: 'clock', title: 'Aus dem Vorjahr übernommen',
    text: 'Laufende Vorgänge können abgeschlossen werden. Erst wenn die Kasse das Budget freigibt, sind neue Vorgänge und manuelle Buchungen möglich.',
  };
  if (budget.value?.is_active === false) return {
    icon: 'calendar', title: 'Außerhalb des Budgetzeitraums',
    text: 'Manuelle Buchungen sind nur während der Laufzeit des Budgets möglich.',
  };
  if (journal.value && !journal.value.can_book) return {
    icon: 'info', title: 'Lesezugriff',
    text: 'Sie können alle Buchungen einsehen. Buchungen erfassen und stornieren können die Kasse und die Budgetverantwortlichen.',
  };
  return {
    icon: 'info', title: 'Rechnungen und weitere Zahlungen',
    text: 'Eingangs- und Ausgangsrechnungen erscheinen automatisch. Ergänzen Sie hier nur bereits erfolgte Zahlungen ohne Rechnung, etwa Lastschriften oder Mitgliedsbeiträge.',
  };
});
const chartFigures = computed<BudgetDetailFigures | null>(() => budget.value && journal.value ? {
  budget: Number(budget.value.total_amount), remaining: Number(budget.value.remaining_amount),
  incomeTarget: budget.value.outgoing_target == null ? null : Number(budget.value.outgoing_target),
  paidIncome: journal.value.paid_income_total, openIncome: journal.value.open_income_total,
  paidExpense: journal.value.paid_expense_total, openExpense: journal.value.open_expense_total,
} : null);
const page = ref(1), search = ref(''), kindFilter = ref(''), sourceFilter = ref(''), formOpen = ref(false), reversal = ref<Booking | null>(null), reversalReason = ref('');
let sequence = 0, timer: ReturnType<typeof setTimeout> | undefined;
let requestId = '', reversalRequestId = '';
const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
const emptyForm = (kind: Kind = 'expense') => ({ kind, amount: '', booking_date: today(), payment_method: kind === 'expense' ? 'direct_debit' : 'transfer', description: '', counterparty: '', reference: '', authorization_reference: '', confirmed: false });
const form = ref(emptyForm());
const formHeading = ref<HTMLElement | null>(null);
async function focusForm() { await nextTick(); formHeading.value?.focus(); formHeading.value?.scrollIntoView({ block: 'center' }); }
const methods: Record<string, string> = { transfer: 'Überweisung', direct_debit: 'Lastschrift', cash: 'Barzahlung', other: 'Sonstiges' };
const methodLabel = (kind: Kind, key: string) => kind === 'income' && key === 'direct_debit' ? 'Lastschrifteinzug' : methods[key];
const pages = computed(() => Math.max(1, Math.ceil((journal.value?.total || 0) / 25)));
const exceedsBudget = computed(() => form.value.kind === 'expense' && Number(form.value.amount) > Number(budget.value?.remaining_amount || 0));
async function load() {
  if (resolving.value || !options.value) return;
  const run = ++sequence;
  error.value = '';
  if (!budgetId.value) { journal.value = null; budget.value = null; loading.value = false; return; }
  loading.value = true;
  try {
    const query = new URLSearchParams({ page: String(page.value), search: search.value });
    if (kindFilter.value) query.set('kind', kindFilter.value);
    if (sourceFilter.value) query.set('source', sourceFilter.value);
    const [details, entries] = await Promise.all([
      api.get<Budget>(`/api/v1/budgets/${budgetId.value}`),
      api.get<BudgetJournal>(`/api/v1/budgets/${budgetId.value}/journal?${query}`),
    ]);
    if (run === sequence) { budget.value = details; journal.value = entries; }
  } catch (e) { if (run === sequence) { error.value = documentError(e); journal.value = null; } }
  finally { if (run === sequence) loading.value = false; }
}
function openForm(kind: Kind) {
  requestId = crypto.randomUUID(); form.value = emptyForm(kind); formOpen.value = true;
  reversal.value = null; error.value = ''; success.value = ''; void focusForm();
}
async function save() {
  if (!budgetId.value || busy.value) return;
  busy.value = true; error.value = ''; success.value = '';
  try {
    const entry = await api.post<Pick<Booking, 'id' | 'kind'>>(`/api/v1/budgets/${budgetId.value}/bookings`, { ...form.value, request_id: requestId });
    formOpen.value = false; page.value = 1; search.value = ''; kindFilter.value = ''; sourceFilter.value = '';
    success.value = `${entry.kind === 'income' ? 'Einnahme' : 'Ausgabe'} als Buchung #${entry.id} gespeichert.`;
    await load();
  } catch (e) { error.value = documentError(e); }
  finally { busy.value = false; }
}
function startReversal(entry: Booking) {
  if (!canReverseJournalEntry(entry)) return;
  reversal.value = entry; reversalReason.value = ''; reversalRequestId = crypto.randomUUID(); error.value = ''; success.value = ''; formOpen.value = false; void focusForm();
}
async function reverse() {
  if (!reversal.value || !canReverseJournalEntry(reversal.value) || busy.value) return;
  busy.value = true; error.value = ''; success.value = '';
  try {
    const entry = await api.post<Pick<Booking, 'id'>>(`/api/v1/budgets/${budgetId.value}/bookings/${reversal.value.id}/reverse`, { reason: reversalReason.value, request_id: reversalRequestId });
    reversal.value = null; page.value = 1;
    success.value = `Storno #${entry.id} gespeichert. Der Betrag wurde im Budget ausgeglichen.`;
    await load();
  } catch (e) { error.value = documentError(e); }
  finally { busy.value = false; }
}
function navigate(id: number | null, fiscalYear: number) {
  // A budget ID already identifies a year. Preserve the year alone for empty selections.
  return router.replace({ query: { ...route.query, budget: id || undefined, year: id ? undefined : fiscalYear }, hash: route.hash });
}
function changeYear(value: number) {
  if (busy.value || resolving.value || value === year.value) return;
  return navigate(options.value?.linked_budgets[value] ?? null, value);
}
function chooseBudget(value: number | null) {
  if (busy.value || resolving.value) return;
  if (!value && options.value) options.value.linked_budgets = {};
  if (value !== budgetId.value) return navigate(value, year.value);
}

async function resolveSelection() {
  const run = ++sequence;
  resolving.value = true;
  clearTimeout(timer);
  page.value = 1; search.value = ''; kindFilter.value = ''; sourceFilter.value = '';
  formOpen.value = false; reversal.value = null; success.value = ''; error.value = '';
  journal.value = null; budget.value = null; loading.value = false;
  const id = budgetId.value;
  try {
    let data = options.value;
    if (!data || (id && !Object.values(data.linked_budgets).includes(id))) {
      data = await api.get<JournalYears>('/api/v1/budgets/journal-years' + (id ? `?budget_id=${id}` : ''));
      if (run !== sequence) return;
      options.value = data;
    }
    const selected = id ? data.years.find(y => data.linked_budgets[y] === id) : Number(route.query.year);
    year.value = selected && data.years.includes(selected) ? selected : data.current_year;
  } catch (e) {
    if (run === sequence) { options.value = null; error.value = documentError(e); }
    return;
  } finally {
    if (run === sequence) resolving.value = false;
  }
  await load();
}
watch([budgetId, () => route.query.year], resolveSelection, { immediate: true });
function applyFilters() {
  if (page.value === 1) void load();
  else page.value = 1;
}
watch(search, () => {
  clearTimeout(timer);
  if (!resolving.value) timer = setTimeout(applyFilters, 250);
}, { flush: 'sync' });
watch([kindFilter, sourceFilter], applyFilters, { flush: 'sync' });
watch(page, () => { void load(); }, { flush: 'sync' });
onBeforeUnmount(() => { clearTimeout(timer); sequence++; });
</script>

<template>
  <div class="workspace-page bookings-page">
    <WorkspacePageHeader compact-topic>
      <p class="page-eyebrow">Finanzen im Verein</p>
      <div class="journal-title-row">
        <h1 class="page-title">Buchungsübersicht</h1>
        <BudgetYearPicker
          :model-value="year" :years="options?.years ?? [year]" :disabled="busy || resolving || !options"
          @update:model-value="changeYear" />
        <span v-if="past" class="subtle">Schreibgeschützt</span>
      </div>
      <template #description><p class="page-description">Alle Rechnungen und weiteren Buchungen des ausgewählten Budgets.</p></template>
    </WorkspacePageHeader>
    <section class="surface-card budget-selection" aria-label="Budget auswählen">
      <fieldset :disabled="busy || resolving || !options">
        <AutocompleteChoice
          :key="year" :model-value="budgetId" label="Budget auswählen" endpoint="/api/v1/budgets/"
          resolve-url="/api/v1/budgets" :query="budgetQuery" kind="budget" placeholder="Budgetname, B-Nummer oder Organisation …" @update:model-value="chooseBudget">
          <template #option="{ item }">
            <span class="budget-option">
              <span>{{ item.name }}</span>
              <small><template v-if="item.org_unit_name">{{ item.org_unit_name }} · </template>B{{ item.id }}{{ item.is_archived ? ' · Archiviert' : '' }}</small>
            </span>
          </template>
        </AutocompleteChoice>
      </fieldset>
      <div class="selection-hint" role="status" :aria-busy="loading || resolving">
        <AppIcon :name="selectionHint.icon" />
        <strong>{{ selectionHint.title }}</strong>
        <p>{{ selectionHint.text }}</p>
      </div>
    </section>
    <BudgetLockNotice v-if="budget && spendingLock" :name="budget.name" :value="spendingLock" />
    <p v-if="success" role="status" class="notice success">{{ success }}</p>
    <p v-if="error" role="alert" class="notice error">
      {{ error }}
      <button v-if="!formOpen && !reversal" type="button" class="secondary-button" @click="resolveSelection">Erneut laden</button>
      <NuxtLink v-if="!options && budgetId" to="/budget/buchungen">Anderes Budget auswählen</NuxtLink>
    </p>
    <p v-if="loading || resolving" role="status" class="subtle">Buchungen werden geladen …</p>
    <template v-if="journal && budget">
      <p v-if="budget.retention_purged_at" class="notice">Das Buchungsjournal wurde nach Ablauf der Aufbewahrungsfrist gelöscht. Die historischen Budgetsalden bleiben erhalten; dieses Budget kann nicht reaktiviert oder erneut bebucht werden.</p>
      <BudgetCashflowChart v-else-if="chartFigures" :name="budget.name" :figures="chartFigures" />
      <p v-if="journal.unconverted_invoice_count" class="notice">{{ journal.unconverted_invoice_count }} Rechnung(en) in Fremdwährung werden im Journal mit ihrer Originalwährung angezeigt. Sie sind mangels Umrechnung nicht in den EUR-Zahlungssummen enthalten.</p>
      <div v-if="journal.can_book && !journal.is_archived && !formOpen && !reversal" class="booking-actions">
        <button class="primary-button" type="button" @click="openForm('expense')">Ausgabe buchen</button>
        <button class="secondary-button" type="button" @click="openForm('income')">Einnahme buchen</button>
      </div>
      <form v-if="formOpen && journal.can_book" class="surface-card booking-form" @submit.prevent="save">
        <h2 ref="formHeading" tabindex="-1">{{ form.kind === 'expense' ? 'Ausgabe' : 'Einnahme' }} für {{ budget.name }} buchen</h2>
        <p class="subtle">Alle mit * markierten Angaben sind erforderlich. Gespeicherte Buchungen werden bei Fehlern storniert und neu erfasst.</p>
        <fieldset :disabled="busy" class="form-grid">
          <label class="form-field">Betrag in EUR *<input v-model="form.amount" type="number" min="0.01" max="999999999999.99" step="0.01" inputmode="decimal" required></label>
          <label class="form-field">Zahlungsdatum *<input v-model="form.booking_date" type="date" required :min="budget.start_date?.slice(0, 10)" :max="budget.end_date && budget.end_date.slice(0, 10) < today() ? budget.end_date.slice(0, 10) : today()"></label>
          <label class="form-field">Zahlungsart *<select v-model="form.payment_method" required><option v-for="(_, key) in methods" :key="key" :value="key">{{ methodLabel(form.kind, key) }}</option></select></label>
          <label class="form-field">{{ form.kind === 'expense' ? 'Zahlungsempfänger' : 'Zahlung von' }} *<input v-model="form.counterparty" required minlength="2" maxlength="200" :placeholder="form.kind === 'expense' ? 'z. B. Telefonanbieter' : 'z. B. DRK-Kreisverband'"></label>
          <label class="form-field wide">Verwendungszweck *<textarea v-model="form.description" required minlength="3" maxlength="2000" rows="2" :placeholder="form.kind === 'expense' ? 'z. B. Telefonkosten Oktober' : 'z. B. Mitgliedsbeiträge 2026'" /></label>
          <label class="form-field wide">Beleg- oder Kontoauszugsreferenz *<input v-model="form.reference" required minlength="2" maxlength="200" placeholder="z. B. Kontoauszug 10/2026, Zeile 12"><small>Damit die Zahlung später eindeutig nachvollzogen werden kann.</small></label>
          <label v-if="form.kind === 'expense'" class="form-field wide">Bestehende Freigabe / Buchungsgrundlage *<textarea v-model="form.authorization_reference" required minlength="5" maxlength="1000" rows="2" placeholder="z. B. genehmigter Telefonvertrag vom …, Freigabe durch …" /><small>Neue Rechnungen mit noch ausstehender Genehmigung bitte über den Rechnungseingang erfassen.</small></label>
          <p v-if="exceedsBudget" role="status" class="notice wide">Diese Ausgabe überschreitet das verfügbare Budget. Die bereits erfolgte Zahlung wird trotzdem vollständig erfasst und die Überschreitung in der Budgetübersicht angezeigt.</p>
          <p v-if="spendingLock && form.kind === 'expense'" class="notice wide" role="status">Budget gesperrt. Dokumentieren Sie die Freigabe durch {{ boardName }} in der Buchungsgrundlage. Die Erfassung einer bereits erfolgten Zahlung erteilt keine neue Freigabe.</p>
          <label class="confirmation wide"><input v-model="form.confirmed" type="checkbox" required><span>Die Zahlung ist bereits erfolgt und noch nicht über eine Rechnung oder andere Buchung erfasst. <template v-if="form.kind === 'expense'">Die oben genannte Freigabe bzw. Buchungsgrundlage liegt vor.</template></span></label>
          <div class="booking-actions wide"><button class="primary-button" type="submit">{{ busy ? 'Wird gespeichert …' : 'Verbindlich buchen' }}</button><button type="button" class="secondary-button" @click="formOpen = false">Abbrechen</button></div>
        </fieldset>
      </form>
      <form v-if="reversal && journal.can_book" class="surface-card booking-form" @submit.prevent="reverse">
        <h2 ref="formHeading" tabindex="-1">Buchung #{{ reversal.id }} stornieren</h2>
        <p>{{ reversal.description }} · {{ formatCurrency(reversal.amount) }} · {{ invoiceDate(reversal.booking_date) }}</p>
        <p class="subtle">Die ursprüngliche Buchung bleibt sichtbar. Eine Gegenbuchung gleicht ihren Betrag im ursprünglichen Budget aus. Bei einer falschen Budgetzuordnung anschließend im richtigen Budget neu buchen.</p>
        <fieldset :disabled="busy"><label class="form-field">Grund für das Storno *<textarea v-model="reversalReason" required minlength="5" maxlength="1000" rows="3" /></label>
          <div class="booking-actions"><button class="primary-button" type="submit">{{ busy ? 'Wird storniert …' : 'Storno bestätigen' }}</button><button type="button" class="secondary-button" @click="reversal = null">Abbrechen</button></div>
        </fieldset>
      </form>
      <section class="surface-card journal" aria-labelledby="journal-title">
        <div class="journal-heading"><div><h2 id="journal-title">Buchungsjournal · {{ budget.name }}</h2><p class="subtle">Rechnungen, weitere Buchungen und Stornos · neueste Beleg- bzw. Zahlungsdaten zuerst. Ohne Rechnungsdatum gilt das Erfassungsdatum.</p></div><span>{{ journal.total }} {{ journal.total === 1 ? 'Eintrag' : 'Einträge' }}</span></div>
        <div class="journal-filters">
          <label class="form-field">Journal durchsuchen<SearchInput v-model="search" placeholder="Beschreibung, Rechnungsnummer oder Gegenpartei …" :options="journal.items.flatMap(item => [item.description, item.counterparty, item.reference])" /></label>
          <label class="form-field">Buchungsart<select v-model="kindFilter"><option value="">Alle Buchungen</option><option value="expense">Ausgaben</option><option value="income">Einnahmen</option></select></label>
          <label class="form-field">Quelle<select v-model="sourceFilter"><option value="">Alle Quellen</option><option value="invoice">Rechnungen</option><option value="refund">Rückzahlungen aus Stornos</option><option value="manual">Weitere Buchungen</option></select></label>
        </div>
        <p v-if="!journal.items.length" class="empty">{{ search || kindFilter || sourceFilter ? 'Keine Buchungen für diese Suche gefunden.' : 'Für dieses Budget gibt es noch keine Rechnungen oder Buchungen.' }}</p>
        <div v-else class="journal-table">
          <table><thead><tr><th>Buchung</th><th>Zahlung / Beleg</th><th>Betrag</th><th>Nachvollziehbarkeit</th></tr></thead><tbody>
            <tr v-for="entry in journal.items" :key="`${entry.source}-${entry.id}`">
              <td>
                <span class="booking-kind">{{ entry.is_supplier_credit ? (entry.kind === 'expense' ? 'Gutschrift · Ausgabenminderung' : 'Lieferantengutschrift') : entry.source === 'refund' ? 'Bestätigte Rückzahlung' : entry.source === 'invoice' ? (entry.kind === 'expense' ? 'Eingangsrechnung' : 'Ausgangsrechnung') : entry.reversal_of_id ? 'Storno' : 'Weitere Buchung' }} #{{ entry.id }}</span>
                <strong>{{ entry.description || 'Ohne Beschreibung' }}</strong>
                <small>{{ entry.is_supplier_credit ? 'Buchung / Beleg' : entry.source === 'invoice' ? 'Rechnungsdatum' : 'Zahlungsdatum' }}: {{ invoiceDate(entry.booking_date) }}</small>
                <small v-if="entry.payment_method">{{ methodLabel(entry.kind, entry.payment_method) }}</small>
                <span v-if="entry.reversed_by_id" class="status-label">Storniert durch #{{ entry.reversed_by_id }}</span>
                <span v-if="entry.reversal_of_id" class="status-label">Gegenbuchung zu #{{ entry.reversal_of_id }}</span>
              </td>
              <td><strong>{{ entry.counterparty }}</strong><NuxtLink v-if="journalInvoiceLink(entry)" :to="journalInvoiceLink(entry)!" class="invoice-link">{{ entry.is_supplier_credit ? 'Gutschrift' : 'Rechnung' }} {{ entry.reference || `#${entry.id}` }} öffnen</NuxtLink><small v-else>Beleg: {{ entry.reference }}</small><small v-if="entry.authorization_reference">Grundlage: {{ entry.authorization_reference }}</small><small v-if="entry.due_date && entry.payment_state === 'open'">Fällig: {{ invoiceDate(entry.due_date) }}</small></td>
              <td class="amount" :class="entry.kind">
                <small>{{ entry.kind === 'expense' ? entry.is_supplier_credit ? 'Ausgabenminderung' : 'Ausgabe' : 'Einnahme' }}</small>
                {{ entry.reversal_of_id ? '−' : '' }}{{ invoiceMoney(entry.amount, entry.currency) }}
                <small v-if="entry.income_reduction">Einnahmenminderung · −{{ invoiceMoney(entry.income_reduction, entry.currency) }}</small>
                <small v-if="entry.income_refunded">Zurückgezahlt · {{ invoiceMoney(entry.income_refunded, entry.currency) }}</small>
                <small v-if="entry.income_received && entry.income_received !== entry.amount">{{ entry.income_refunded ? 'Eingegangen nach Rückzahlungen' : 'Eingegangen' }} · {{ invoiceMoney(entry.income_received, entry.currency) }}</small>
                <small v-if="entry.income_outstanding && entry.income_outstanding !== entry.amount">Noch offen · {{ invoiceMoney(entry.income_outstanding, entry.currency) }}</small>
                <span class="status-label payment-state" :class="entry.payment_state">{{ journalStatus(entry) }}</span><small v-if="entry.is_archived">Archiviert</small>
              </td>
              <td><small>Erfasst von {{ entry.actor_name }}<br>{{ invoiceTimestamp(entry.created_at) }}</small><p v-if="entry.reversal_reason">Stornogrund: {{ entry.reversal_reason }}</p><button v-if="journal.can_book && canReverseJournalEntry(entry)" type="button" class="secondary-button" :disabled="busy" :aria-label="`Buchung ${entry.id} stornieren`" @click="startReversal(entry)">Stornieren</button></td>
            </tr>
          </tbody></table>
        </div>
        <nav v-if="pages > 1" class="pagination" aria-label="Seiten im Buchungsjournal"><button class="secondary-button" :disabled="page <= 1 || loading" @click="page--">Zurück</button><span>Seite {{ page }} von {{ pages }}</span><button class="secondary-button" :disabled="page >= pages || loading" @click="page++">Weiter</button></nav>
      </section>
    </template>
  </div>
</template>

<style scoped>
.journal-title-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.budget-selection{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);align-items:center;gap:24px;padding:24px;container-type:inline-size}
.budget-option{display:flex;flex-wrap:wrap;gap:3px 10px;align-items:baseline}
.budget-option small{font-size:13px}
.selection-hint{display:grid;grid-template-columns:auto 1fr;align-items:start;gap:4px 12px;padding-left:24px;border-left:1px solid var(--line);font-size:14px;line-height:1.55}
.selection-hint svg{grid-row:span 2;width:32px;height:32px;padding:6px;border-radius:50%;background:var(--surface-subtle);color:var(--muted)}
.selection-hint strong{font-weight:600}
.selection-hint p{max-width:76ch;color:var(--muted);margin:0;text-wrap:pretty}
@container(max-width:790px){
  .budget-selection fieldset,.selection-hint{grid-column:1/-1}
  .selection-hint{padding:16px 0 0;border-left:0;border-top:1px solid var(--line)}
}
@container(max-width:480px){
  .selection-hint{align-items:center;gap:8px}
  .selection-hint svg{grid-row:auto;width:24px;height:24px;padding:3px}
  .selection-hint p{grid-column:1/-1}
}
.bookings-page{display:grid;gap:20px;min-width:0}.page-heading{margin-bottom:0;gap:20px}fieldset{min-width:0;border:0;padding:0;margin:0}.subtle,small{color:var(--muted);font-size:14px}.booking-actions{display:flex;gap:12px;flex-wrap:wrap}.booking-form{padding:26px;display:grid;gap:18px}.booking-form h2,.journal h2{font-size:22px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.wide{grid-column:1/-1}.form-field{display:grid;gap:7px;align-content:start}.form-field input,.form-field select,.form-field textarea,.journal-filters :deep(input){width:100%;min-width:0;min-height:44px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--text);font:inherit;font-size:16px}.confirmation{display:flex;gap:12px;align-items:flex-start;font-size:14px;line-height:1.6}.confirmation input{width:20px;height:20px;flex-shrink:0;margin-top:3px}.notice{padding:16px 20px;border:1px solid var(--line);border-radius:12px;background:var(--surface-subtle);white-space:pre-line}.notice.error{border-color:#d32f2f}.notice.success{border-color:#20814d}.journal{min-width:0;overflow:hidden}.journal-heading{display:flex;gap:18px;justify-content:space-between;align-items:start;padding:24px}.journal-heading>span{white-space:nowrap;font-size:13px}.journal-filters{padding:0 24px 20px;display:grid;grid-template-columns:minmax(0,1fr) 160px 180px;align-items:end;gap:16px}.journal-table{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:14px;table-layout:fixed}th{text-align:left;background:var(--surface-subtle);font-size:12px;color:var(--muted)}td,th{padding:18px;vertical-align:top;overflow-wrap:anywhere}td{border-top:1px solid var(--line)}th:nth-child(1){width:27%}th:nth-child(2){width:28%}th:nth-child(3){width:18%}th:nth-child(4){width:27%}td strong,td small{display:block;margin-bottom:6px}.booking-kind{display:block;color:var(--muted);font-size:12px;margin-bottom:8px}.status-label{display:inline-block;font-size:12px;border:1px solid var(--line);border-radius:5px;padding:3px 7px}.amount{font-weight:700;font-size:16px}.income{color:var(--text)}.invoice-link{display:block;text-decoration:underline;text-underline-offset:3px;margin-bottom:6px}.payment-state{display:table;margin-top:8px;font-weight:500;color:var(--text)}.payment-state.open{border-style:dashed}td button{margin-top:10px}.mobile-label{display:none}.empty{padding:25px;text-align:center;color:var(--muted)}.pagination{display:flex;justify-content:center;align-items:center;flex-wrap:wrap;gap:14px;padding:20px}.booking-form fieldset>.booking-actions{margin-top:18px}
@media(max-width:900px){.budget-selection{gap:16px}.journal-table{overflow:visible}table,tbody,tr,td{display:block;width:100%}thead{display:none}tr{border-top:1px solid var(--line);padding:18px 20px}td{padding:5px 0;border:0}.mobile-label{display:inline}.journal-filters{grid-template-columns:1fr}.journal-heading{flex-direction:column}.journal-heading,.journal-filters{padding-left:20px;padding-right:20px}}
@media(max-width:540px){.form-grid{grid-template-columns:1fr}.booking-form,.budget-selection{padding:18px}.booking-actions>*{width:100%;justify-content:center}.page-heading{align-items:stretch}}
</style>
