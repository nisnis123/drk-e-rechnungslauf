import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { compileScript, parse } from '@vue/compiler-sfc';
import { renderToString } from '@vue/server-renderer';
import * as vue from 'vue';
import { computed, createSSRApp, effectScope, h, reactive, ref, watch } from 'vue';
import ts from 'typescript';
import * as display from '../utils/invoiceDisplay.ts';
import * as duplicates from '../utils/invoiceDuplicates.ts';
import { duplicateBlocked, duplicateInput, hitLabels, lineComparison, suggestedDuplicateReason } from '../utils/invoiceDuplicates.ts';

const incoming = { id: 'current', created_at: '2026-12-16T12:00:00' };
const current = { invoice_number: 'DUB-102', supplier_name: 'Nordlicht GmbH', amount: '119.00',
  currency: 'EUR', invoice_date: '2026-10-20', order: '123' };
const original = { ...current, id: 'prior', evidence: 'supplier', status: 'open' };

test('opening a comparison shows all accessible matches immediately and leaves list notices collapsed', async () => {
  const file = readFileSync(new URL('../components/rechnungen/DuplicateNotice.vue', import.meta.url), 'utf8');
  const script = compileScript(parse(file).descriptor, { id: 'duplicate-comparison', inlineTemplate: true });
  const code = ts.transpileModule(script.content, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  new Function('require', 'exports', 'computed', 'ref', 'watch', code)(
    name => name === 'vue' ? vue : name === '~/utils/invoiceDisplay' ? display : duplicates,
    exports, computed, ref, watch);
  const render = props => {
    const app = createSSRApp(exports.default, props);
    app.component('AppIcon', { render: () => null });
    app.component('NuxtLink', { render: () => null });
    return renderToString(app);
  };
  const report = { current, choices: [], matches: [{ ...original, status: 'rejected' }], blocked: true };
  assert.doesNotMatch(await render({ report }), /<table/);
  const html = await render({ report, initiallyExpanded: true, documents: [{ ...original, id: 'second', filename: 'Eingang.xml' }] });
  assert.equal(html.split('<table').length - 1, 2);
  assert.match(html, /Abgelehnt.*Aktuell.*Vergleich.*Eingang.xml/s);
  const restricted = await render({ initiallyExpanded: true, report: { ...report, matches: [], restricted: true } });
  assert.match(restricted, /außerhalb Ihres Zugriffsbereichs/);
  assert.doesNotMatch(restricted, /<table|DUB-102/);
});

test('intake keeps its legend while checking and only offers actions for a hit or failure', async () => {
  const file = readFileSync(new URL('../components/rechnungen/IntakeDuplicateNotice.vue', import.meta.url), 'utf8');
  const script = compileScript(parse(file).descriptor, { id: 'intake-check', inlineTemplate: true });
  const code = ts.transpileModule(script.content, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports = {};
  new Function('require', 'exports', 'computed', 'ref', 'watch', 'nextTick', code)(
    name => name === 'vue' ? vue : { hitLabels }, exports, computed, ref, watch, vue.nextTick);
  const render = props => {
    const app = createSSRApp({ render: () => h(exports.default, props, () => 'Pflichtfeld') });
    app.component('AppIcon', { render: () => null });
    app.component('RechnungenInvoiceWorkflowDialog', { render: () => null });
    app.component('RechnungenDuplicateNotice', { render: () => null });
    return renderToString(app);
  };
  const report = { matches: [{ ...original, status: 'paid' }], blocked: true };
  const clear = await render({ report: null });
  assert.match(clear, /Pflichtfeld/);
  assert.doesNotMatch(clear, /<button/);
  assert.equal(await render({ pending: true }), clear);
  assert.equal(await render({ pending: true, report }), clear);
  const hit = await render({ report });
  assert.match(hit, /aria-haspopup="dialog"/);
  assert.match(hit, /Mögliche Dublette.*Bereits bezahlt.*DUB-102.*Speichern gesperrt/s);
  assert.match(await render({ documents: [{ ...original, status: 'assigned' }] }), /Im Posteingang/);
  assert.match(await render({ failed: true }), /Dublettenprüfung fehlgeschlagen.*Erneut prüfen/s);
  const resolved = await render({ report, modelValue: { kind: 'independent' } });
  assert.match(resolved, /Treffer geprüft/);
  assert.doesNotMatch(resolved, /Speichern gesperrt/);
});

test('duplicate reasons identify the original invoice, the evidence and its payment state', () => {
  const paid = { ...original, evidence: 'file', status: 'paid', payment_date: '2026-10-26' };
  const reason = suggestedDuplicateReason({ current: {}, matches: [paid] }, [], incoming);
  assert.match(reason, /DUB-102 von Nordlicht GmbH \(119,00 EUR\)/);
  assert.match(reason, /Dateiinhalt ist identisch/);
  assert.match(reason, /am 26.10.2026 bezahlt/);
  const mixed = suggestedDuplicateReason({ current, matches: [{ ...original, lines: 4, line_match: null }] }, [], incoming);
  assert.match(mixed, /Lieferant, Rechnungsnummer, Rechnungsdatum und Bruttobetrag stimmen überein/);
  assert.match(mixed, /in Bearbeitung/);
  const long = { ...paid, supplier_name: 'X'.repeat(255), invoice_number: 'N'.repeat(100) };
  assert.ok(suggestedDuplicateReason({ current, matches: [long] }, [], incoming).length <= 500);
});

test('incomplete, conflicting, rejected, restricted or ambiguous hits need a manual reason', () => {
  for (const change of [{ evidence: 'domain' }, { evidence: 'positions' }, { evidence: 'reference' },
    { status: 'rejected', evidence: 'file' }, { amount: '199.00' }, { invoice_date: null },
    { order: '124' }, { currency: 'USD' }, { line_match: { current: 3, other: 3, equal: 2 } }]) {
    assert.equal(suggestedDuplicateReason({ current, matches: [{ ...original, ...change }] }, [], incoming), '');
  }
  assert.equal(suggestedDuplicateReason({ current, matches: [original], restricted: true }, [], incoming), '');
  assert.equal(suggestedDuplicateReason({ current, matches: [original, original] }, [], incoming), '');
});

test('only a later identical copy of an open attachment gets an inbox reason', () => {
  const first = { id: 'first', created_at: '2026-12-15T12:00:00', evidence: 'file', status: 'assigned', filename: 'Beleg.pdf' };
  assert.match(suggestedDuplicateReason(null, [first], incoming), /identisch.*Beleg.pdf.*15.12.2026/);
  for (const change of [{ status: 'ignored' }, { id: incoming.id }, { created_at: '2026-12-17T00:00:00' }, { evidence: 'domain' }]) {
    assert.equal(suggestedDuplicateReason(null, [{ ...first, ...change }], incoming), '');
  }
});

test('only an allowed decision with a reason for the current matches enables intake', () => {
  const report = { fingerprint: 'new', blocked: true, choices: ['retry', 'correction'] };
  const decision = { fingerprint: 'new', kind: 'retry', reason: 'Grund der Ablehnung beseitigt' };
  assert.equal(duplicateBlocked(report), true);
  assert.equal(duplicateBlocked(report, { ...decision, fingerprint: 'old' }), true);
  assert.equal(duplicateBlocked(report, { ...decision, reason: '   kurz    ' }), true);
  assert.equal(duplicateBlocked(report, { ...decision, kind: 'independent' }), true);
  assert.equal(duplicateBlocked(report, decision), false);
  assert.equal(duplicateBlocked({ ...report, blocked: false }), false);
  assert.equal(duplicateBlocked(null), false);
});

test('probe sends only comparison data, including nested XML and compact line evidence', () => {
  const fields = { notes: 'Privat', amount: '1,19', invoice_number: '23/2027', iban: 'private' };
  const input = duplicateInput(fields, { original_hashes: ['pdf','xml'], line_keys: ['key'],
    metadata: { bestellnummer: 'PO', lieferant_id: 'L' } }, { document_id: 'mail' });
  assert.equal(input.iban, undefined);
  assert.equal(input.notes, undefined);
  assert.deepEqual(input.hashes, ['pdf','xml']);
  assert.deepEqual(input.lines, ['key']);
  assert.equal(input.order, 'PO');
  assert.equal(input.seller, 'L');
  assert.equal(input.document_id, 'mail');
  assert.match(lineComparison({}), /Kein beidseitiger/);
  assert.match(lineComparison({ line_match: { current: 3, other: 3, common: 3, equal: 2, changed_labels: ['Stifte'] } }), /2 unverändert · 1 mit abweichenden Angaben \(Stifte\)/);
});

test('late answers cannot overwrite the latest result and an edit invalidates review immediately', async t => {
  const code = ts.transpileModule(readFileSync(new URL('../composables/useDuplicateCheck.ts', import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const calls = [], timers = [], exports = {};
  const checkDuplicates = (_, opts) => new Promise(resolve => calls.push({ resolve, opts }));
  const globals = { computed, reactive, ref, watch,
    setTimeout: fn => timers.push(fn), clearTimeout() {} };
  new Function('require','exports',...Object.keys(globals),code)(
    name => name === 'ofetch' ? { $fetch: checkDuplicates } : { duplicateBlocked }, exports, ...Object.values(globals));
  const scope = effectScope();
  t.after(() => scope.stop());
  const form = reactive({ invoice_number: 'first', notes: '' });
  const result = scope.run(() => exports.useDuplicateCheck(() => duplicateInput(form)));
  const late = timers.shift()();
  form.invoice_number = 'second';
  const recent = timers.shift()();
  assert.ok(calls[0].opts.signal.aborted);
  calls[1].resolve({ report: { fingerprint: 'second', blocked: true, choices: ['retry'] }, documents: [] });
  await recent;
  calls[0].resolve({ report: null, documents: [] });
  await late;
  assert.equal(result.report.fingerprint, 'second');
  result.decision = { fingerprint: 'second', kind: 'retry', reason: 'Beleg erneut geprüft' };
  form.notes = 'Unrelated';
  assert.equal(result.blocked, false);
  form.invoice_number = 'third';
  assert.equal(result.decision, null);
  assert.equal(result.blocked, true);
});
