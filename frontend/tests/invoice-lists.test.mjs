import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import * as vue from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as display from '../utils/invoiceDisplay.ts';
import * as paymentDates from '../utils/paymentDates.ts';

const require = createRequire(import.meta.url);
function compile(file, resolve, globals = {}, template = false) {
  const source = readFileSync(new URL(file, import.meta.url), 'utf8');
  const script = file.endsWith('.vue') ? compileScript(parse(source).descriptor, { id: file, inlineTemplate: template }).content : source;
  const compiled = ts.transpileModule(script, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {};
  new Function('require', 'exports', ...Object.keys(globals), compiled)(resolve, exports, ...Object.values(globals));
  return exports;
}
const types = compile('../components/rechnungen/typesRechnungseingang.ts', require);
const utils = compile('../components/rechnungen/utilsRechnungseingang.ts', name =>
  name === '~/utils/invoiceDisplay' ? display : require(name));

test('incoming due date keeps the regular payment date and shows available discounts through the last Berlin day', async () => {
  const deadlines = [
    { percent:'3.00', deadline:'2026-03-29' },
    { percent:'1.50', deadline:'2026-04-04' },
  ];
  const invoice = { amount:71.96, due_date:'2026-04-16T00:00:00', discount_deadlines:deadlines };
  const row = utils.mapApiToFrontend(invoice);
  assert.equal(row.faelligkeit, '16.04.2026');
  assert.deepEqual(row.skontofristen, deadlines);
  assert.equal(utils.mapApiToFrontend({ amount:100 }).skontofristen, undefined);
  const component = compile('../components/rechnungen/InvoiceDiscountDeadlines.vue',
    name => name.endsWith('invoiceDisplay') ? display : require(name), {}, true).default;
  const render = today => renderToString(vue.createSSRApp(component, { today, deadlines:row.skontofristen }));
  const early = await render('2026-03-25');
  assert.match(early, /3 % Skonto.*bis 29\.03\.2026.*1,5 % Skonto.*bis 04\.04\.2026/);
  assert.doesNotMatch(early, /Noch|morgen|heute|Abgelaufen/);
  assert.match(await render('2026-03-26'), /Noch 3 Tage/);
  assert.match(await render('2026-03-28'), /Bis morgen/);
  assert.match(await render('2026-03-29'), /Nur noch heute/);
  const later = await render('2026-03-30');
  assert.doesNotMatch(later, /29\.03|Abgelaufen/);
  assert.match(later, /1,5 % Skonto.*04\.04\.2026/);
  const expired = await render('2026-04-05');
  assert.match(expired, /04\.04\.2026.*Abgelaufen/);
  assert.doesNotMatch(expired, /29\.03/);
});

test('the incoming table renders the whole server page including a discount on row 20', async () => {
  const deadlines = compile('../components/rechnungen/InvoiceDiscountDeadlines.vue',
    name => name.endsWith('invoiceDisplay') ? display : require(name), {}, true);
  const component = compile('../components/rechnungen/RechnungseingangTabelle.vue', name => {
    if (name.endsWith('InvoiceDiscountDeadlines.vue')) return deadlines;
    if (name.endsWith('.vue')) return { __esModule:true, default:() => null };
    if (name.endsWith('paymentDates')) return { berlinDay:() => '2026-12-30' };
    if (name.endsWith('workflowService')) return { useWorkflowService:() => ({
      checkActionRequired:async () => ({}), getCurrentAction:async () => '', getWorkflowsForInvoice:async () => [],
    }) };
    return require(name);
  }, {}, true).default;
  const rechnungen = Array.from({ length:20 }, (_, i) => utils.mapApiToFrontend({
    id:String(i), invoice_number:'Beleg-' + (i + 1), amount:71.96,
    discount_deadlines:i === 19 ? [{ deadline:'2026-12-30', percent:'2.00' }] : [],
  }));
  const html = await renderToString(vue.createSSRApp(component, { rechnungen }));
  assert.match(html, /Beleg-20/);
  assert.equal((html.match(/Nur noch heute/g) || []).length, 1);
});

async function renderOutgoingRows(data, innerWidth, workflows = {}, externalFilters = []) {
  const component = compile('../components/rechnungen/RechnungsausgangTabelle.vue', name => {
    if (name === 'vue') return { ...vue, onMounted: callback => vue.onServerPrefetch(async () => {
      callback();
      await new Promise(setImmediate);
    }) };
    if (name === './utils') return { formatDate: () => '' };
    if (name.endsWith('paymentDates')) return { ...paymentDates, berlinDay: () => '2026-12-18', observeBerlinDay: () => () => {} };
    if (name.endsWith('invoiceDisplay')) return display;
    if (name.endsWith('.vue')) return { __esModule: true, default: () => null };
    if (name.endsWith('invoiceService')) return { useInvoiceService: () => ({}) };
    if (name.endsWith('budgetService')) return { useBudgetService: () => ({}) };
    if (name.endsWith('workflowService')) return { useWorkflowService: () => workflows };
    return require(name);
  }, { window: { innerWidth, addEventListener() {} } }, true).default;
  return renderToString(vue.createSSRApp(component, { data, externalFilters }));
}

test('outgoing workflow labels use the due date and preserve delivery failures on desktop and mobile', async () => {
  const data = ['2026-12-22', '2026-12-21', '2026-12-24'].map((due_date, id) => ({
    id:String(id), amount:10, is_paid:false, is_outgoing:true, due_date,
  }));
  const workflows = {
    checkActionRequired:async id => ({action:true, delivery_failures:id === '2' ? [{resolution:null}] : []}),
    getCurrentAction:async id => id === '2' ? 'Zustellung prüfen' : '1. Zahlungserinnerung senden',
    getWorkflowsForInvoice:async () => [{step_id:'SENT2CUSTOMER',completed:true}, {step_id:'REMINDER_1_SENT',completed:false}],
  };
  for (const width of [1280, 390]) {
    const html = await renderOutgoingRows(data, width, workflows);
    assert.match(html, /Zahlungseingang bestätigen.*Erste Erinnerung versenden.*Zustellung prüfen/s);
    assert.doesNotMatch(html, /1\. Zahlungserinnerung senden/);
  }
  const filtered = await renderOutgoingRows(data, 1280, workflows, [{id:'workflow', value:'Erste Erinnerung versenden'}]);
  assert.match(filtered, /Erste Erinnerung versenden/);
  assert.doesNotMatch(filtered, /Zahlungseingang bestätigen|Zustellung prüfen/);
});

test('outgoing list and filters distinguish blocked and available second reminders', async () => {
  const data = ['0','1','2'].map(id => ({id,amount:10,is_outgoing:true,is_paid:false}));
  const workflows = {
    checkActionRequired:async id => ({action:id !== '0', reminder_wait:id === '0' ? 'delivery' : null,
      delivery_failures:id === '2' ? [{resolution:null}] : []}),
    getCurrentAction:async id => id === '2' ? 'Zustellung prüfen' : '2. Erinnerung senden',
    getWorkflowsForInvoice:async () => [{step_id:'REMINDER_1_SENT',completed:true}, {step_id:'REMINDER_2_SENT',completed:false}],
  };
  for (const width of [1280,390]) {
    const html = await renderOutgoingRows(data, width, workflows);
    assert.match(html, /Zahlungseingang bestätigen.*Zweite Zahlungserinnerung versenden.*Zustellung prüfen/s);
  }
  const filtered = await renderOutgoingRows(data, 1280, workflows, [{id:'workflow',value:'Zweite Zahlungserinnerung versenden'}]);
  assert.match(filtered, /Zweite Zahlungserinnerung versenden/);
  assert.doesNotMatch(filtered, /Zahlungseingang bestätigen|Zustellung prüfen/);
});

test('outgoing rows and mobile cards show the customer once before the description', async () => {
  const customer = 'Stadtverwaltung Musterstadt';
  const description = 'Sanitätsdienst Weihnachtsmarkt';
  const data = [
    { customer_name: customer, description },
    { customer_name: '  ', description: 'Raummiete' },
    { customer_name: 'Sportverein', description: 'Sportverein: Sommerfest' },
    { customer_name: 'Musikverein', description: '' },
  ].map((row, id) => ({ ...row, id: String(id), amount: 10, is_paid: true }));
  for (const innerWidth of [1280, 390]) {
    const html = await renderOutgoingRows(data, innerWidth);
    assert.equal(html.includes('<table'), innerWidth >= 768);
    assert.ok(html.includes(`${customer}: ${description}`));
    assert.match(html, />Raummiete</);
    assert.match(html, />Sportverein: Sommerfest</);
    assert.match(html, />Musikverein</);
    assert.equal(data[0].description, description);
  }
});

test('both invoice pages request open invoices initially and reset pagination when the status changes', async () => {
  for (const outgoing of [false, true]) {
    const calls = [], mounted = [];
    const resolve = name => {
      if (name === 'vue') return { ...vue, onMounted: callback => mounted.push(callback), onBeforeUnmount() {} };
      if (name === 'vue-router') return { useRouter: () => ({ currentRoute: vue.ref({ query: {} }), push() {}, replace() {} }) };
      if (name.includes('services/invoiceService')) return { useInvoiceService: () => ({
        getInvoices: async (...args) => { calls.push(args); return { items: [], total: 0, pages: 1 }; } }) };
      if (name.includes('services/budgetService')) return { useBudgetService: () => ({ getBudgets: async () => ({ items: [] }) }) };
      if (name.endsWith('typesRechnungseingang')) return types;
      if (name.endsWith('utilsRechnungseingang')) return utils;
      if (name.endsWith('invoiceDisplay')) return display;
      if (name.endsWith('.vue')) return { default: {} };
      return require(name);
    };
    const page = compile(`../pages/rechnungen/${outgoing ? 'Rechnungsausgang' : 'Rechnungseingang'}.vue`, resolve,
      { useAccess: () => ({ access: vue.ref({ roles: ['treasurer'] }) }) }).default;
    const scope = vue.effectScope();
    try {
      const state = scope.run(() => page.setup({}, { expose() {} }));
      for (const callback of mounted) await callback();
      await vue.nextTick();
      assert.equal(state.activeTabFilter.value, 'offen');
      assert.equal(calls[0][12], 'offen');
      assert.equal(calls[0][8], outgoing);
      state.currentPage.value = 5;
      (outgoing ? state.handleTabFilter : state.handleTableFilters)('bezahlt');
      await vue.nextTick();
      assert.equal(state.currentPage.value, 1);
      assert.equal(calls.at(-1)[12], 'bezahlt');
      state.currentPage.value = 5;
      state.handleSearch('Gesuchte Rechnung');
      await new Promise(resolve => setTimeout(resolve, 300));
      assert.equal(state.currentPage.value, 1);
      assert.equal(calls.at(-1)[7], 'Gesuchte Rechnung');
      state.handleFilterApply([{ id: 'betrag', value: { from: 10, to: 200 } }]);
      await vue.nextTick();
      assert.equal(calls.at(-1)[4], 10);
      assert.equal(calls.at(-1)[5], 200);
      if (!outgoing) {
        const dialog = compile('../components/rechnungen/RechnungseingangFilterBar.vue',
          name => name.endsWith('typesRechnungseingang') ? types : require(name)).default;
        const filters = scope.run(() => dialog.setup({ showFilter: true }, { expose() {}, emit(event, value) {
          if (event === 'apply-filters') state.handleFilterApply(value);
          if (event === 'reset-filters') state.handleFilterReset();
        } }));
        for (const [kind, expected] of [['credit', true], ['invoice', false], ['', undefined]]) {
          state.currentPage.value = 5;
          filters.filterValues.value.belegart = kind;
          assert.equal(filters.invoiceQuery.value.is_supplier_credit, expected);
          filters.applyFilters();
          assert.equal(state.currentPage.value, 1);
          assert.equal(state.appliedFilters.value.length, kind ? 1 : 0);
          assert.equal(state.columnFilters.value.length, 0);
          assert.equal(state.documentKind.value, kind || 'all');
          assert.equal(calls.at(-1)[13], expected);
          assert.equal(calls.at(-1)[12], 'bezahlt');
          assert.equal(calls.at(-1)[7], 'Gesuchte Rechnung');
        }
        filters.filterValues.value.belegart = 'invoice';
        filters.applyFilters();
        filters.filterValues.value.belegart = 'credit';
        filters.cancelFilters();
        assert.equal(filters.filterValues.value.belegart, 'invoice');
        filters.resetFilters();
        assert.equal(calls.at(-1)[13], undefined);
        assert.equal(state.appliedFilters.value.length, 0);
      }
    } finally { scope.stop(); }
  }
});

test('the shared overview renders exact annual currencies and direction labels', async () => {
  const data = { year: 2026, total: 105, actions_required: 3,
    open_amounts: [{ amount: '0.30', currency: 'EUR' }],
    annual_income: [{ amount: '9999999999999999.99', currency: 'EUR' }, { amount: '12.34', currency: 'USD' }],
    annual_expenses: [] };
  const component = compile('../components/rechnungen/InvoiceOverview.vue', name => {
    if (name.endsWith('invoiceService')) return { useInvoiceService: () => ({ getOverview: async () => data }) };
    if (name.endsWith('invoiceDisplay')) return display;
    if (name.endsWith('/HelpHint.vue')) return { __esModule: true, default: compile('../components/HelpHint.vue', require, {}, true).default };
    return require(name);
  }, { ref: vue.ref, onMounted: vue.onServerPrefetch }, true).default;
  for (const outgoing of [false, true]) {
    const app = vue.createSSRApp(component, { outgoing });
    app.component('AppIcon', { render: () => vue.h('svg') });
    const html = await renderToString(app);
    assert.match(html, new RegExp(`Gesamt ${outgoing ? 'Ausgangsrechnungen' : 'Eingangsrechnungen'}`));
    for (const text of ['105', '0,30 EUR', '9.999.999.999.999.999,99 EUR', '12,34 USD',
      'Einnahmen dieses Jahr', 'Ausgaben dieses Jahr', '0,00 EUR', 'Jahressummen 2026']) assert.ok(html.includes(text), text);
    assert.doesNotMatch(html, /overview-note/);
    assert.equal((html.match(/popover="auto"/g) || []).length, 2);
  }
});

test('only an existing invoice ID can open the legacy editor', async () => {
  const id = '00000000-0000-8000-8000-000000000001';
  const route = { query: {} };
  const page = compile('../pages/rechnungen/RechnungseingangEditieren.vue', name => {
    if (name.endsWith('/invoiceIds')) return compile('../utils/invoiceIds.ts', require);
    if (name.endsWith('/IncomingInvoiceEditor.vue')) return { __esModule: true, default: () => 'current' };
    if (name.endsWith('/RechnungseingangEditieren.vue')) return { __esModule: true, default: props => 'existing-' + props['invoice-id'] };
    return require(name);
  }, { computed: vue.computed, useRoute: () => route, definePageMeta() {} }, true).default;
  for (const [query, expected] of [[{}, 'current'], [{ legacy: '1' }, 'current'],
    [{ id: 'invalid', legacy: '1' }, 'current'], [{ id }, 'current'], [{ id, legacy: '1' }, 'existing-' + id]]) {
    route.query = query;
    const app = vue.createSSRApp(page);
    app.component('Head', () => null);
    app.component('Title', () => null);
    assert.ok((await renderToString(app)).includes(expected), JSON.stringify(query));
  }
});
