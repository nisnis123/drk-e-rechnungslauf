import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { createSSRApp, h } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as statuses from '../utils/invoiceStatus.ts';

const require = createRequire(import.meta.url);
function component(name) {
  const file = new URL(`../components/rechnungen/${name}.vue`, import.meta.url);
  const { descriptor } = parse(readFileSync(file, 'utf8'));
  const compiled = compileScript(descriptor, { id: name, inlineTemplate: true }).content;
  const js = ts.transpileModule(compiled, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {};
  new Function('require', 'exports', js)(path => {
    if (path === '~/utils/invoiceStatus') return statuses;
    if (path === './InvoiceStatusSymbol.vue') return { __esModule: true, default: component('InvoiceStatusSymbol') };
    return require(path);
  }, exports);
  return exports.default;
}
const Indicator = component('InvoiceStatusIndicator'), Legend = component('InvoiceStatusLegend');

test('every backend invoice status has a meaningful explanation and symbol', () => {
  const source = readFileSync(new URL('../../backend/models/invoice.py', import.meta.url), 'utf8').split('class Invoice(Base)')[0];
  const values = [...source.matchAll(/^ {4}\w+ = "([^"]+)"/gm)].map(match => match[1]);
  assert.ok(values.length > 20);
  for (const value of values) {
    const result = statuses.invoiceStatus(value);
    assert.notEqual(result.group, 'unknown', value);
    assert.ok(result.description.length > 30, value);
    assert.ok(statuses.invoiceStatusGroups[result.group].icon, value);
  }
  assert.equal(statuses.invoiceStatus('OUT_SENT_AWAITING_PAYMENT').group, 'waiting');
  assert.equal(statuses.invoiceStatus('PENDING_GL_APPROVAL').group, 'review');
  assert.equal(statuses.invoiceStatus('OUT_PAYMENT_REMINDER_2_SENT').group, 'attention');
});

test('archived payment and rejection remain distinguishable and unknown values stay neutral', () => {
  for (const [value, group] of [['PAID', 'paid'], ['rejected', 'rejected'], ['OUT_PAYMENT_RECEIVED_BOOKED', 'paid'], ['OUT_PROCESS_CLOSED', 'paid']]) {
    const result = statuses.invoiceStatus(value, true);
    assert.equal(result.group, group);
    assert.match(result.description, /archiviert/);
  }
  assert.equal(statuses.invoiceStatus('OUT_PROCESS_CLOSED', true).label, 'Bezahlt · archiviert');
  assert.equal(statuses.invoiceStatus('ASSIGNED', true).group, 'closed');
  for (const value of ['future-state', '__proto__', 'constructor', '']) assert.equal(statuses.invoiceStatus(value).group, 'unknown');
  assert.equal(statuses.invoiceStatus('bezahlt').group, 'paid');
  assert.equal(statuses.invoiceStatus('abgelehnt').group, 'rejected');
});

test('indicators have accessible names, unique explanation targets and escaped text', async () => {
  const html = await renderToString(createSSRApp({ render: () => h('div', [
    h(Indicator, { status: 'OUT_SENT_AWAITING_PAYMENT' }), h(Indicator, { status: '<script>unsafe</script>' }),
  ]) }));
  assert.match(html, /aria-label="Status: Versandt · Zahlung ausstehend\. Erklärung anzeigen\."/);
  assert.equal((html.match(/role="tooltip"/g) || []).length, 2);
  const targets = [...html.matchAll(/aria-controls="([^"]+)"/g)].map(match => match[1]);
  assert.equal(new Set(targets).size, 2);
  for (const target of targets) assert.ok(html.includes(`id="${target}"`));
  assert.match(html, /popover="auto"/);
  assert.match(html, /&lt;script&gt;unsafe&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /class="print-status"/);
});

test('legends explain the groups for each invoice direction', async () => {
  const incoming = await renderToString(createSSRApp(Legend, { direction: 'incoming' }));
  const outgoing = await renderToString(createSSRApp(Legend, { direction: 'outgoing' }));
  for (const html of [incoming, outgoing]) {
    assert.match(html, /Legende der Rechnungsstatus/);
    assert.match(html, /In Prüfung/); assert.match(html, /Bezahlt/); assert.match(html, /Abgelehnt/);
    assert.doesNotMatch(html, /Erklärung: Symbol|legend-heading/);
  }
  assert.match(outgoing, /Zahlung ausstehend/); assert.match(outgoing, /Entwurf/);
  assert.doesNotMatch(incoming, /Zahlung ausstehend/);
});
