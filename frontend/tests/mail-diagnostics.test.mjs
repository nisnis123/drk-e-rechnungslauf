import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { parse, compileScript } from '@vue/compiler-sfc';
import * as vue from 'vue';
import ts from 'typescript';
import * as support from '../utils/supportReference.ts';

const id = 'acc931c7-7038-40d1-8423-d91e6f06970a';
const renderer = vue.createRenderer({
  createComment: () => ({}), insert() {}, remove() {}, parentNode: () => null, nextSibling: () => null,
});

function mount(t, file, fetcher, props = {}) {
  const descriptor = parse(readFileSync(new URL('../' + file, import.meta.url), 'utf8')).descriptor;
  const source = compileScript(descriptor, { id: file }).content;
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ESNext } }).outputText;
  const globals = { ref: vue.ref, onMounted: vue.onMounted, onBeforeUnmount: vue.onBeforeUnmount, watch: vue.watch,
    definePageMeta() {}, $fetch: fetcher };
  const mod = {};
  new Function('require', 'exports', ...Object.keys(globals), code)(
    name => name === 'vue' ? vue : support, mod, ...Object.values(globals));
  const child = vue.ref();
  const component = { ...mod.default, render: () => null };
  const app = renderer.createApp({ setup: () => () => vue.h(component, { ...props, ref: child }) });
  app.mount({});
  t.after(() => app.unmount());
  return child.value.$.setupState;
}

test('the outbox searches all states by exact reference and resets the filter', async t => {
  const queries = [];
  const page = mount(t, 'pages/versand.vue', async (url, options) => {
    queries.push(options.query);
    return { items: [], total: 0 };
  });
  await vue.nextTick();
  page.searchBy = 'request_id';
  page.reference = 'incomplete';
  await page.search();
  assert.equal(queries.length, 1);
  page.reference = id;
  await page.search();
  assert.deepEqual(queries.at(-1), { skip: 0, state: 'all', request_id: id });
  page.searchBy = 'mail_id';
  await page.search();
  assert.deepEqual(queries.at(-1), { skip: 0, state: 'all', mail_id: id });
  page.reference = '';
  await page.search();
  assert.deepEqual(queries.at(-1), { skip: 0, state: 'open' });
});

test('enabling and viewing require separate reasons, closing or expiry clears the detail', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: Date.UTC(2026, 11, 13, 12) });
  const calls = [];
  const props = vue.reactive({ mailId: id, until: null, onChange: value => { props.until = value; } });
  const form = mount(t, 'components/MailDiagnostics.vue', async (url, options) => {
    calls.push([url, options.body.reason]);
    assert.equal(options.method, 'POST');
    assert.equal(options.retry, 0);
    return { expires_at: '2026-12-13T12:15:00+00:00', entries: url.endsWith('view') ? [{ state: 'uncertain' }] : [] };
  }, props);
  form.panel = { open: true };
  form.reason = '  Supportfall TEST-42  ';
  await form.submit();
  await vue.nextTick();
  assert.equal(form.reason, '');
  assert.equal(props.until, '2026-12-13T12:15:00+00:00');
  await form.submit();
  assert.equal(calls.length, 1);
  form.reason = 'Zeitpunkt prüfen';
  await form.submit();
  const base = '/api/v1/mail-outbox/' + id + '/diagnostics/';
  assert.deepEqual(calls, [[base + 'enable', 'Supportfall TEST-42'], [base + 'view', 'Zeitpunkt prüfen']]);
  assert.equal(form.entries[0].state, 'uncertain');
  form.panel.open = false;
  form.onToggle();
  assert.equal(form.entries.length, 0);
  form.panel.open = true;
  form.reason = 'Erneut prüfen';
  await form.submit();
  t.mock.timers.tick(15 * 60 * 1000);
  assert.equal(form.entries.length, 0);
  assert.equal(props.until, null);
});

test('server errors expose the support reference for the affected request', () => {
  const headers = { 'X-Request-ID': id };
  assert.equal(support.supportReference({ response: new Response(null, { status: 500, headers }) }), ' Support-Referenz ' + id);
  assert.equal(support.supportReference({ response: new Response(null, { status: 422, headers }) }), '');
  assert.equal(support.supportReference(new Error()), '');
});
