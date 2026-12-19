import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import ts from 'typescript';
import { computed, effectScope, reactive, ref, shallowRef, watch, watchEffect, nextTick } from 'vue';
import { orgUnitChoices } from '../utils/organizationTree.ts';

test('changing a budget refreshes its lock badge without a setup context and ignores stale responses', async () => {
  const { descriptor } = parse(readFileSync(new URL('../components/BudgetChoice.vue', import.meta.url), 'utf8'));
  const source = compileScript(descriptor, { id: 'budget-choice' }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const module = { exports: {} }, require = createRequire(import.meta.url);
  let setup = true, resolveFirst;
  const calls = [], locked = { state: 'red', label: 'Gesperrt', locked: true };
  const api = { get: async path => {
    calls.push(path);
    return path.endsWith('/1') ? new Promise(resolve => { resolveFirst = resolve; }) : { monitoring: locked };
  } };
  new Function('require', 'exports', 'ref', 'watch', 'useBoardName', 'useApi', compiled)(
    require, module.exports, ref, watch, () => ref('Ausschuss'), () => { assert.ok(setup, 'Nuxt context is only available during setup'); return api; });
  const scope = effectScope(), props = reactive({ modelValue: 1 });
  try {
    const component = scope.run(() => module.exports.default.setup(props, { expose() {}, emit() {} }));
    setup = false;
    props.modelValue = 2;
    await nextTick(); await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls, ['/api/v1/budgets/1', '/api/v1/budgets/2']);
    assert.deepEqual(component.monitoring.value, locked);
    resolveFirst({ monitoring: { state: 'green', locked: false } });
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(component.monitoring.value, locked);
    props.modelValue = null; await nextTick();
    assert.equal(component.monitoring.value, null);
    props.targets = [{ id: 3, name: 'Funk', organization: 'Bereitschaft' }];
    props.modelValue = 3;
    await nextTick();
    assert.equal(component.monitoring.value, null);
    assert.equal(calls.length, 2, 'routing must never fetch balances for a handoff destination');
  } finally { scope.stop(); }
});

