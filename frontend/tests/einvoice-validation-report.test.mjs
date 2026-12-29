import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import { computed, createSSRApp, h } from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as guidance from '../utils/eInvoiceGuidance.ts';

const require = createRequire(import.meta.url);
const { descriptor } = parse(readFileSync(new URL('../components/EInvoiceValidationReport.vue', import.meta.url), 'utf8'));
const script = compileScript(descriptor, { id: 'validation-report', inlineTemplate: true }).content;
const compiled = ts.transpileModule(script, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const exports = {};
new Function('require', 'exports', 'computed', compiled)(specifier =>
  specifier === '~/utils/eInvoiceGuidance' ? guidance : require(specifier), exports, computed);

const report = { status: 'ungueltig', scope: 'hybrid_pdf', xml_valid: true, pdfa_valid: false,
  engine: 'Mustang', embedded_xml_report: { status: 'gueltig', scope: 'xml', xml_valid: true,
    engine: 'Mustang', rules_version: 'Synthetic rules', input_sha256: 'a'.repeat(64) },
  issues: [{ severity: 'error', code: 'PDF_A_XMP_MISSING', message: 'Invalid XMP Metadata not found' },
    { severity: 'error', code: 'PDF_XML_EMBEDDING_INVALID', message: 'XML could not be extracted' }] };

async function render(props) {
  const app = createSSRApp(exports.default, props);
  app.component('AppIcon', { props: ['name'], render() { return h('svg', { 'data-icon': this.name }); } });
  return renderToString(app);
}

test('incoming packaging failures show manual review, separate XML proof and no retry loop', async () => {
  for (const compact of [false, true]) {
    const html = await render({ report, compact });
    assert.match(html, /invoice-validation--warning/);
    assert.match(html, /Grundlage der manuellen Prüfung/);
    assert.match(html, /Separate XML-Prüfung/);
    assert.match(html, /Technische Prüfung bestanden/);
    assert.match(html, /Nicht bestätigt/);
    assert.ok(html.includes('a'.repeat(64)));
    assert.doesNotMatch(html, /Bitte erneut versuchen/);
  }
});

test('outgoing packaging failures remain errors and require regenerated shipping documents', async () => {
  const html = await render({ report, context: 'outgoing' });
  assert.match(html, /invoice-validation--error/);
  assert.match(html, /Versanddokumente erneut/);
  assert.doesNotMatch(html, /um die Rechnung zu erfassen/);
});

test('technical failures keep the retry instruction and never promise manual intake', async () => {
  const html = await render({ report: { ...report, status: 'fehler', xml_valid: false } });
  assert.match(html, /Die Prüfung konnte nicht abgeschlossen werden/);
  assert.match(html, /bleibt die Erfassung gesperrt/);
  assert.doesNotMatch(html, /So kann die Rechnung erfasst werden/);
});

test('incoming PDF/A-only defects are blue information, preserving the original technical findings', async () => {
  const pure = { ...report, profile: 'urn:cen.eu:en16931:2017', partial_profile: false, embedded_xml_report: null,
    issues: [{ severity: 'information', code: 'BR-DE-21' }, { severity: 'information', code: 'BR-DE-15' },
      { severity: 'error', code: 'PDF_A_FONT_NOT_EMBEDDED' }] };
  const html = await render({ report: pure, compact: true });
  assert.match(html, /invoice-validation--info/);
  assert.match(html, /data-icon="info"/);
  assert.match(html, /3 Hinweise/);
  assert.match(html, /PDF_A_FONT_NOT_EMBEDDED/);
  assert.doesNotMatch(html, /Warnung|Fehler beheben|korrigierte Datei|PDF manuell prüfen/);
  assert.match(await render({ report: pure, context: 'outgoing' }), /invoice-validation--error/);
});
