import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import ts from 'typescript';
import { computed, effectScope, nextTick, reactive, ref, watch } from 'vue';
import { canReverseJournalEntry, journalDates, journalInvoiceLink, journalStatus } from '../utils/budgetJournal.ts';

test('invoice dates stay separate from later bookings, including archived invoices', () => {
  const invoice = { source: 'invoice', kind: 'income', is_archived: true, invoice_date: '2026-01-15', booking_date: '2026-01-24' };
  const issued = { label: 'Rechnungsdatum', date: '2026-01-15' };
  const booked = { label: 'Buchungsdatum', date: '2026-01-24' };
  assert.deepEqual(journalDates(invoice), [issued, booked]);
  assert.deepEqual(journalDates({ ...invoice, kind: 'expense' }), [issued, booked]);
  assert.deepEqual(journalDates({ ...invoice, invoice_date: null }), [{ label: 'Rechnungsdatum', date: null }, booked]);
  assert.deepEqual(journalDates({ ...invoice, booking_date: invoice.invoice_date }), [issued]);
  assert.deepEqual(journalDates({ ...invoice, booking_date: null }), [issued]);
});

test('manual payments, refunds and supplier credits retain their own date labels', () => {
  const entry = { booking_date: '2026-01-24' };
  for (const source of ['manual', 'refund']) {
    assert.deepEqual(journalDates({ ...entry, source }), [{ label: 'Zahlungsdatum', date: entry.booking_date }]);
  }
  assert.deepEqual(journalDates({ ...entry, source: 'invoice', is_supplier_credit: true }),
    [{ label: 'Buchung / Beleg', date: entry.booking_date }]);
});

test('journal links open the correct invoice detail and never link manual IDs as invoices', () => {
  assert.equal(journalInvoiceLink({ source: 'invoice', kind: 'income', id: 7 }), '/rechnungen/RechnungsDetails?id=7');
  assert.equal(journalInvoiceLink({ source: 'invoice', kind: 'expense', id: 7 }), '/rechnungen/RechnungseingangEinzelansicht?id=7');
  assert.equal(journalInvoiceLink({ source: 'manual', kind: 'income', id: 7 }), null);
});

test('only unreversed manual entries can be reversed; invoices with matching IDs are protected', () => {
  const manual = { source: 'manual', id: 7, reversal_of_id: null, reversed_by_id: null, payment_state: 'paid' };
  assert.equal(canReverseJournalEntry(manual), true);
  assert.equal(canReverseJournalEntry({ ...manual, source: 'invoice' }), false);
  assert.equal(canReverseJournalEntry({ ...manual, reversal_of_id: 4 }), false);
  assert.equal(canReverseJournalEntry({ ...manual, reversed_by_id: 8 }), false);
  assert.equal(journalStatus({ ...manual, reversed_by_id: 8 }), 'Storniert');
  assert.equal(journalStatus({ ...manual, payment_state: 'open' }), 'Offen');
  assert.equal(journalStatus({ ...manual, payment_state: 'draft' }), 'In Vorbereitung');
  assert.equal(journalStatus({ ...manual, payment_state: 'unknown' }), 'Zahlungsstatus unbekannt');
});

const require = createRequire(import.meta.url);
const { descriptor } = parse(readFileSync(new URL('../pages/budget/buchungen.vue', import.meta.url), 'utf8'));
const source = compileScript(descriptor, { id: 'budget-journal-test' }).content;
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const flush = () => new Promise(resolve => setImmediate(resolve));

function pageHarness(query = { budget: '1' }, loadYears) {
  const route = reactive({ query });
  const router = { replace: async ({ query }) => { route.query = query; } };
  const calls = [];
  const cleanup = [];
  const api = { get: async url => {
    calls.push(url);
    if (url.startsWith('/api/v1/budgets/journal-years')) {
      if (loadYears) return loadYears(url);
      return { current_year: 2027, years: [2028, 2027, 2026], linked_budgets: url.includes('budget_id=') ? { 2026: 1, 2027: 2 } : {} };
    }
    const id = Number(url.match(/budgets\/(\d+)/)[1]);
    return url.includes('/journal')
      ? { items: [], total: id, page: 1, page_size: 25, can_book: true, is_archived: false,
          paid_income_total: 100, open_income_total: 876, paid_expense_total: 10, open_expense_total: 20 }
      : { id, name: `Budget ${id}`, remaining_amount: 100, total_amount: 100, outgoing_target: id === 1 ? 1000 : null };
  } };
  const exports = {};
  const resolve = specifier => {
    if (specifier === '~/services/budgetService') return { formatCurrency: value => `${value} EUR` };
    if (specifier === '~/services/outgoingDocument') return { documentError: error => String(error) };
    if (specifier.startsWith('~/utils/')) return require(`../utils/${specifier.slice('~/utils/'.length)}.ts`);
    return require(specifier);
  };
  new Function('require', 'exports', 'ref', 'computed', 'watch', 'nextTick', 'useApi', 'useRoute', 'useRouter', 'onBeforeUnmount', 'useBoardName', compiled)(
    resolve, exports, ref, computed, watch, nextTick, () => api, () => route, () => router, callback => cleanup.push(callback), () => ref('Ausschuss'));
  const scope = effectScope();
  const state = scope.run(() => exports.default.setup({}, { expose() {} }));
  return { route, calls, state, stop() { cleanup.forEach(callback => callback()); scope.stop(); } };
}

