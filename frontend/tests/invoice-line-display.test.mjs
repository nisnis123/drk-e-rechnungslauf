import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { computed, createSSRApp, effectScope, h, nextTick, onMounted, reactive, shallowRef, toRaw, watch } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as display from '../utils/invoiceDisplay.ts';
import * as document from '../services/outgoingDocument.ts';
import * as amounts from '../utils/outgoingAmounts.ts';
import * as distribution from '../utils/budgetDistribution.ts';

function component(name, mount) {
  const file = new URL(`../components/rechnungen/${name}.vue`, import.meta.url);
  const { descriptor } = parse(readFileSync(file, 'utf8'));
  const source = compileScript(descriptor, { id: name, inlineTemplate: !mount }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const require = createRequire(import.meta.url), exports = {};
  const modules = {
    '~/utils/invoiceDisplay': display, '~/services/outgoingDocument': document,
    '~/utils/outgoingAmounts': amounts, '~/utils/budgetDistribution': distribution,
  };
  const globals = {
    reactive, computed, toRaw, onMounted: mount || onMounted, shallowRef, nextTick, watch,
    useInvoiceUnitCatalog: () => ({ units: shallowRef(null), status: shallowRef('idle'), load: () => {} }),
  };
  new Function('require', 'exports', ...Object.keys(globals), compiled)(
    name => modules[name] || require(name), exports, ...Object.values(globals));
  return exports.default;
}

const lines = component('DocumentLines');
const budgets = component('IncomingBudgetDistribution');

test('a new invoice line offers kilometres as KMT', async () => {
  const line = document.newDocumentLine(1);
  const html = await renderToString(createSSRApp(lines, { modelValue: [line], currency: 'EUR' }));
  assert.match(html, /<option value="KMT">km<\/option>/);
  assert.match(html, /<option value="_catalog" data-unit-catalog>Sonstiges<\/option>/);
  assert.equal(line.einheit, 'H87');
});

test('editing a stored unit shows a readable selection and retains its original code', async () => {
  for (const [code, label] of [['E48', 'Dienstleistungseinheit'], ['MIN', 'Minute'], ['ZZZ', 'ZZZ'], ['Custom <unit>', 'Custom &lt;unit&gt;']]) {
    const line = { ...document.newDocumentLine(1), einheit: code, menge: '1.000000' };
    const original = structuredClone(line);
    const html = await renderToString(createSSRApp(lines, { modelValue: [line], currency: 'EUR' }));
    assert.match(html, new RegExp(`<option value="[^"]+" selected>${label}</option>`));
    assert.match(html, /<option value="H87"[^>]*>Stück<\/option>/);
    assert.deepEqual(line, original);
  }
});

test('budget allocation summaries hide empty quantity decimals and preserve real fractions', async () => {
  const modelValue = ['1.000000', '2.500000'].map((quantity, index) => ({
    position: String(index + 1), description: 'Beispielposition', amount: '10.00', quantity,
    mode: 'quantity', shares: [{ budgetId: 1, value: quantity }],
  }));
  const app = createSSRApp(budgets, { modelValue, standardBudget: 1, total: '20.00', currency: 'EUR', metadata: null, structured: false });
  app.component('BudgetChoice', { render: () => h('div') });
  const html = await renderToString(app);
  assert.match(html, /1 Einheit ·/);
  assert.match(html, /2,5 Einheiten ·/);
  assert.doesNotMatch(html, /1\.000000|2\.500000/);
});

test('the distribution names an unreadable position instead of silently omitting it', async () => {
  const app = createSSRApp(budgets, { modelValue: [], standardBudget: 1, total: '10.00', currency: 'EUR',
    structured: true, metadata: { posten: [{ positionsnummer: 'PF-7', positions_gesamtpreis_netto: '-5.001' }] } });
  app.component('BudgetChoice', { render: () => h('div') });
  const html = await renderToString(app);
  assert.match(html, /role="alert"[^>]*>[^<]*Position PF-7/);
});

test('opening a distribution before selecting a budget includes returns and keeps explicit choices', async t => {
  const props = reactive({ modelValue: [], standardBudget: null, total: '10.00', currency: 'EUR', structured: true,
    metadata: { gesamtbetrag_brutto: '10.00', posten: [
      { positions_gesamtpreis_netto: '7' }, { positions_gesamtpreis_netto: '5' },
      { positions_gesamtpreis_netto: '-2.0000', menge: '-4.0000000', umsatzsteuersatz: '0.0000' },
    ] } });
  const scope = effectScope();
  t.after(() => scope.stop());
  const editor = component('IncomingBudgetDistribution', fn => fn());
  const vm = scope.run(() => editor.setup(props, {
    expose() {}, emit(name, lines) { if (name === 'update:modelValue') props.modelValue = lines; },
  }));
  assert.equal(vm.remainder.value, '0.00');
  const app = createSSRApp(budgets, props);
  app.component('BudgetChoice', { render: () => h('div') });
  const html = await renderToString(app);
  assert.doesNotMatch(html, /role="alert"/);
  assert.match(html, /-4 Einheiten/);
  props.modelValue[0].shares[0].budgetId = 2;
  props.standardBudget = 1;
  await nextTick();
  assert.equal(vm.issue.value, '');
  assert.deepEqual(vm.budgetTotals.value, [{ budget: 2, amount: '7.00' }, { budget: 1, amount: '3.00' }]);
  vm.split(2);
  props.modelValue[2].shares[1].budgetId = 2;
  assert.equal(vm.issue.value, '');
  assert.deepEqual(vm.budgetTotals.value, [{ budget: 2, amount: '6.00' }, { budget: 1, amount: '4.00' }]);
  for (const [mode, values] of [['percent', ['50', '50']], ['amount', ['-1', '-1']], ['quantity', ['-2', '-2']]]) {
    vm.modeChanged(2, { target: { value: mode } });
    assert.deepEqual(props.modelValue[2].shares.map(s => s.value), values);
    assert.equal(vm.issue.value, '');
  }
  vm.removeShare(2, 1);
  assert.equal(props.modelValue[2].shares[0].value, '-4');
  assert.equal(vm.issue.value, '');

  // Restore an old draft missing the return, with a stale VAT cent on the second line.
  props.modelValue.pop();
  props.modelValue[1].amount = '4.99';
  assert.equal(vm.needsRefresh.value, true);
  vm.restorePositions();
  assert.equal(vm.needsRefresh.value, false);
  assert.equal(vm.remainder.value, '0.00');
  assert.deepEqual(vm.budgetTotals.value, [{ budget: 2, amount: '7.00' }, { budget: 1, amount: '3.00' }]);
});
