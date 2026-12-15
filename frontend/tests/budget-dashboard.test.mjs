import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire, registerHooks } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import ts from 'typescript';
import { computed, effectScope, h, nextTick, reactive, ref, watch } from 'vue';

const alias = registerHooks({ resolve(specifier, context, nextResolve) {
  return nextResolve(specifier === '~/utils/csv' ? new URL('../utils/csv.ts', import.meta.url).href : specifier, context);
} });
const { prepareDashboardBudgetsForExport } = await import('../components/budget/utils.ts');
alias.deregister();

// The page owns both filters so restored URL values survive asynchronous option loading.
const { descriptor } = parse(readFileSync(new URL('../components/budget/BudgetFilterBar.vue', import.meta.url), 'utf8'));
const source = compileScript(descriptor, { id: 'budget-filter-test' }).content;
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const exports = {};
new Function('require', 'exports', 'ref', 'computed', 'watch', 'h', compiled)(createRequire(import.meta.url), exports, ref, computed, watch, h);

test('budget filters follow the page, keep restored values and emit only for user changes', async () => {
  const year = String(new Date().getFullYear());
  const changes = [];
  const props = reactive({ budgets: [], selectedYear: '2016', selectedUnit: '7', units: [] });
  const scope = effectScope();
  try {
    const filter = scope.run(() => exports.default.setup(props, { expose() {}, emit: (event, value) => changes.push(value) }));
    assert.ok(filter.jahrOptionen.value.includes('2016'));
    assert.ok(filter.jahrOptionen.value.includes(year));
    props.budgets = [{ datum: '01.01.2016', organisationseinheit: 'Jugend' }];
    props.units = [{ id: 7, name: 'Jugend' }];
    await nextTick();
    assert.deepEqual(changes, []);
    assert.equal(filter.yearFilter.value, '2016');
    assert.equal(filter.unitFilter.value, '7');
    assert.equal(filter.isFilterActive.value, true);
    filter.yearFilter.value = '';
    assert.deepEqual(changes.at(-1), { year: '', unit: '7' });
    props.selectedYear = '';
    filter.unitFilter.value = '12';
    assert.deepEqual(changes.at(-1), { year: '', unit: '12' });
    props.selectedUnit = '12';
    await nextTick();
    assert.equal(filter.unitFilter.value, '12');
    filter.resetFilter();
    assert.deepEqual(changes.at(-1), { year, unit: '' });
    props.selectedYear = year;
    props.selectedUnit = '';
    props.budgets = [{ datum: '01.01.2024', end_date: '2026-12-31', organisationseinheit: 'Jugend' }];
    await nextTick();
    assert.equal(filter.isFilterActive.value, false);
    assert.ok(filter.jahrOptionen.value.includes('2025'));
    assert.equal(changes.length, 3);
  } finally { scope.stop(); }
});

test('dashboard export preserves column order and separates paid income from receivables', () => {
  assert.deepEqual(prepareDashboardBudgetsForExport([{
    organisationseinheit: 'Jugend', beschreibung: 'Material', betrag: '1.000,00 €',
    used_amount: 400.10, remaining_amount: 599.90, incoming_amount: 200.20,
    outstanding_income_amount: 300.30, outstanding_income_count: 2, unconverted_income_count: 1,
  }]), [['In Ordnung', 'Jugend', 'Material', '1000,00', '400,10', '599,90', '', '200,20', '300,30', 2, 1]]);
});

test('budget exports preserve the server traffic light and never invent percentages for zero budgets', () => {
  const common = { organisationseinheit: 'Bereitschaft', beschreibung: 'Nullbudget', betrag: '0,00 €',
    used_amount: 100, remaining_amount: -100 };
  const [zero] = prepareDashboardBudgetsForExport([{ ...common,
    monitoring: { state: 'red', label: 'Gesperrt', percentage: null, used_amount: '100.00' } }]);
  assert.match(zero[0], /gesperrt.*100,00/);
  assert.doesNotMatch(zero[0], /%/);
  const [exempt] = prepareDashboardBudgetsForExport([{ ...common,
    monitoring: { state: 'purple', label: 'Ausgenommen · überschritten', percentage: '285', used_amount: '2850' } }]);
  assert.match(exempt[0], /Ausgenommen.*285 %/);
});
