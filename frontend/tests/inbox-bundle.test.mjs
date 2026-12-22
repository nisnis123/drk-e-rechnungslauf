import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { compileScript, parse } from '@vue/compiler-sfc';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import { createSSRApp, effectScope, nextTick, reactive } from 'vue';
import { attachmentCase } from '../local/attachmentCases.ts';
import { destinations, folders, initialPlan, moveFile } from '../utils/inboxFolders.ts';

const require = createRequire(import.meta.url);
const source = readFileSync(new URL('../components/InboxAttachmentDialog.vue', import.meta.url), 'utf8');
function component(inlineTemplate) {
  const script = compileScript(parse(source).descriptor, { id: 'mail-files', inlineTemplate }).content;
  const js = ts.transpileModule(script, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ESNext } }).outputText;
  const exports = {};
  new Function('require', 'exports', 'requestAnimationFrame', js)(name => {
    if (name === 'vue' && !inlineTemplate) return { ...require('vue'), onMounted() {}, onBeforeUnmount() {} };
    return require(name.startsWith('~/') ? '../' + name.slice(2) + '.ts' : name);
  }, exports, () => 0);
  return exports.default;
}

function setup(t, files) {
  const events = [];
  const scope = effectScope();
  t.after(() => scope.stop());
  const props = reactive({ files });
  const state = scope.run(() => component(false).setup(props, { emit: (...args) => events.push(args), expose() {} }));
  return { events, state, props };
}
async function render(files) {
  const app = createSSRApp(component(true), { files });
  app.component('AppIcon', { render: () => null });
  app.component('InboxAttachmentPreview', { render: () => null });
  return renderToString(app);
}

test('PDF/A warning stays visible, only the simple PDF is movable, confirm is explicit', async t => {
  const files = attachmentCase(0);
  const [main, extra] = files.pending;
  const { events, state } = setup(t, files);
  assert.deepEqual(state.plan.value, { [main.id]: main.id, [extra.id]: main.id });
  assert.equal(state.movable(main), false);
  assert.equal(state.movable(extra), true);
  assert.deepEqual(events, []);
  state.move(extra.id, extra.id);
  assert.deepEqual(events, []);
  state.submit();
  assert.deepEqual(events, [['resolve', { [main.id]: main.id, [extra.id]: extra.id }]]);
  const html = await render(files);
  assert.match(html, /Rechnungs-XML ist gültig/);
  assert.match(html, /PDF\/A-Vorgaben nicht/);
  assert.match(html, /1 Vorgang · 1 Anlage/);
});

test('three independent invoices, four unassigned PDFs, dropped PDFs can move again or split off', t => {
  const files = attachmentCase(7);
  const { events, state } = setup(t, files);
  const [a, b, c] = files.targets;
  const [first, second, third, fourth] = files.pending;
  assert.equal(state.view.value.count, 3);
  assert.equal(state.view.value.remaining, 4);
  state.submit();
  const drag = { pointerId: 1, isPrimary: true, button: 0, clientX: 10, clientY: 10 };
  const moved = { ...drag, clientY: 100 };
  const zone = { dataset: { folder: b.id } };
  state.dialog.value = {
    setPointerCapture() {}, querySelectorAll: () => [], contains: () => true,
    ownerDocument: { elementFromPoint: () => ({ closest: () => zone }) },
  };
  assert.deepEqual(destinations(files, state.plan.value, first.id), [a, b, c]);
  state.drop(moved);
  assert.equal(state.view.value.remaining, 4);
  state.startDrag(drag, first);
  state.track(moved);
  assert.equal(state.over.value, b.id);
  state.drop(moved);
  assert.equal(state.plan.value[first.id], b.id);
  assert.equal(state.dragging.value, '');
  state.startDrag(drag, first);
  zone.dataset.folder = a.id;
  state.track(moved);
  state.drop(moved);
  state.move(second.id, b.id);
  state.move(third.id, a.id);
  state.move(fourth.id, c.id);
  assert.equal(state.view.value.attachments, 4);
  assert.equal(state.view.value.remaining, 0);
  state.startDrag(drag, fourth);
  zone.dataset = { separate: '' };
  state.track(moved);
  state.drop(moved);
  assert.equal(state.view.value.count, 4);
  assert.equal(state.view.value.attachments, 3);
  assert.deepEqual(events, []);
  state.submit();
  assert.deepEqual(events, [['resolve', { [first.id]: a.id, [second.id]: b.id, [third.id]: a.id, [fourth.id]: fourth.id }]]);
});

test('two unstructured PDFs can be grouped in either direction without cycles', () => {
  const files = attachmentCase(2);
  const [a, b] = files.pending.map(f => f.id);
  const plan = moveFile(files, initialPlan(files), a, b);
  assert.deepEqual(plan, { [a]: b, [b]: b });
  assert.equal(moveFile(files, plan, b, a), plan);
  assert.equal(moveFile(files, plan, a, 'foreign'), plan);
  const separate = moveFile(files, plan, a, a);
  assert.deepEqual(moveFile(files, separate, b, a), { [a]: a, [b]: a });
});

test('moving an own PDF with attached files preserves a flat plan', () => {
  const files = attachmentCase(6);
  const main = files.targets[0].id;
  const [a, b] = files.pending.map(f => f.id);
  let plan = moveFile(files, initialPlan(files), a, a);
  plan = moveFile(files, plan, b, a);
  assert.equal(folders(files, plan).count, 2);
  assert.deepEqual(moveFile(files, plan, a, main), initialPlan(files));
  assert.equal(moveFile(files, plan, main, a), plan);
});

test('matching XML stays in the invoice folder and never appears in editable assignments', async () => {
  const files = attachmentCase(3);
  const plan = initialPlan(files);
  const xml = files.companions[0];
  const view = folders(files, plan);
  assert.equal(view.total, 3);
  assert.equal(view.count, 1);
  assert.equal(view.attachments, 1);
  assert.equal(view.groups[0].items[1].id, xml.id);
  assert.equal(moveFile(files, plan, xml.id, xml.id), plan);
  assert.match(await render(files), /Gleiche Rechnung/);
});

test('technical failures never become targets, retry refreshes the proposal', async t => {
  const files = attachmentCase(5);
  const { events, state, props } = setup(t, files);
  assert.match(await render(files), /Erneut prüfen/);
  assert.equal(state.view.value.remaining, 1);
  assert.equal(state.movable(files.pending[0]), false);
  assert.deepEqual(destinations(files, state.plan.value, files.pending[0].id), []);
  state.submit();
  assert.deepEqual(events, []);
  props.files = attachmentCase(5, true);
  await nextTick();
  assert.equal(state.view.value.attachments, 1);
});

test('a busy dialog cannot resolve or dismiss, manual choices survive a refreshed proposal', async t => {
  const { events, state, props } = setup(t, attachmentCase(4));
  const id = props.files.pending[0].id;
  state.move(id, id);
  props.files = attachmentCase(4);
  await nextTick();
  assert.equal(state.plan.value[id], id);
  props.busy = true;
  state.submit();
  state.dismiss();
  assert.deepEqual(events, []);
});