async function mount(t, name, props, fetch) {
  const { descriptor } = parse(readFileSync(new URL('../components/' + name + '.vue', import.meta.url), 'utf8'));
  const source = compileScript(descriptor, { id: name }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const scope = effectScope(), exports = {};
  let mounted, unmount;
  t.after(() => { unmount?.(); scope.stop(); });
  const mocks = {
    computed, nextTick, ref, shallowRef, watch, watchEffect, useId: () => 'example', $fetch: fetch,
    onBeforeUnmount(fn) { unmount = fn; }, onMounted(fn) { mounted = fn; },
  };
  new Function('require', 'exports', ...Object.keys(mocks), compiled)(createRequire(import.meta.url), exports, ...Object.values(mocks));
  const vm = scope.run(() => exports.default.setup(props, {
    expose() {}, emit(name, value) { if (name === 'update:modelValue') props.modelValue = value; },
  }));
  await mounted?.();
  return vm;
}

test('retention keeps the year and journal status visible after choosing or resolving a budget', async t => {
  const budget = { id: 42, name: 'Funk', subtitle: 'B42 · 2010 · Archiviert · Buchungsjournal bereits gelöscht' };
  const props = reactive({ modelValue: 42, kind: 'budget', resolveUrl: '/api/v1/admin/retention/hold-budgets' });
  const vm = await mount(t, 'AutocompleteChoice', props, async url => {
    assert.equal(url, props.resolveUrl + '/42');
    return budget;
  });
  await nextTick();
  assert.equal(vm.text.value, 'Funk');
  assert.equal(vm.choiceDetails.value, budget.subtitle);
  vm.clear();
  await nextTick();
  assert.equal(vm.choiceDetails.value, '');
  vm.choose(budget);
  assert.equal(vm.text.value, 'Funk');
  assert.equal(vm.choiceDetails.value, budget.subtitle);
});

test('unit choices show the visible chain, distinguish namesakes and prefer a name over an ancestor on Enter', async t => {
  const options = orgUnitChoices([{ id: 1, name: 'Ausschuss', children: [
    { id: 2, name: 'Jugend', children: [{ id: 3, name: 'Ausbildung', children: [] }] },
    { id: 4, name: 'Bereitschaft', children: [{ id: 5, name: 'Ausbildung', children: [] }] },
  ] }]);
  const props = reactive({ modelValue: 5, options, kind: 'unit', firstOnEnter: true });
  const vm = await mount(t, 'AutocompleteChoice', props);
  const key = value => vm.key({ key: value, preventDefault() {}, stopPropagation() {} });
  async function type(value) { vm.text.value = value; vm.search(); await nextTick(); }
  assert.equal(vm.text.value, 'Ausbildung');
  assert.equal(vm.choiceDetails.value, 'Übergeordnet: Ausschuss › Bereitschaft');
  vm.focus();
  key('Enter');
  assert.equal(props.modelValue, 5);
  await type('jugend');
  assert.equal(props.modelValue, null);
  assert.deepEqual(vm.items.value.map(x => x.id), [2,3]);
  key('Enter');
  assert.equal(props.modelValue, 2);
  await type('ausb jug');
  assert.deepEqual(vm.items.value.map(x => x.id), [3]);
  key('Enter');
  assert.equal(props.modelValue, 3);
  assert.equal(vm.choiceDetails.value, 'Übergeordnet: Ausschuss › Jugend');
  await type('ausb');
  key('ArrowDown');
  key('Enter');
  assert.equal(props.modelValue, 5);
  await type('#1');
  key('Enter');
  assert.equal(vm.choiceDetails.value, 'Oberste sichtbare Ebene');
  vm.clear();
  assert.equal(vm.choiceDetails.value, '');
  await type('Unbekannt');
  key('Enter');
  assert.equal(props.modelValue, null);
});

test('authorized targets are searchable by name, unit and exact budget number, including beyond 100', async t => {
  const options = Array.from({ length: 125 }, (_, i) => ({ id: i + 1, name: 'Material ' + (i + 1), organization: 'Einsatz' }));
  options[124] = { id: 125, name: 'Funk & Melder', organization: 'Bereitschaft' };
  const props = reactive({ modelValue: 2, kind: 'budget', options, required: true });
  const calls = [];
  const vm = await mount(t, 'AutocompleteChoice', props, url => calls.push(url));
  const key = value => vm.key({ key: value, preventDefault() {}, stopPropagation() {} });
  async function type(value) { vm.text.value = value; vm.search(); await nextTick(); }
  assert.equal(vm.text.value, 'Material 2 · B2');
  vm.focus();
  assert.equal(vm.items.value[0].id, 125);
  assert.equal(vm.items.value[2].id, 2);
  await type('b1');
  assert.equal(props.modelValue, null);
  assert.deepEqual(vm.items.value.map(item => item.id), [1]);
  await type('funk bereit');
  assert.deepEqual(vm.items.value.map(item => item.id), [125]);
  key('ArrowDown');
  key('Enter');
  await nextTick();
  assert.equal(props.modelValue, 125);
  assert.equal(vm.text.value, 'Funk & Melder · B125');
  vm.clear();
  await nextTick();
  assert.equal(vm.items.value.length, 125);
  await type('Unbekannt');
  key('ArrowDown');
  key('Enter');
  assert.equal(props.modelValue, null);
  assert.equal(vm.items.value.length, 0);
  key('Escape');
  assert.equal(vm.open.value, false);
  assert.deepEqual(calls, []);
});

test('clearing or typing into reassignment never sends an invoice to the office', async t => {
  const writes = [];
  const vm = await mount(t, 'BudgetReassignment', reactive({ invoiceId: 'example', budgetId: 1, version: 3 }),
    async (url, opts) => opts ? writes.push(opts) : { items: [{ id: 1 }, { id: 2 }] });
  vm.reason.value = 'Anderes Referat';
  for (const id of [1, null, 99]) {
    vm.destination.value = id;
    await vm.save();
    assert.equal(writes.length, 0);
  }
  vm.destination.value = 2;
  await vm.save();
  assert.equal(writes[0].body.budget_id, 2);
  assert.equal(writes[0].headers['If-Match'], '3');
  vm.sendToOffice.value = true;
  await vm.save();
  assert.equal(writes[1].body.budget_id, null);
});
