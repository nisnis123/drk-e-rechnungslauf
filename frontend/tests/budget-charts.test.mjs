import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { createSSRApp } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as charts from '../utils/budgetCharts.ts';
const { budgetOrgOptions, groupBudgetHierarchy, sumBudgetFigures, budgetPaymentProgress } = charts;

const node = (id, name, children = []) => ({ id, name, children });
const tree = [node(1, 'Ortsverein', [node(2, 'Bereitschaft', [node(3, 'Ausbildung', [node(5, 'Lehrgänge')]), node(4, 'Material')]), node(6, 'Sozialarbeit')])];
const budget = (id, org, amount = 100) => ({ id, organisationseinheitId: org, total_amount: amount, outgoing_target: amount * 2, remaining_amount: amount / 2, incoming_amount: amount / 4, outstanding_income_amount: 10, paid_expense_total: 20, open_expense_total: 30 });
const budgets = [budget(1, 1), budget(2, 2), budget(3, 3), budget(4, 4), budget(5, 5), budget(6, 6)];

test('club scope aggregates each direct child subtree exactly once with direct budgets first', () => {
  const result = groupBudgetHierarchy(budgets, tree);
  assert.equal(result.name, 'Ortsverein');
  assert.deepEqual(result.groups.map(g => [g.id, g.direct, g.count, g.budget]), [[1, true, 1, 100], [2, false, 4, 400], [6, false, 1, 100]]);
  assert.equal(result.groups[1].paidIncome, 100);
  assert.equal(result.groups[1].paidExpense, 80);
  assert.equal(result.groups[1].openIncome, 40);
  assert.equal(result.groups[1].openExpense, 120);
  assert.equal(result.groups[1].incomeTarget, 800);
  assert.equal(result.groups.reduce((sum, group) => sum + group.budget, 0), sumBudgetFigures(result.budgets).budget);
  assert.equal(result.budgets.length, 6);
});

test('selecting Bereitschaft moves the hierarchy down one level and excludes siblings/parents', () => {
  const result = groupBudgetHierarchy(budgets, tree, 2);
  assert.equal(result.name, 'Bereitschaft');
  assert.deepEqual(result.groups.map(g => [g.id, g.direct, g.count]), [[2, true, 1], [3, false, 2], [4, false, 1]]);
  assert.deepEqual(result.budgets.map(b => b.id), [2, 3, 4, 5]);
  const training = groupBudgetHierarchy(budgets, tree, 3);
  assert.deepEqual(training.groups.map(g => [g.id, g.direct]), [[3, true], [5, false]]);
});

test('parent units without budgets remain selectable; leaf and empty scopes do not invent totals', () => {
  const subset = [budget(5, 5, 0)];
  assert.equal(budgetOrgOptions(tree).find(u => u.id === 3).name, 'Ortsverein / Bereitschaft / Ausbildung');
  assert.deepEqual(groupBudgetHierarchy(subset, tree, 2).groups.map(g => [g.id, g.count, g.budget]), [[3, 1, 0]]);
  assert.deepEqual(groupBudgetHierarchy(subset, tree, 5).groups.map(g => [g.id, g.direct]), [[5, true]]);
  assert.deepEqual(groupBudgetHierarchy(subset, tree, 6).groups, []);
  assert.deepEqual(groupBudgetHierarchy(budgets, tree, 999).budgets, []);
});

test('multiple visible roots and duplicate names are kept separate by ID', () => {
  const forest = [node(3, 'Ausbildung'), node(9, 'Ausbildung')];
  const result = groupBudgetHierarchy([budget(1, 3), budget(2, 9), budget(3, 1)], forest);
  assert.equal(result.name, 'Gesamtverein');
  assert.deepEqual(result.groups.map(g => [g.id, g.direct, g.count]), [[3, false, 1], [9, false, 1]]);
  assert.equal(result.budgets.length, 2);
});

test('each plan defines its own full bar regardless of the budget amount', () => {
  for (const plan of [0.40, 50, 1000]) {
    assert.deepEqual(budgetPaymentProgress(plan, plan / 2, plan / 4), { paidPercent: 50, openPercent: 25, markerPercent: null });
    assert.deepEqual(budgetPaymentProgress(plan, plan, 0), { paidPercent: 100, openPercent: 0, markerPercent: null });
  }
  assert.equal(sumBudgetFigures([{ incoming_amount: 0.1 }, { incoming_amount: 0.2 }]).paidIncome, 0.3);
});

test('paid and open amounts share their own expanded bar only after exceeding the plan', () => {
  assert.deepEqual(budgetPaymentProgress(100, 150, 50), { paidPercent: 75, openPercent: 25, markerPercent: 50 });
  assert.deepEqual(budgetPaymentProgress(100, 75, 50), { paidPercent: 60, openPercent: 40, markerPercent: 80 });
  assert.deepEqual(budgetPaymentProgress(0.30, 0.1 + 0.2, 0), { paidPercent: 100, openPercent: 0, markerPercent: null });
});