test('a provisional budget explains board approval without the spending lock or general access warning', async () => {
  const harness = pageHarness({ budget: '2' });
  const { state } = harness;
  try {
    await flush();
    state.journal.value.can_book = false;
    state.budget.value.plan_status = 'provisional';
    state.budget.value.monitoring = { state: 'provisional', locked: true, used_amount: 0 };
    assert.equal(state.spendingLock.value, null);
    assert.equal(state.selectionHint.value.title, 'Vorläufige Haushaltsführung');
    assert.match(state.selectionHint.value.text, /Ausschuss muss jede Eingangsrechnung freigeben/);
    assert.match(state.selectionHint.value.text, /Manuelle Buchungen .* Budgetfreigabe/);
    state.budget.value.plan_status = 'carried';
    state.budget.value.monitoring = { state: 'carried', locked: false };
    assert.match(state.selectionHint.value.title, /Vorjahr/);
    assert.equal(state.spendingLock.value, null);
    state.budget.value.plan_status = 'released';
    state.budget.value.monitoring = { state: 'red', locked: true, used_amount: 200 };
    assert.equal(state.spendingLock.value.state, 'red');
    assert.equal(state.selectionHint.value.title, 'Lesezugriff');
    state.journal.value.can_book = true;
    assert.match(state.selectionHint.value.text, /Eingangs- und Ausgangsrechnungen/);
    state.budget.value.monitoring = { state: 'green', locked: false };
    assert.equal(state.spendingLock.value, null);
  } finally { harness.stop(); }
});

test('journal search uses the server year and follows renamed transfers, including a gap', async () => {
  const harness = pageHarness({});
  const { state, route } = harness;
  try {
    await flush();
    assert.deepEqual(state.budgetQuery.value, { page_size: 25, fiscal_year: 2027 });
    assert.equal(state.budgetId.value, null);
    await state.chooseBudget(2);
    await flush();
    assert.equal(state.budget.value.name, 'Budget 2');
    state.formOpen.value = true;
    state.search.value = 'Lastschrift';
    await state.changeYear(2026);
    await flush();
    assert.equal(state.budgetQuery.value.fiscal_year, 2026);
    assert.equal(Number(route.query.budget), 1);
    assert.equal(state.budget.value.name, 'Budget 1');
    assert.equal(state.formOpen.value, false);
    assert.equal(state.search.value, '');
    await state.changeYear(2028);
    await flush();
    assert.equal(state.budgetQuery.value.fiscal_year, 2028);
    assert.equal(state.budget.value, null);
    assert.equal(state.journal.value, null);
    assert.equal(state.chartFigures.value, null);
    assert.equal(state.missingTransfer.value, true);
    assert.match(state.selectionHint.value.title, /Übernahme für 2028/);
    await state.changeYear(2027);
    await flush();
    assert.equal(state.budget.value.id, 2);
    await state.chooseBudget(null);
    await flush();
    assert.equal(Number(route.query.year), 2027);
    assert.equal(state.missingTransfer.value, false);
    await state.changeYear(2026);
    await flush();
    assert.equal(state.budgetId.value, null);
    assert.equal(state.budgetQuery.value.fiscal_year, 2026);
  } finally { harness.stop(); }
});

test('direct year links work without a budget, and a linked ID takes precedence over a stale year', async () => {
  const harness = pageHarness({ year: '2028' });
  try {
    await flush();
    assert.equal(harness.state.year.value, 2028);
    harness.route.query.budget = '1';
    await flush();
    assert.equal(harness.state.year.value, 2026);
    assert.equal(harness.state.budget.value.id, 1);
  } finally { harness.stop(); }
});

test('late year data never replaces a newer journal selection', async () => {
  let finish;
  const harness = pageHarness({ budget: '1' }, url => url.endsWith('=1')
    ? new Promise(resolve => { finish = resolve; })
    : { current_year: 2027, years: [2027], linked_budgets: { 2027: 2 } });
  try {
    harness.route.query.budget = '2';
    await flush();
    finish({ current_year: 2027, years: [2026, 2027], linked_budgets: { 2026: 1 } });
    await flush();
    assert.equal(harness.state.year.value, 2027);
    assert.equal(harness.state.budget.value.id, 2);
    assert.equal(harness.state.resolving.value, false);
  } finally { harness.stop(); }
});

test('budget deep links load the complete journal and route changes reset restrictive filters', async () => {
  const harness = pageHarness();
  try {
    await flush();
    assert.ok(harness.calls.includes('/api/v1/budgets/1/journal?page=1&search='));
    assert.equal(harness.state.budget.value.id, 1);
    assert.equal(harness.state.year.value, 2026);
    assert.equal(harness.state.past.value, true);
    assert.match(harness.state.selectionHint.value.text, /schreibgeschützt/);
    assert.equal(harness.state.journal.value.total, 1);
    assert.deepEqual(harness.state.chartFigures.value, {
      budget: 100, remaining: 100, incomeTarget: 1000,
      paidIncome: 100, openIncome: 876, paidExpense: 10, openExpense: 20,
    });
    harness.state.sourceFilter.value = 'manual';
    harness.state.kindFilter.value = 'expense';
    harness.state.page.value = 3;
    await flush();
    harness.route.query.budget = '2';
    await flush();
    assert.equal(harness.state.budget.value.id, 2);
    assert.equal(harness.state.year.value, 2027);
    assert.equal(harness.calls.filter(url => url.includes('/2/journal?')).length, 1);
    assert.equal(harness.state.sourceFilter.value, '');
    assert.equal(harness.state.kindFilter.value, '');
    assert.equal(harness.state.page.value, 1);
    assert.equal(harness.state.journal.value.total, 2);
    assert.equal(harness.state.chartFigures.value.incomeTarget, null);
    assert.ok(harness.calls.includes('/api/v1/budgets/2/journal?page=1&search='));
    harness.state.startReversal({ source: 'invoice', id: 7 });
    assert.equal(harness.state.reversal.value, null);
  } finally { harness.stop(); }
});
