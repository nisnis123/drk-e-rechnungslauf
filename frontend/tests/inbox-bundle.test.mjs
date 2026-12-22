import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { compileScript, parse } from '@vue/compiler-sfc';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import { computed, createSSRApp, effectScope, ref, watch } from 'vue';

const require = createRequire(import.meta.url);
const source = readFileSync(new URL('../components/InboxAttachmentBundle.vue', import.meta.url), 'utf8');
function component(inlineTemplate) {
  const script = compileScript(parse(source).descriptor, { id: 'mail-files', inlineTemplate }).content;
  const js = ts.transpileModule(script, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ESNext } }).outputText;
  const exports = {};
  new Function('require', 'exports', 'computed', 'ref', 'watch', js)(
    name => require(name.startsWith('~/') ? '../' + name.slice(2) + '.ts' : name), exports, computed, ref, watch);
  return exports.default;
}

const invoice = { id: 'main', kind: 'zugferd', filename: 'Rechnung.pdf', role: 'primary', evidence: [] };
const extra = { id: 'extra', kind: 'pdf', filename: 'Lieferschein.pdf', version: 1 };
const props = (main, pending) => ({
  bundle: { can_resolve: true, needs_review: true, originals: [main], pending, targets: [main, extra] },
  selectedId: main.id,
});

test('one proposed PDF stays editable and requires explicit confirmation', t => {
  const events = [];
  const scope = effectScope();
  t.after(() => scope.stop());
  const state = scope.run(() => component(false).setup(props(invoice, [{ ...extra, suggested_target_id: invoice.id }]),
    { emit: (...args) => events.push(args), expose() {} }));
  assert.equal(state.assignments.value.extra, invoice.id);
  assert.deepEqual(events, []);
  state.assignments.value.extra = extra.id;
  state.submit();
  assert.deepEqual(events, [['resolve', { extra: 'extra' }]]);
});

test('a PDF can target an invoice needing review while that invoice remains independent', async () => {
  const main = { ...invoice, kind: 'uncertain' };
  const app = createSSRApp(component(true), props(main, [main, extra]));
  app.component('InboxDocumentPreview', { render: () => null });
  const html = await renderToString(app);
  assert.equal(html.match(/<select/g)?.length, 1);
  assert.match(html, /Anlage zu Rechnung.pdf · Prüfung offen/);
  assert.match(html, /Diese Datei kann selbst keine Anlage sein/);
  assert.match(html, /1 Entscheidung fehlt/);
});

test('a PDF/A warning remains visible alongside the proposed attachment', async () => {
  const main = { ...invoice, kind: 'uncertain', validation_report: { xml_valid: true, pdfa_valid: false } };
  const app = createSSRApp(component(true), props(main, [main, { ...extra, suggested_target_id: main.id }]));
  app.component('InboxDocumentPreview', { render: () => null });
  const html = await renderToString(app);
  assert.match(html, /Rechnungs-XML ist gültig/);
  assert.match(html, /PDF\/A-Vorgaben nicht/);
  assert.match(html, /Vorausgewählt/);
  assert.match(html, /Alle Anhänge eingeordnet/);
});

test('failed checks offer retry and leave the decision open', async () => {
  const app = createSSRApp(component(true), props(invoice, [{ ...extra, kind: 'uncertain', can_retry: true }]));
  app.component('InboxDocumentPreview', { render: () => null });
  const html = await renderToString(app);
  assert.match(html, /Erneut prüfen/);
  assert.doesNotMatch(html, /<select/);
  assert.match(html, /1 Entscheidung fehlt/);
});