test('zero and unknown income plans remain distinct and do not invent a percentage', () => {
  assert.deepEqual(budgetPaymentProgress(0, 0, 0), { paidPercent: 0, openPercent: 0, markerPercent: null });
  assert.deepEqual(budgetPaymentProgress(0, 10, 10), { paidPercent: 50, openPercent: 50, markerPercent: 0 });
  assert.deepEqual(budgetPaymentProgress(null, 10, 10), { paidPercent: 0, openPercent: 0, markerPercent: null });
  assert.equal(sumBudgetFigures([]).incomeTarget, null);
  assert.equal(sumBudgetFigures([{ outgoing_target: 0 }]).incomeTarget, 0);
  assert.equal(sumBudgetFigures([{ outgoing_target: 0.1 }, { outgoing_target: 0.2 }]).incomeTarget, 0.3);
  assert.equal(sumBudgetFigures([{ outgoing_target: 100 }, {}]).incomeTarget, null);
});

test('dashboard service passes real query parameters so the current year reaches the backend', async () => {
  const source = readFileSync(new URL('../services/dashboardService.ts', import.meta.url), 'utf8');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const calls = [];
  const exports = {};
  new Function('require', 'exports', compiled)(() => ({ useNuxtApp: () => ({ $api: { get: async (...args) => { calls.push(args); return [
    { id: 1, outgoing_target: 1000, outgoing_amount: 100 }, { id: 2, outgoing_target: 0 }, { id: 3, outgoing_target: null },
  ]; } } }) }), exports);
  const service = exports.useDashboardService();
  const response = await service.getDashboardBudgets({ year: 2026 });
  assert.deepEqual(response.map(item => item.outgoing_target), [1000, 0, undefined]);
  assert.equal(response[0].incoming_amount, 100);
  await service.getDashboardBudgets({ unitId: 3, year: 2016 });
  assert.deepEqual(calls, [
    ['/api/v1/dashboard/budgets/overview', { fiscal_year: 2026, include_archived: true }],
    ['/api/v1/dashboard/budgets/overview', { filter_specific_org_unit_id: 3, fiscal_year: 2016, include_archived: true }],
  ]);
});

// Render the hierarchy with its actual child components to cover the data flow
// from aggregated plans through the independent income and expense bars.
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
const hierarchyChart = component(new URL('../components/budget/BudgetHierarchyChart.vue', import.meta.url));
const planPanel = component(new URL('../components/budget/BudgetPlanPanel.vue', import.meta.url));
test('detail plan bars include striped open amounts without counting them as paid achievement', async () => {
  const html = await renderToString(createSSRApp(planPanel, { kind:'expense', planned:100, paid:75, open:50 }));
  assert.match(html, /class="target-fill" style="width:60%;"/);
  assert.match(html, /class="target-open" style="width:40%;"/);
  assert.match(html, /class="target-marker" style="left:80%;"/);
  assert.match(html, /75 % des Plans/);
  assert.doesNotMatch(html, /Warnung: Mehrausgaben/);
  const zero = await renderToString(createSSRApp(planPanel, { kind:'expense', planned:0, paid:25, open:75 }));
  assert.match(zero, /class="target-fill" style="width:25%;"/);
  assert.match(zero, /class="target-open" style="width:75%;"/);
  assert.match(zero, /class="target-marker" style="left:0%;"/);
  assert.doesNotMatch(zero, /NaN|Infinity|% des Plans/);
});
const renderHierarchy = budgets => renderToString(createSSRApp(hierarchyChart, { ...groupBudgetHierarchy(budgets, tree) }));

test('rendered categories show both plans and are independent of other categories and the opposite side', async () => {
  const inputs = [
    { ...budget(1, 2, 50), outgoing_target: 1000, incoming_amount: 100, outstanding_income_amount: 300, paid_expense_total: 25, open_expense_total: 0 },
    { ...budget(2, 6, 1000), outgoing_target: 50, incoming_amount: 25, outstanding_income_amount: 0, paid_expense_total: 500, open_expense_total: 0 },
  ];
  const html = await renderHierarchy(inputs);
  const areas = html.split('<article').slice(1);
  assert.equal(areas.length, 2);
  assert.match(areas[0], /Einnahmenziel: 1\.000,00/);
  assert.match(areas[0], /Ausgabenbudget: 50,00/);
  assert.match(areas[0], /class="bar-paid" style="width:10%;"/);
  assert.match(areas[0], /class="bar-open" style="width:30%;"/);
  assert.match(areas[0], /class="bar-paid" style="width:50%;"/);
  assert.equal((areas[1].match(/class="bar-paid" style="width:50%;"/g) || []).length, 2);
  assert.doesNotMatch(html, /class="budget-marker"/);
  assert.doesNotMatch(html, /denselben Maßstab/);
  const withLargeNeighbour = await renderHierarchy([...inputs, { ...budget(3, 1, 50000), incoming_amount: 100000 }]);
  const unchangedArea = withLargeNeighbour.split('<article').slice(2)[0].split('</article>')[0];
  assert.equal(unchangedArea, areas[0].split('</article>')[0]);
});

