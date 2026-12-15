import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import ts from 'typescript';
import { effectScope, reactive, ref, watch, nextTick } from 'vue';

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
  new Function('require', 'exports', 'ref', 'watch', 'useApi', compiled)(
    require, module.exports, ref, watch, () => { assert.ok(setup, 'Nuxt context is only available during setup'); return api; });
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
  } finally { scope.stop(); }
});
