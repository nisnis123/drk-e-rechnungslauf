import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { compileScript, parse } from '@vue/compiler-sfc';
import ts from 'typescript';
import { computed, effectScope, nextTick, reactive, ref, watch } from 'vue';
import * as rules from '../utils/inboxRules.ts';

const { descriptor } = parse(readFileSync(new URL('../components/InboxRuleEditor.vue', import.meta.url), 'utf8'));
const source = compileScript(descriptor, { id: 'rule-editor' }).content;
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;

async function editor(t, props = {}) {
  const calls = [], events = [], scope = effectScope();
  t.after(() => scope.stop());
  const mocks = {
    computed, reactive, ref, watch, useId: () => 'example', onMounted() {},
    async $fetch(url, options) {
      calls.push({ url, body: options?.body });
      if (url.endsWith('targets')) return { items: [{ id: 1, name: 'Telefon' }, { id: 2, name: 'IT' }] };
      if (url.endsWith('buyer-reference')) return { reservation_id: options.body.request_id, buyer_reference: 'KR-B1-0001' };
      if (url.endsWith('preview')) return { cases: [{ label: 'Test', result: 'match' }] };
      return { id: 'saved' };
    },
  };
  const require = createRequire(import.meta.url), exports = {};
  new Function('require', 'exports', ...Object.keys(mocks), compiled)(
    key => key === '~/utils/inboxRules' ? rules : require(key), exports, ...Object.values(mocks));
  const vm = scope.run(() => exports.default.setup(reactive(props), { expose() {}, emit: (...args) => events.push(args) }));
  await vm.load();
  await nextTick();
  return { vm, calls, events };
}

test('quick rule sends only the selected reference, explicitly combined conditions use AND', async t => {
  const { vm, calls } = await editor(t);
  vm.budgetId.value = 1;
  vm.manual.sender = 'mail@example.org';
  vm.manual.seller_id = 'L1';
  assert.ok(!vm.ready.value);
  vm.manual.order_reference = '  PO-001  ';
  await nextTick();
  assert.ok(vm.ready.value);
  await vm.test();
  assert.equal(vm.trials.value.length, 1);
  vm.main.value = 'buyer_reference';
  await nextTick();
  assert.equal(vm.trials.value.length, 0);
  assert.equal(vm.body.value.order_reference, null);
  assert.ok(!vm.ready.value);
  vm.combine.value = true;
  assert.ok(!vm.ready.value);
  vm.manual.buyer_reference = 'BR-001';
  await vm.save();
  assert.deepEqual(calls.at(-1).body, { budget_id: 1, sender: 'mail@example.org', label: null,
    buyer_reference: 'BR-001', order_reference: 'PO-001', seller_id: 'L1', reservation_id: undefined });
});

test('a reservation only applies to its budget and active BT-10 condition', async t => {
  const { vm, calls } = await editor(t, { initialBudget: 1 });
  vm.main.value = 'buyer_reference';
  await vm.generate();
  const key = calls.at(-1).body.request_id;
  assert.equal(vm.body.value.reservation_id, key);
  vm.main.value = 'order_reference';
  assert.equal(vm.body.value.reservation_id, undefined);
  assert.equal(vm.body.value.buyer_reference, null);
  vm.main.value = 'buyer_reference';
  vm.budgetId.value = 2;
  await nextTick();
  assert.equal(vm.body.value.reservation_id, undefined);
  vm.budgetId.value = 1;
  await nextTick();
  await vm.generate();
  assert.equal(calls.filter(c => c.url.endsWith('buyer-reference')).length, 1);
  await vm.save();
  assert.equal(calls.at(-1).body.buyer_reference, 'KR-B1-0001');
  assert.equal(calls.at(-1).body.reservation_id, key);
});

