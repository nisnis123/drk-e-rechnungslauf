import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { computed, createSSRApp, h, nextTick, onMounted, reactive, shallowRef, toRaw, watch } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as display from '../utils/invoiceDisplay.ts';
import * as document from '../services/outgoingDocument.ts';
import * as amounts from '../utils/outgoingAmounts.ts';
import * as distribution from '../utils/budgetDistribution.ts';

function component(name) {
  const file = new URL(`../components/rechnungen/${name}.vue`, import.meta.url);
  const { descriptor } = parse(readFileSync(file, 'utf8'));
  const source = compileScript(descriptor, { id: name, inlineTemplate: true }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const require = createRequire(import.meta.url), exports = {};
  const modules = {
    '~/utils/invoiceDisplay': display, '~/services/outgoingDocument': document,
    '~/utils/outgoingAmounts': amounts, '~/utils/budgetDistribution': distribution,
  };
  const globals = {
    reactive, computed, toRaw, onMounted, shallowRef, nextTick, watch,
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
