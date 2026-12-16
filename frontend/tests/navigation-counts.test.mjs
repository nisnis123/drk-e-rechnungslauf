import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { compileScript, parse } from '@vue/compiler-sfc';
import ts from 'typescript';
import { computed, effectScope, nextTick, reactive, ref, watch } from 'vue';

const source = readFileSync(new URL('../composables/useNavigationCounts.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function setup(t) {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const document = new EventTarget();
  const user = ref({ id: 'alice' });
  const access = ref({ permissions: ['invoice.read'] });
  const calls = [];
  function fetchCounts(url, options) {
    const call = Promise.withResolvers();
    calls.push({ ...call, url, signal: options.signal });
    return call.promise;
  }
  let unmount, updates;
  const globals = {
    computed, watch, ref, document,
    useAuth: () => ({ user }),
    useAccess: () => ({ access, can: permission => access.value.permissions.includes(permission) }),
    provide: (_, actions) => { updates = actions; },
    inject: () => updates,
    onMounted: callback => callback(),
    onBeforeUnmount: callback => { unmount = callback; },
  };
  const exports = {};
  new Function('require', 'exports', ...Object.keys(globals), compiled)(
    () => ({ $fetch: fetchCounts }), exports, ...Object.values(globals));
  const scope = effectScope();
  const counts = scope.run(exports.useNavigationCounts);
  function close() { scope.stop(); unmount(); }
  t.after(close);
  function hidden(value) { document.hidden = value; document.dispatchEvent(new Event('visibilitychange')); }
  return { counts, access, user, calls, updates: exports.useNavigationUpdates(), hidden, close };
}

function inboxPage(t, h, fetcher, duplicates = { blocked: false, refresh() {} }) {
  const file = readFileSync(new URL('../pages/posteingang.vue', import.meta.url), 'utf8');
  const { content } = compileScript(parse(file).descriptor, { id: 'inbox-menu-test' });
  const script = ts.transpileModule(content, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  const globals = {
    ref, watch, computed, nextTick, reactive, onMounted() {}, onBeforeUnmount() {}, definePageMeta() {},
    useAccess: () => ({ can: () => true }), useRoute: () => ({ query: {} }),
    useIncomingRequirements: () => ({ apiError: String, fieldErrors: reactive({}) }),
    useActivity: () => ({ begin: () => ({ finish() {} }) }),
    useDuplicateCheck: () => duplicates,
    useNavigationUpdates: () => h.updates, $fetch: fetcher,
  };
  const require = createRequire(import.meta.url);
  new Function('require', 'exports', ...Object.keys(globals), script)(
    name => require(name.startsWith('~/') ? '../' + name.slice(2) + '.ts' : name), exports, ...Object.values(globals));
  const scope = effectScope();
  t.after(() => scope.stop());
  return scope.run(() => exports.default.setup({}, { expose() {} }));
}

test('the inbox suggests a reason only for current results and never overwrites edits', async t => {
  const h = setup(t);
  const duplicates = reactive({ documents: [], report: { current: {}, matches: [
    { evidence: 'file', status: 'paid', invoice_number: 'DUB-101' },
  ] } });
  const sent = [];
  const page = inboxPage(t, h, async (url, options) => {
    if (url.endsWith('/ignore')) sent.push(options.body);
    return { items: [], groups: [], total: 0 };
  }, duplicates);
  page.selected.value = { id: 'doc', version: 3 };
  page.preview.value = { structured: true, suggested: {} };
  const suggested = page.ignoreReason.value;
  assert.match(suggested, /DUB-101.*bezahlt/);
  duplicates.pending = true;
  assert.equal(page.ignoreReason.value, '');
  duplicates.pending = false;
  assert.equal(page.ignoreReason.value, suggested);
  page.ignoreReason.value = '';
  assert.equal(page.ignoreReason.value, '');
  page.ignoreReason.value = 'Eigene Begründung';
  duplicates.report = null;
  assert.equal(page.ignoreReason.value, 'Eigene Begründung');
  assert.equal(sent.length, 0);
  await page.ignore();
  assert.deepEqual(sent, [{ version: 3, reason: 'Eigene Begründung' }]);
  assert.equal(h.counts.value.inbox, 0);
});

test('marking duplicates updates the menu in the same list load, even during a stale poll', async t => {
  const h = setup(t);
  let open = 2;
  const page = inboxPage(t, h, async (url, options) => {
    if (url.endsWith('/ignore')) {
      assert.equal(options.method, 'POST');
      open--;
      return {};
    }
    if (url.endsWith('/unassigned-invoices')) return { items: [], total: 0 };
    assert.ok(url.endsWith('/documents') && options.query.group_by_mail);
    return { items: [], groups: [], total: options.query.state === 'open' ? open : 42 };
  });
  await page.load();
  assert.equal(h.counts.value.inbox, 2);
  for (const remaining of [1, 0]) {
    page.selected.value = { id: String(remaining), version: 1 };
    page.ignoreReason.value = 'Dublette';
    await page.ignore();
    assert.equal(page.error.value, '');
    assert.equal(h.counts.value.inbox, remaining);
  }
  page.state.value = 'all';
  await page.load();
  assert.equal(page.total.value, 42);
  assert.equal(h.counts.value.inbox, 0);
  h.calls[0].resolve({ tasks: 4, inbox: 2 });
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 4, inbox: 0 });
});

test('refreshes after edits and while visible, pauses when hidden and recovers after failure', async t => {
  const h = setup(t);
  assert.equal(h.calls[0].url, '/api/v1/workspace/counts');
  h.calls[0].resolve({ tasks: 1, inbox: 2 });
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 1, inbox: 2 });
  h.updates.refresh();
  h.calls[1].resolve({ tasks: 0, inbox: 1 });
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 0, inbox: 1 });
  t.mock.timers.tick(60_000);
  h.calls[2].resolve({ tasks: 0, inbox: 0 });
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 0, inbox: 0 });
  h.hidden(true);
  t.mock.timers.tick(120_000);
  assert.equal(h.calls.length, 3);
  h.hidden(false);
  h.calls[3].reject(new Error('offline'));
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 0, inbox: 0 });
  t.mock.timers.tick(60_000);
  h.calls[4].resolve({ tasks: 3, inbox: 2 });
  await nextTick();
  assert.deepEqual(h.counts.value, { tasks: 3, inbox: 2 });
});

test('revocation, account changes and unmount discard stale requests and clear timers', async t => {
  const h = setup(t);
  h.access.value.permissions = [];
  await nextTick();
  assert.ok(h.calls[0].signal.aborted);
  h.calls[0].resolve({ tasks: 99, inbox: 12 });
  await nextTick();
  assert.equal(h.counts.value, undefined);
  t.mock.timers.tick(120_000);
  assert.equal(h.calls.length, 1);
  h.access.value.permissions = ['invoice.read'];
  await nextTick();
  h.calls[1].resolve({ tasks: 1, inbox: 1 });
  await nextTick();
  h.user.value = { id: 'bob' };
  await nextTick();
  assert.equal(h.counts.value, undefined);
  h.close();
  assert.ok(h.calls[2].signal.aborted);
  h.hidden(false);
  t.mock.timers.tick(120_000);
  assert.equal(h.calls.length, 3);
});