test('invoice fields use original values and leave the mail sender and contact separate', async t => {
  const original = Object.freeze({ bestellnummer: 'NA', kundennummer: 'REF', lieferant_id: 'L1',
    kunde_kontakt_email: 'buyer@example.org', kunde_email: 'endpoint@example.org' });
  const { vm, calls, events } = await editor(t, { initialBudget: 1, source: original, sender: 'mail@example.org' });
  assert.deepEqual(vm.chosen.value, ['buyer_reference']);
  assert.equal(vm.body.value.sender, null);
  assert.equal(vm.contacts.value[0].value, 'buyer@example.org');
  await vm.test();
  assert.equal(calls.at(-1).body.example.sender, 'mail@example.org');
  assert.equal(calls.at(-1).body.example.seller_id, 'L1');
  assert.equal(calls.at(-1).body.seller_id, null);
  vm.chosen.value = ['sender', 'seller_id'];
  assert.ok(!vm.ready.value);
  vm.chosen.value.push('buyer_reference');
  await vm.save();
  assert.ok(events.some(([key]) => key === 'saved'));
  assert.equal(calls.at(-1).url, '/api/v1/inbox/rules/new');
  assert.equal(calls.at(-1).body.example.seller_id, 'L1');
  assert.equal(calls.at(-1).body.sender, 'mail@example.org');
  assert.equal(calls.at(-1).body.order_reference, null);
  assert.equal(calls.at(-1).body.seller_id, 'L1');
  assert.doesNotMatch(JSON.stringify(calls), /buyer@example|endpoint@example/);
});

test('legacy rules retain both conditions when disabled and never send presentation fields', () => {
  const expected = { label: 'Original', sender: 'mail@example.org', buyer_reference: 'A', order_reference: null,
    seller_id: null, version: 3, budget_id: 2, active: false };
  assert.deepEqual(rules.activationPayload({ ...expected, id: 'abc', active: true, budget_name: 'IT', generated: false }), expected);
});

const existing = { id: 'stored', label: 'Mobilfunk', version: 3, active: false, budget_id: 1,
  order_reference: 'PO-44', buyer_reference: 'ABC', seller_id: 'TK', sender: null,
  generated: false, budget_name: 'Telefon' };

test('editing preloads both conditions, previews the same ID and updates without activating', async t => {
  const { vm, calls } = await editor(t, { rule: existing });
  assert.equal(vm.changed.value, false);
  assert.equal(vm.budgetId.value, 1);
  assert.equal(vm.combine.value, true);
  vm.label.value = 'Privatfunk';
  vm.manual.order_reference = 'PO-55';
  vm.budgetId.value = 2;
  await vm.test();
  assert.equal(calls.at(-1).body.rule_id, existing.id);
  await vm.save();
  assert.equal(calls.at(-1).url, '/api/v1/inbox/rules/stored');
  assert.deepEqual(calls.at(-1).body, { budget_id: 2, sender: null, label: 'Privatfunk', seller_id: 'TK',
    order_reference: 'PO-55', buyer_reference: 'ABC', active: false, version: 3, reservation_id: undefined });
});

test('the issued ID stays bound when editing, and conflicts block saving until changed', async t => {
  const rule = { ...existing, generated: true, buyer_reference: 'KR-B1-0001' };
  const { vm, calls } = await editor(t, { rule });
  assert.equal(vm.bound, rule.buyer_reference);
  assert.equal(vm.main.value, 'buyer_reference');
  await vm.generate();
  assert.equal(calls.length, 1);
  vm.conflict.value = 'Die Käuferreferenz ist bereits vergeben.';
  await vm.save();
  assert.equal(calls.length, 1);
  vm.budgetId.value = null;
  await nextTick();
  assert.equal(vm.changed.value, true);
  assert.ok(!vm.ready.value);
  vm.budgetId.value = 2;
  await nextTick();
  assert.equal(vm.conflict.value, '');
  await vm.test();
  assert.equal(calls.at(-1).body.budget_id, 2);
  assert.equal(calls.at(-1).body.buyer_reference, rule.buyer_reference);
  await vm.save();
  assert.equal(calls.at(-1).body.buyer_reference, rule.buyer_reference);
  assert.equal(calls.at(-1).body.budget_id, 2);
  assert.equal(calls.at(-1).body.reservation_id, undefined);
});

test('directory search combines name, budget and technical references', () => {
  for (const q of ['Mobil B1', 'Telefon PO-44', 'BT-29 tk', 'abc']) {
    assert.deepEqual(rules.filterRules([existing], q), [existing]);
  }
  assert.deepEqual(rules.filterRules([existing], 'B2'), []);
});