test('rendered overrun markers identify each original plan and preserve the open stripes', async () => {
  const html = await renderHierarchy([{ ...budget(1, 2, 100), outgoing_target: 200,
    incoming_amount: 300, outstanding_income_amount: 100, paid_expense_total: 75, open_expense_total: 50,
  }]);
  assert.match(html, /class="budget-marker" style="left:50%;"/);
  assert.match(html, /class="budget-marker" style="left:80%;"/);
  assert.match(html, /class="bar-open" style="width:25%;"/);
  assert.match(html, /class="bar-open" style="width:40%;"/);
  const zero = await renderHierarchy([{ ...budget(1, 2, 0), outgoing_target: 0, incoming_amount: 10, paid_expense_total: 0, outstanding_income_amount: 0, open_expense_total: 0 }]);
  assert.equal((zero.match(/class="budget-marker"/g) || []).length, 1);
  assert.match(zero, /class="budget-marker" style="left:0%;"/);
  assert.doesNotMatch(zero, /NaN|Infinity/);
  const unknown = await renderHierarchy([{ ...budget(1, 2, 50), outgoing_target: undefined, paid_expense_total: 0, open_expense_total: 0 }]);
  assert.match(unknown, /Einnahmenziel: Nicht festgelegt/);
  assert.doesNotMatch(unknown, /class="budget-marker"|NaN|Infinity/);
});

test('overview uses the same recursive scope for chart, cards and table and reloads on year changes', async () => {
  const { parse, compileScript } = await import('@vue/compiler-sfc');
  const vue = await import('vue');
  const charts = await import('../utils/budgetCharts.ts');
  const { descriptor } = parse(readFileSync(new URL('../pages/budget/Dashboard.vue', import.meta.url), 'utf8'));
  const source = compileScript(descriptor, { id: 'dashboard-scope-test' }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const calls = [], mounted = [], cleanup = [];
  const route = vue.reactive({ query: { extra: 'keep' }, hash: '#table' });
  const router = { replace: async target => { assert.equal(target.hash, '#table'); route.query = target.query; } };
  const currentYear = new Date().getFullYear();
  const service = { getDashboardBudgets: async (filter = {}) => { calls.push(filter); return filter.year === 2016 ? [budget(9, 3, 80)] : budgets; } };
  const exports = {};
  new Function('require', 'exports', 'useRoute', 'useRouter', compiled)(specifier => {
    if (specifier === 'vue') return { ...vue, onMounted: callback => mounted.push(callback), onBeforeUnmount: callback => cleanup.push(callback) };
    if (specifier.endsWith('.vue')) return {};
    if (specifier === '~/services/dashboardService') return { __esModule: true, default: () => service };
    if (specifier === '~/services/orgUnitService') return { useOrgUnitService: () => ({ getOrgUnitsTree: async () => tree }) };
    if (specifier === '~/utils/budgetCharts') return charts;
    throw new Error(specifier);
  }, exports, () => route, () => router);
  const scope = vue.effectScope();
  try {
    const page = scope.run(() => exports.default.setup({}, { expose() {} }));
    await mounted[0]();
    assert.deepEqual(calls, [{ year: currentYear }, {}]);
    assert.equal(page.hierarchy.value.groups[1].count, 4);
    assert.equal(page.summary.value.budget, 600);
    page.onFilterChange({ year: String(currentYear), unit: '2' });
    await vue.nextTick();
    assert.equal(page.hierarchy.value.budgets.length, 4);
    assert.equal(page.summary.value.budget, 400);
    assert.deepEqual(page.hierarchy.value.groups.map(g => g.id), [2, 3, 4]);
    assert.equal(calls.length, 2);
    page.onFilterChange({ year: '2016', unit: '2' });
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls.at(-1), { year: 2016 });
    assert.equal(page.summary.value.budget, 80);
    assert.deepEqual(page.hierarchy.value.budgets.map(b => b.id), [9]);
    assert.equal(page.hierarchy.value.groups[0].id, 3);
    const saved = { ...route.query };
    assert.deepEqual(saved, { extra: 'keep', year: '2016', unit: '2' });
    await page.onFilterChange({ year: '', unit: '2' });
    await vue.nextTick();
    assert.equal(route.query.year, 'all');
    assert.equal(calls.at(-1).year, undefined);
    await page.onFilterChange({ year: String(currentYear), unit: '' });
    await vue.nextTick();
    assert.deepEqual(route.query, { extra: 'keep' });
    assert.equal(page.summary.value.budget, 600);
    route.query = { year: ['2016'], unit: '815' };
    await vue.nextTick();
    assert.equal(page.selectedYear.value, String(currentYear));
    assert.equal(page.selectedUnit.value, '');
    route.query = saved;
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(page.selectedYear.value, '2016');
    assert.equal(page.selectedUnit.value, '2');
    assert.equal(page.summary.value.budget, 80);
    const restored = scope.run(() => exports.default.setup({}, { expose() {} }));
    await mounted[1]();
    assert.deepEqual(calls.slice(-2), [{ year: 2016 }, {}]);
    assert.equal(restored.selectedUnit.value, '2');
    assert.deepEqual(restored.hierarchy.value.budgets.map(b => b.id), [9]);
  } finally { cleanup.forEach(callback => callback()); scope.stop(); }
});
