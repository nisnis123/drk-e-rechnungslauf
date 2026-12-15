import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { createSSRApp } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as charts from '../utils/budgetCharts.ts';

test('100 EUR received against a 1,000 EUR plan fills exactly ten percent', () => {
  assert.deepEqual(charts.budgetTargetProgress(1000, 100), { percent: 10, fillPercent: 10, markerPercent: 100, excess: 0 });
  assert.deepEqual(charts.budgetTargetProgress(1000, 1000), { percent: 100, fillPercent: 100, markerPercent: 100, excess: 0 });
});

test('over-target payments keep the bar full and move the original target inside the bar', () => {
  assert.deepEqual(charts.budgetTargetProgress(1000, 1250), { percent: 125, fillPercent: 100, markerPercent: 80, excess: 250 });
  assert.deepEqual(charts.budgetTargetProgress(1000, 2000), { percent: 200, fillPercent: 100, markerPercent: 50, excess: 1000 });
  assert.equal(charts.budgetTargetProgress(0.3, 0.1 + 0.2).excess, 0);
});

test('zero and missing plans remain distinct and never produce invalid percentages', () => {
  assert.deepEqual(charts.budgetTargetProgress(0, 0), { percent: null, fillPercent: 0, markerPercent: 0, excess: 0 });
  assert.deepEqual(charts.budgetTargetProgress(0, 10), { percent: null, fillPercent: 100, markerPercent: 0, excess: 10 });
  assert.deepEqual(charts.budgetTargetProgress(null, 10), { percent: null, fillPercent: 0, markerPercent: null, excess: 0 });
});

// Render the real Vue templates, including the nested plan panels.
const require = createRequire(import.meta.url);
function component(file) {
  const { descriptor } = parse(readFileSync(file, 'utf8'));
  const source = compileScript(descriptor, { id: file.pathname, inlineTemplate: true }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {};
  new Function('require', 'exports', compiled)(specifier => {
    if (specifier === '~/utils/budgetCharts') return charts;
    if (specifier.endsWith('.vue')) return { __esModule: true, default: component(new URL(specifier, file)) };
    return require(specifier);
  }, exports);
  return exports.default;
}
const panel = component(new URL('../components/budget/BudgetPlanPanel.vue', import.meta.url));
const detail = component(new URL('../components/budget/BudgetCashflowChart.vue', import.meta.url));
const renderPanel = (kind, planned, paid, open = 0) => renderToString(createSSRApp(panel, { kind, planned, paid, open }));

test('open invoices expand the striped chart while actual payment achievement stays cash only', async () => {
  const html = await renderPanel('income', 1000, 100, 5000);
  assert.match(html, /10 % des Plans/);
  assert.ok(Math.abs(Number(html.match(/class="target-fill" style="width:([^%]+)%;"/)[1]) - 100 / 5100 * 100) < 0.001);
  assert.ok(Math.abs(Number(html.match(/class="target-open" style="width:([^%]+)%;"/)[1]) - 5000 / 5100 * 100) < 0.001);
  assert.ok(Math.abs(Number(html.match(/class="target-marker" style="left:([^%]+)%;"/)[1]) - 1000 / 5100 * 100) < 0.001);
  assert.match(html, /Offene Ausgangsrechnungen/);
  assert.match(html, /5\.000,00/);
  assert.doesNotMatch(html, /Mehreinnahmen/);
});

test('excess income is positive and excess spending has an explicit warning', async () => {
  const income = await renderPanel('income', 1000, 1250);
  const expense = await renderPanel('expense', 1000, 1250);
  for (const html of [income, expense]) {
    assert.match(html, /125 % des Plans/);
    assert.match(html, /class="target-fill" style="width:100%;"/);
    assert.match(html, /class="target-marker" style="left:80%;"/);
    assert.match(html, /250,00/);
  }
  assert.match(income, /plan-result surplus/);
  assert.match(income, /Mehreinnahmen/);
  assert.doesNotMatch(income, /Warnung/);
  assert.match(expense, /plan-result overspend/);
  assert.match(expense, /Warnung: Mehrausgaben/);
  assert.match(await renderPanel('income', null, 100), /Nicht festgelegt/);
  assert.match(await renderPanel('expense', 0, 100), /Warnung: Mehrausgaben/);
});

test('detail compares each side to its own plan and keeps reservations separate from paid spending', async () => {
  const html = await renderToString(createSSRApp(detail, { name: 'Einsätze', figures: {
    incomeTarget: 1000, budget: 200, paidIncome: 100, paidExpense: 150,
    openIncome: 876, openExpense: 100, remaining: -50,
  } }));
  assert.match(html, /1\.000,00/);
  assert.match(html, /10 % des Plans/);
  assert.match(html, /75 % des Plans/);
  assert.match(html, /Geplanter Saldo/);
  assert.match(html, /800,00/);
  assert.match(html, /Warnung: Ausgabenbudget überzogen/);
  assert.doesNotMatch(html, /Warnung: Mehrausgaben/); // Reservation alone is not a paid expense.
});
