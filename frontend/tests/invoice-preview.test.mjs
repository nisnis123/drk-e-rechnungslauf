import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parse, compileScript } from '@vue/compiler-sfc';
import * as vue from 'vue';
import { computed, createSSRApp, h, onBeforeUnmount, onServerPrefetch, ref, watch } from 'vue';
import * as bundle from '../types/inboxBundle.ts';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as monitoring from '../types/budgetMonitoring.ts';
import * as display from '../utils/invoiceDisplay.ts';
import * as preview from '../utils/inboxPreview.ts';

import * as invoiceIds from '../utils/invoiceIds.ts';
import * as workspace from '../utils/workspace.ts';

const require = createRequire(import.meta.url);
function loadPreview(name) {
  const file = new URL('../components/rechnungen/' + name, import.meta.url);
  const { descriptor } = parse(readFileSync(file, 'utf8'));
  const source = compileScript(descriptor, { id: name, inlineTemplate: true }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const exports = {};
  new Function('require', 'exports', 'computed', 'ref', compiled)(specifier => {
    if (specifier === './InvoicePositionTable.vue') return { __esModule: true, default: positionTable };
    if (specifier === '~/types/budgetMonitoring') return monitoring;
    if (specifier === '~/utils/invoiceDisplay') return display;
    if (specifier === '~/utils/invoiceIds') return invoiceIds;
    if (specifier === '~/utils/eInvoiceGuidance') return require('../utils/eInvoiceGuidance.ts');
    if (specifier === '~/utils/inboxPreview') return preview;
    return require(specifier);
  }, exports, computed, ref);
  return exports.default;
}
const positionTable = loadPreview('InvoicePositionTable.vue');
const documentPreview = loadPreview('InvoiceDocumentPreview.vue');
const outgoingPreview = loadPreview('OutgoingInvoicePositions.vue');
const render = (metadata, report = { status: 'gueltig' }, positionsOnly = false) => renderToString(createSSRApp(documentPreview, { metadata, report, positionsOnly }));

test('the original toolbar offers named actions and shows the PDF fallback only inside the PDF viewer', async () => {
  const component = loadPreview('OriginalPreview.vue');
  const toolbar = props => {
    const app = createSSRApp(component, { url: 'blob:demo', filename: 'Dokument', ...props });
    app.component('AppIcon', { render: () => null });
    app.component('RechnungenInvoiceWorkflowDialog', { render: () => null });
    return renderToString(app);
  };
  const xml = await toolbar({ pdf: false, structured: true, canReplace: true });
  assert.match(xml, /aria-label="Datei wechseln"/);
  assert.match(xml, /aria-label="Original herunterladen"/);
  assert.match(xml, /aria-label="Hinweise zum Original"/);
  assert.doesNotMatch(xml, /Vorschau|zum Download bereit|<object|Text erkennen/);
  const pdf = await toolbar({ pdf: true });
  assert.match(pdf, /<object.*PDF-Vorschau.*<\/object>/s);
  assert.doesNotMatch(pdf, /Datei wechseln/);
});

test('XML intake groups totals with positions and keeps payment, tax IDs and discounts in the form', async () => {
  const metadata = { rechnungsnummer: 'XML-17', waehrung: 'EUR', zahlbetrag: '112.00',
    gesamtbetrag_netto: '100.00', gesamt_umsatzsteuerbetrag: '19.00', gesamtbetrag_brutto: '119.00',
    posten: [{ beschreibung: 'Briefpapier', menge: '5', einheit: 'H87', einzelpreis_netto: '20.00' }],
    skontostaffeln: [{ tage: 14, prozent: '2' }], iban: 'Testkonto', ust_idnr: 'Test-ID' };
  const left = await renderToString(createSSRApp(positionTable, { metadata, showTotals: true }));
  assert.match(left, /Rechnungspositionen.*Briefpapier.*5 Stück.*20,00 EUR/s);
  assert.match(left, /<\/table>.*Gesamt netto.*100,00 EUR.*Umsatzsteuer.*19,00 EUR.*Gesamt brutto.*119,00 EUR.*Zahlbetrag.*112,00 EUR/s);
  assert.doesNotMatch(left, /XML-17|Testkonto|Test-ID|Skonto/);
  for (const positionsOnly of [false, true]) {
    const right = await renderToString(createSSRApp(documentPreview, { metadata, positionsOnly, hidePositions: true }));
    assert.doesNotMatch(right, /Rechnungspositionen|Briefpapier|keine ausgelesenen Positionen|Gesamt netto|Gesamt brutto|Zahlbetrag/);
    assert.match(right, /2 % Skonto/);
    if (!positionsOnly) assert.match(right, /XML-17.*Testkonto.*Test-ID/s);
  }
});

test('empty XML shows a missing positions notice once, retains explicit zeroes and invents no totals', async () => {
  const atOriginal = metadata => renderToString(createSSRApp(positionTable, { metadata, showTotals: true }));
  const empty = await atOriginal({});
  assert.match(empty, /keine ausgelesenen Positionen/);
  assert.doesNotMatch(empty, /<table|Gesamt netto|Zahlbetrag/);
  const partial = await atOriginal({ gesamtbetrag_brutto: '112.00', zahlbetrag: 0, waehrung: 'EUR' });
  assert.match(partial, /Gesamt netto.*Nicht hinterlegt.*112,00 EUR.*Zahlbetrag.*0,00 EUR/s);
});

test('XML positions show readable quantities while retaining exact prices and invoice facts', async () => {
  const html = await render({ rechnungsnummer: 'XML-42', rechnungsdatum: '2026-10-23',
    lieferant_name: 'Lieferant A', kunde_name: 'Verein B', waehrung: 'CHF',
    gesamtbetrag_netto: '125.00', gesamt_umsatzsteuerbetrag: '0.00',
    gesamtbetrag_brutto: '125.00', zahlbetrag: '125.00',
    posten: [
      { positionsnummer: 'A-1', beschreibung: 'Material', menge: '2.500000', einheit: 'H87',
        einzelpreis_netto: '50.000000', positions_gesamtpreis_netto: '125.00', umsatzsteuersatz: '0' },
      { positionsnummer: 'B-2', beschreibung: 'Feinmaterial', menge: '1',
        einzelpreis_netto: '0.001250', positions_gesamtpreis_netto: '0.00', umsatzsteuersatz: '0' },
    ] });
  for (const text of ['XML-42', '23.10.2026', 'Lieferant A', 'Verein B', 'Material', 'Feinmaterial',
    '2,5 Stück', '50,000000 CHF', '0,001250 CHF', '125,00 CHF']) assert.ok(html.includes(text), text);
  assert.ok(html.indexOf('</table>') < html.indexOf('<details'), 'Positions must be visible outside any closed disclosure');
  assert.doesNotMatch(html, /noch nicht vollständig technisch bestätigt/);
});

test('full and positions-only previews translate units and omit empty quantity decimals without altering imports', async () => {
  const metadata = { waehrung: 'EUR', posten: [
    { beschreibung: 'Leistung', menge: '1.0000', einheit: 'E48' },
    { beschreibung: 'Weitere Leistungen', menge: '3.0000', einheit: 'E48' },
    { beschreibung: 'Teilmenge', menge: '0.001250', einheit: 'KGM' },
    { beschreibung: 'Unbekannte Einheit', menge: '2.500000', einheit: 'ZZZ' },
    { beschreibung: 'Ohne Einheit', menge: '0.0000' },
    { beschreibung: 'Ohne Menge', einheit: 'H87' },
  ] };
  const original = structuredClone(metadata);
  for (const positionsOnly of [false, true]) {
    const html = await render(metadata, { status: 'gueltig' }, positionsOnly);
    for (const expected of ['1 Dienstleistungseinheit', '3 Dienstleistungseinheiten', '0,00125 kg', '2,5 ZZZ', 'Nicht hinterlegt Stück']) {
      assert.ok(html.includes(expected), expected);
    }
    assert.match(html, /<span>0<\/span>/);
    assert.doesNotMatch(html, /E48|1,0000|3,0000|0,0000/);
  }
  assert.deepEqual(metadata, original);
});

test('mail and full previews show item descriptions and discount alternatives outside closed details', async () => {
  const metadata = { waehrung: 'EUR', zahlbetrag: '99.00', faelligkeitsdatum: '2027-01-19',
    zahlungsbedingung_text: 'Belegnummer angeben\n#SKONTO#TAGE=14#PROZENT=2.00#BASISBETRAG=25.25#',
    skontostaffeln: [
      { tage: 14, prozent: '2.00', frist: '2027-01-03', basisbetrag: '25.25', abzug: '0.51', zahlbetrag: '98.49' },
      { tage: 20, prozent: '1.50', frist: '2027-01-09', abzug: '1.49', zahlbetrag: '97.51' },
    ],
    posten: [
      { artikelnummer: '00042', artikelname: '00042', beschreibung: 'Verpackung & Versand', menge: '1.000', einheit: 'XCT' },
      { artikelnummer: 'A23', artikelname: 'Material <Test>', beschreibung: 'Mehrweg', menge: '2', einheit: 'XCT' },
    ] };
  for (const positionsOnly of [false, true]) {
    const html = await render(metadata, { status: 'ungueltig' }, positionsOnly);
    const visible = html.split('<details')[0].replace(/<!--.*?-->/g, '');
    for (const expected of ['1 Karton', '2 Kartons', 'Verpackung &amp; Versand', 'Art.-Nr. 00042', 'Material &lt;Test&gt;',
      'Mehrweg', '2 % Skonto bis 03.01.2027', '14 Tage ab Rechnungsdatum', 'Basis 25,25 EUR', '0,51 EUR Abzug',
      '98,49 EUR', '1,5 % Skonto bis 09.01.2027', '97,51 EUR']) assert.ok(visible.includes(expected), expected);
    assert.equal(visible.split('00042').length, 2);
    if (!positionsOnly) {
      assert.match(visible, /99,00 EUR/);
      assert.match(visible, /19\.01\.2027/);
      assert.match(visible, /noch nicht vollständig technisch bestätigt/);
      assert.match(html, /Belegnummer angeben/);
    }
  }
});

test('discount conditions can stand alone without an invented deadline or payable amount', async () => {
  const html = await render({ skontostaffeln: [{ tage: 1, prozent: '3.00' }] });
  assert.match(html, /3 % Skonto/);
  assert.match(html, /1 Tag/);
  assert.doesNotMatch(html, /Skonto bis|ab Rechnungsdatum|Abzug/);
});

test('missing source data is explicit and imported markup stays inert', async () => {
  const html = await render({ lieferant_name: '<script>alert(1)</script>', posten: [] }, { status: 'teilweise' });
  assert.match(html, /keine ausgelesenen Positionen/);
  assert.match(html, /Nicht hinterlegt/);
  assert.match(html, /noch nicht vollständig technisch bestätigt/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
});

test('all invoice texts appear once before positions, with line breaks and escaped markup', async () => {
  const greeting = 'Sehr geehrte Damen und Herren,\n\nvielen Dank & auf gute Zusammenarbeit.';
  const html = await render({ betreff: greeting, rechnungstexte: [
    { text: greeting }, { text: 'Zuordnung <Projekt A>', betreff_code: 'AAI' },
  ], posten: [] });
  assert.equal(html.split('Sehr geehrte Damen und Herren,').length - 1, 1);
  assert.match(html, /Herren,\n\nvielen Dank &amp;/);
  assert.match(html, /Zuordnung &lt;Projekt A&gt;/);
  assert.ok(html.indexOf('Zuordnung') < html.indexOf('Rechnungspositionen'));
  assert.doesNotMatch(html, /<Projekt A>/);
  assert.match(await render({ betreff: 'Text aus einem älteren Import', posten: [] }), /Text aus einem älteren Import/);
});

// Exercise the actual invoice load and template, using SSR's awaited lifecycle
// for the page's onMounted request and stubbing only unrelated services/widgets.
const invoiceId = '00000000-0000-4000-8000-000000000001';
const journalLink = loadPreview('../budget/JournalLink.vue');
const monitoringBadge = loadPreview('../budget/MonitoringBadge.vue');
const distributionSummary = loadPreview('BudgetDistributionSummary.vue');

async function renderDetail(invoice, outgoing = false, { writable = false, steps = [], query = {},
  budgetRead = true, getBudget = async id => ({ id, name: 'Kurse' }), visibleBudgets = [] } = {}) {
  const pageFile = new URL('../components/rechnungen/InvoiceDetail.vue', import.meta.url);
  const { descriptor } = parse(readFileSync(pageFile, 'utf8'));
  const source = compileScript(descriptor, { id: 'invoice-detail-test', inlineTemplate: true }).content;
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
  const page = {};
  const stub = { render: () => h('div') };
  const resolve = specifier => {
    if (specifier === './WorkflowStatus.vue') return { __esModule: true, default: {
      props: ['incomingEditLink'], setup: props => () => h('div', { 'data-workflow-edit': props.incomingEditLink }),
    } };
    if (specifier === './InvoiceHistory.vue') return { __esModule: true, default: { render: () => h('section', { id: 'invoice-history' }) } };
    if (specifier === './InvoiceDocumentPreview.vue') return { __esModule: true, default: documentPreview };
    if (specifier === './OutgoingInvoicePositions.vue') return { __esModule: true, default: outgoingPreview };
    if (specifier === './UploadedPDFViewer.vue') return { __esModule: true, default: {
      props: ['invoiceId','plainPdf'], setup: props => () => h('div', { 'data-pdf-preview': props.invoiceId, 'data-plain-pdf': props.plainPdf }, props.plainPdf ? 'Keine eRechnung · Aus diesem PDF können keine strukturierten Rechnungsdaten ausgelesen werden.' : ''),
    } };
    if (specifier.endsWith('.vue')) return { __esModule: true, default: stub };
    if (specifier === '~/services/invoiceService') return { useInvoiceService: () => ({ getInvoice: async () => invoice }) };
    if (specifier === '~/services/budgetService') return { useBudgetService: () => ({ getBudget }) };
    if (specifier === '~/services/workflowService') return { useWorkflowService: () => ({ getWorkflowsForInvoice: async () => steps }) };
    if (specifier === '~/types/budgetMonitoring') return monitoring;
    if (specifier === '~/utils/workspace') return workspace;
    if (specifier === '~/utils/budgetWorkflow') return require('../utils/budgetWorkflow.ts');
    if (specifier === '~/utils/invoiceDisplay') return display;
    if (specifier === '~/utils/invoiceIds') return invoiceIds;
    if (specifier === './types') return { statusDisplayMap: {}, getStatusClass: () => '' };
    return require(specifier);
  };
  new Function('require', 'exports', 'ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useNavigationUpdates', 'useRoute', 'useAccess', 'useApi', compiled)(
    resolve, page, ref, computed, watch, onServerPrefetch, onBeforeUnmount, () => ({ refresh() {} }),
    () => ({ query: { id: invoiceId, ...query } }),
    () => ({ can: permission => permission === 'budget.read' ? budgetRead : writable && permission === 'invoice.write' }),
    () => ({ get: async () => ({ rows:[], budgets:visibleBudgets, history:[], pending:false, ready:false, rejection:null }) }));
  const app = createSSRApp(page.default, { outgoing });
  app.component('NuxtLink', { props: ['to'], setup: (props, { slots }) => () => h('a', { href: props.to }, slots.default?.()) });
  app.component('WorkspacePageHeader', { setup: (_, { slots }) => () => h('header', slots.actions?.()) });
  app.component('BudgetJournalLink', journalLink);
  app.component('BudgetMonitoringBadge', monitoringBadge);
  app.component('RechnungenBudgetDistributionSummary', distributionSummary);
  app.component('RechnungenDuplicateNotice', {
    props: ['report', 'documents'],
    setup: props => () => h('div', { 'data-active-hits': (props.report ? 1 : 0) + (props.documents?.length || 0) }),
  });
  for (const name of ['LoadingState', 'EInvoiceValidationReport', 'AppIcon',
    'RechnungenSelfBillingDelivery', 'RechnungenInvoiceCreditPdf', 'RechnungenInvoiceCorrections',
    'BudgetReassignment', 'InboxMailText', 'RechnungenIncomingCorrections', 'RechnungenInvoiceOriginals',
    'RechnungenIncomingCancellationsPanel', 'InboxRuleFromInvoice']) app.component(name, stub);
  return renderToString(app);
}

test('a refund links to its original and names the sender before the cashier takes over', async () => {
  const invoice = { id: invoiceId, is_outgoing: false, items: [], amount: '99.00',
    refund_reference: { kind: 'partial', original_number: 'RG-17', original_id: 'original-17' } };
  const steps = [{ step_id: 'BUDGET_APPROVAL', completed: true, step_position: 1 },
    { step_id: 'MARK_AS_PAID', completed: false, step_position: 2, responsible: 'Kasse', description: 'Zahlung bestätigen' }];
  const html = await renderDetail(invoice, false, { steps });
  assert.match(html, /href="\/rechnungen\/RechnungsDetails\?id=original-17".*Originalrechnung RG-17/s);
  assert.match(html, /Kasse oder Budgetverantwortung.*Teilgutschrift versenden/s);
  const delivered = await renderDetail({ ...invoice, dispatch_data: { self_billing_delivery: { at: '2026-03-05' } } }, false, { steps });
  assert.match(delivered, /Zahlung bestätigen/);
  assert.doesNotMatch(delivered, /Teilgutschrift versenden/);
});

test('resolved invoice reviews disappear without hiding new inbox matches or changed evidence', async () => {
  const invoice = { id: invoiceId, is_outgoing: false, items: [], amount: '100.00', duplicate_check: { blocked: false } };
  assert.match(await renderDetail(invoice), /data-active-hits="0"/);
  assert.match(await renderDetail({ ...invoice, duplicate_documents: [{ status: 'new' }] }), /data-active-hits="1"/);
  assert.match(await renderDetail({ ...invoice, duplicate_check: { blocked: true } }), /data-active-hits="1"/);
});

test('budget readers can open the selected journal from a closed credit or an outgoing invoice', async () => {
  const getBudget = async id => ({ id, name: 'Strom', org_unit_name: 'Vorstand',
    monitoring: { state: 'green', percentage: 40, label: 'Im Plan' } });
  for (const outgoing of [false, true]) {
    const html = await renderDetail({ id: invoiceId, is_outgoing: outgoing, is_supplier_credit: !outgoing,
      is_paid: true, is_archived: true, status: 'PAID', budget_id: 17, amount: '619.47', items: [] }, outgoing, { getBudget });
    const assignment = html.split('<dt>Budget</dt>')[1];
    assert.match(assignment, /href="\/budget\/buchungen\?budget=17"/);
    assert.match(assignment, /Strom – Buchungsübersicht öffnen/);
    assert.match(assignment, /data-state="green".*Im Plan.*· 40 %/);
  }
});

test('missing permissions, denied budget access and unassigned invoices have no journal link or signal', async () => {
  const row = { id: invoiceId, is_outgoing: false, budget_id: 17, amount: '19.00', items: [] };
  let requests = 0;
  const getBudget = async () => { requests++; throw { statusCode: 403 }; };
  for (const html of [
    await renderDetail(row, false, { getBudget, budgetRead: false }),
    await renderDetail(row, false, { getBudget }),
    await renderDetail({ ...row, budget_id: null }, false, { getBudget }),
  ]) {
    assert.doesNotMatch(html, /\/budget\/buchungen|budget-status|Budgetangaben konnten nicht geladen/);
    assert.match(html, /Budget #17|Nicht zugeordnet/);
  }
  assert.equal(requests, 1);
});

test('only individually authorized shares have journal links and their own budget signal', async () => {
  const visibleBudgets = [{ id: 21, name: 'Material', monitoring: { state: 'yellow', percentage: 93 } }];
  for (const outgoing of [false, true]) {
    const html = await renderDetail({ id: invoiceId, is_outgoing: outgoing, budget_id: 17, amount: '30.00',
      budget_approvals: [{ budget_id: 17, budget_name: 'Strom', amount: '10.00' },
        { budget_id: 21, budget_name: 'Material', amount: '20.00' }], items: [] }, outgoing,
    { visibleBudgets, getBudget: async () => { throw { statusCode: 403 }; } });
    const shares = html.split('aria-label="Budgetverteilung und Teilfreigaben"')[1];
    assert.match(shares, /<strong>Strom<\/strong>/);
    assert.doesNotMatch(html, /buchungen\?budget=17/);
    assert.match(shares, /buchungen\?budget=21/);
    assert.match(shares, /data-state="yellow".*93 %/);
  }
});

test('both invoice headers return to the dashboard or the matching invoice overview', async () => {
  for (const outgoing of [false, true]) {
    const row = { id: invoiceId, version: 1, budget_id: 1, is_outgoing: outgoing,
      invoice_number: 'Test', amount: '119.00', status: 'pending', items: [] };
    const dashboard = await renderDetail(row, outgoing, { query: { from: 'dashboard' } });
    assert.match(dashboard, /href="\/startseite"[^>]*>Zur Übersicht<\/a>/);
    const direct = await renderDetail(row, outgoing);
    const target = outgoing ? 'Rechnungsausgang' : 'Rechnungseingang';
    assert.match(direct, new RegExp('href="/rechnungen/' + target + '"[^>]*>Zur Übersicht</a>'));
  }
});

test('editable incoming invoices and supplier credits pass their edit link to the workflow only', async () => {
  const credit = { id: invoiceId, version: 1, budget_id: 1, is_supplier_credit: true, is_outgoing: false,
    invoice_number: 'GS-1', amount: '119.00', status: 'pending', items: [] };
  const editable = await renderDetail(credit, false, { writable: true });
  assert.ok(editable.includes('data-workflow-edit="/rechnungen/EingangErfassen?id=' + invoiceId + '"'));
  assert.doesNotMatch(editable, /Zum Änderungsverlauf|href="#invoice-history"|Gutschrift überarbeiten|Rechnung überarbeiten/);
  assert.match(editable, /id="invoice-history"/);
  assert.doesNotMatch(await renderDetail(credit), /data-workflow-edit/);
  assert.doesNotMatch(await renderDetail(credit, false, { writable: true, steps: [{ completed: true }] }), /data-workflow-edit/);
  assert.doesNotMatch(await renderDetail({ ...credit, is_archived: true }, false, { writable: true }), /data-workflow-edit/);
  const invoice = await renderDetail({ ...credit, is_supplier_credit: false }, false, { writable: true });
  assert.ok(invoice.includes('data-workflow-edit="/rechnungen/EingangErfassen?id=' + invoiceId + '"'));
  assert.doesNotMatch(invoice, /Rechnung überarbeiten|Zum Änderungsverlauf/);
  assert.doesNotMatch(await renderDetail({ ...credit, is_supplier_credit: false }), /data-workflow-edit|Rechnung überarbeiten/);
});

test('saved outgoing recipient address supplement renders between name and street as plain text', async () => {
  const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'OUT-1', is_outgoing: true,
    status: 'pending', amount: '20.00', has_xml: true, has_file: true, items: [],
    customer_name: 'Stadtverwaltung Musterstadt',
    customer_address_addition: 'Feuerwehr & Bevölkerungsschutz <Team>', customer_address: 'Musterweg 3',
    customer_zip_code: '12345', customer_city: 'Musterstadt' }, true);
  assert.match(html, /Feuerwehr &amp; Bevölkerungsschutz &lt;Team&gt;/);
  assert.ok(html.indexOf('Stadtverwaltung Musterstadt') < html.indexOf('Feuerwehr &amp;'));
  assert.ok(html.indexOf('Feuerwehr &amp;') < html.indexOf('Musterweg 3'));
  assert.doesNotMatch(html, /<Team>/);
});

test('saved outgoing introductions are visible before positions and remain plain text', async () => {
  const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'OUT-INTRO', is_outgoing: true,
    status: 'pending', amount: '20.00', has_xml: true, has_file: true,
    introduction: 'Sehr geehrte Frau Beispiel,\n\nfür das Projekt <A> berechnen wir:',
    items: [{ position: 1, description: 'Beispielposition', amount: '20.00' }] }, true);
  assert.match(html, /Sehr geehrte Frau Beispiel,\n\n/);
  assert.match(html, /Projekt &lt;A&gt;/);
  assert.ok(html.indexOf('Sehr geehrte Frau') < html.indexOf('Beispielposition'));
});

test('outgoing details render the section table, exact amounts and optional PDF discount column', async () => {
  const baseLine = { number: '1', description: 'Leistung A', quantity: '2', unit: 'HUR', unit_price: '31.200000',
    tax_percent: '0', discount_kind: 'percent', discount_value: '10.00', net_amount: '56.16', tax_note: null };
  const invoice = { id: invoiceId, version: 1, invoice_number: 'OUT-GROUPED', is_outgoing: true,
    status: 'OUT_SENT_AWAITING_PAYMENT', amount: '67.16', total_net_amount: '67.16', total_tax_amount: '0.00',
    has_file: true, has_xml: true, items: [{ position: 1, description: 'Ersatzdaten' }],
    outgoing_positions: { show_discount: true, tax_note: 'Steuerbefreit nach § 4 UStG', groups: [
      { title: 'Personal <Team A>', subtotal: '56.16', positions: [baseLine] },
      { title: null, subtotal: '0.00', positions: [
        { ...baseLine, number: '2', description: 'Material', discount_kind: 'amount', discount_value: '3.00', net_amount: '11.00' },
        { ...baseLine, number: '3', description: 'Zubehör', discount_value: '0', net_amount: '0.00' },
      ] },
    ] } };
  const html = await renderDetail(invoice, true);
  assert.match(html, /Personal &lt;Team A&gt;/);
  assert.ok(html.indexOf('Personal &lt;Team A&gt;') < html.indexOf('Leistung A'));
  assert.ok(html.indexOf('Leistung A') < html.indexOf('Zwischensumme netto'));
  assert.ok(html.indexOf('Zwischensumme netto') < html.indexOf('Material'));
  assert.equal(html.split('Zwischensumme netto').length - 1, 1);
  assert.match(html, /role="columnheader" class="number">Rabatt<\/th>/);
  for (const discount of ['10 %', '3,00 €', '0 %']) assert.ok(html.includes('>Rabatt</span>' + discount));
  assert.match(html, /31,20 €/);
  assert.match(html, /2 Stunden/);
  assert.match(html, /Weitere Rechnungsangaben/);
  assert.equal(html.split('Steuerbefreit nach § 4 UStG').length - 1, 1);
  assert.doesNotMatch(html, /Ersatzdaten|<Team A>/);
  invoice.outgoing_positions.show_discount = false;
  assert.doesNotMatch(await renderDetail(invoice, true), />Rabatt</);
});

test('opening an XML invoice loads source positions before the report without extra actions', async () => {
  const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'XML-42', is_outgoing: false,
    status: 'pending', amount: '125.00', has_xml: true, has_file: false, has_pdf: false, items: [],
    source_metadata: { rechnungsnummer: 'XML-42', waehrung: 'EUR', posten: [
      { positionsnummer: 'A-1', beschreibung: 'Originalposition', menge: '1.0000', einheit: 'E48', einzelpreis_netto: '125', positions_gesamtpreis_netto: '125' },
    ] }, validation_report: { status: 'gueltig' } });
  assert.match(html, /Angaben und Positionen aus dem Original/);
  assert.match(html, /Originalposition/);
  assert.match(html, /1 Dienstleistungseinheit/);
  assert.ok(html.indexOf('Originalposition') < html.indexOf('Original und technische Prüfung'));
  assert.match(html, /XML herunterladen/);
  assert.doesNotMatch(html, /Keine gespeicherten Positionen/);
});

test('older invoices retain stored positions and show them expanded by default', async () => {
  const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'LEGACY-1', is_outgoing: false,
    status: 'pending', amount: '20.00', has_xml: false, items: [
      { position: 1, description: 'Erfasste Position', amount: '20.00', tax_percent: '0' },
    ] });
  assert.match(html, /<details class="positions" open>/);
  assert.match(html, /Erfasste Position/);
  assert.match(html, /Adressen und Kontakt/);
});

test('plain incoming PDFs open their original first and show only populated invoice details', async () => {
  const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'PDF-1', is_outgoing: false,
    status: 'pending', amount: '125.00', has_xml: false, has_file: true, has_pdf: true, items: [],
    document_format: 'incoming', currency: 'EUR', iban: 'DE89370400440532013000',
    total_net_amount: null, total_tax_amount: undefined, account_name: '', bic: '  ',
    bank_name: null, vat_id: '', tax_number: null, payment_terms: '',
    source_metadata: { rechnungsnummer: 'Stale metadata must not imply an e-invoice' } });
  assert.ok(html.indexOf('Original und technische Prüfung') < html.indexOf('Adressen und Kontakt'));
  assert.ok(html.indexOf('Adressen und Kontakt') < html.indexOf('Rechnungsdetails und Positionen'));
  assert.match(html, /Keine eRechnung/);
  assert.match(html, /keine strukturierten Rechnungsdaten ausgelesen/);
  assert.doesNotMatch(html, /PDF-Vorschau schließen|PDF-Original herunterladen|gespeicherter technischer Prüfbericht/);
  assert.ok(html.includes(`data-pdf-preview="${invoiceId}"`));
  assert.match(html, /data-plain-pdf="true"/);
  const details = html.split('Rechnungsdetails und Positionen</h2>')[1].split('</section>')[0];
  assert.match(details, /<dt>Währung<\/dt><dd>EUR<\/dd>/);
  assert.match(details, /<dt>IBAN<\/dt><dd>DE89370400440532013000<\/dd>/);
  assert.doesNotMatch(details, /Nicht hinterlegt|<dt>(Netto|Umsatzsteuer|Leistungszeitraum|Kontoinhaber|BIC|Bank|USt-IdNr\.|Steuernummer|Zahlungsbedingungen)<\/dt>/);
  assert.doesNotMatch(html, /Keine gespeicherten Positionen|Stale metadata/);
});

test('plain PDF details retain zero amounts and populated texts, without inventing missing period or discount dates', async () => {
  for (const dateField of ['service_period_start', 'service_period_end']) {
    const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'PDF-ZERO', is_outgoing: false,
      status: 'pending', amount: '0.00', has_xml: false, has_file: true, has_pdf: true, items: [],
      total_net_amount: 0, total_tax_amount: '0.00', [dateField]: '2026-11-20',
      account_name: 'Beispiel & Partner', bic: 'COBADEFFXXX', bank_name: 'Beispielbank',
      vat_id: 'DE123456789', tax_number: '123/456/789', payment_terms: 'Sofort <prüfen>',
      discount_percentage: 2, discount_days: null });
    const details = html.split('Rechnungsdetails und Positionen</h2>')[1].split('</section>')[0];
    assert.match(details, /<dt>Netto<\/dt><dd>0,00 EUR<\/dd>/);
    assert.match(details, /<dt>Umsatzsteuer<\/dt><dd>0,00 EUR<\/dd>/);
    assert.match(details, /<dt>Leistungszeitraum<\/dt><dd>20\.11\.2026<\/dd>/);
    for (const label of ['Kontoinhaber', 'BIC', 'Bank', 'USt-IdNr.', 'Steuernummer', 'Zahlungsbedingungen']) {
      assert.ok(details.includes(`<dt>${label}</dt>`), label);
    }
    assert.match(details, /Beispiel &amp; Partner/);
    assert.match(details, /Sofort &lt;prüfen&gt;/);
    assert.match(details, /<dt>Skonto<\/dt><dd>2 %/);
    assert.doesNotMatch(details, /Nicht hinterlegt|innerhalb von|<dt>Währung<\/dt>|<prüfen>/);
  }
});

test('e-invoices retain their order, missing-position notice and optional PDF even with an unsuccessful report', async () => {
  for (const status of ['gueltig', 'ungueltig', 'nicht_unterstuetzt']) {
    const html = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'HYBRID-1', is_outgoing: false,
      status: 'pending', amount: '20.00', has_xml: true, has_file: true, has_pdf: true, items: [],
      validation_report: { status, partial_profile: status === 'nicht_unterstuetzt' } });
    assert.ok(html.indexOf('Rechnungsdetails und Positionen') < html.indexOf('Adressen und Kontakt'));
    assert.ok(html.indexOf('Adressen und Kontakt') < html.indexOf('Original und technische Prüfung'));
    assert.match(html, /Keine gespeicherten Positionen vorhanden/);
    assert.match(html, /<dt>Netto<\/dt><dd>Nicht hinterlegt<\/dd>/);
    assert.match(html, /aria-expanded="false"[^>]*>PDF-Vorschau öffnen/);
    assert.doesNotMatch(html, /Keine eRechnung|data-pdf-preview/);
  }
});

test('legacy invoices without a PDF avoid an unavailable preview and outgoing invoices retain their existing presentation', async () => {
  const legacy = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'LEGACY-EMPTY', is_outgoing: false,
    status: 'pending', amount: '20.00', has_xml: false, has_file: false, has_pdf: false, items: [] });
  assert.match(legacy, /noch keine Originaldatei gespeichert/);
  assert.doesNotMatch(legacy, /data-pdf-preview|PDF-Vorschau|Keine eRechnung|Keine gespeicherten Positionen/);
  const outgoing = await renderDetail({ id: invoiceId, version: 1, invoice_number: 'OUT-PDF', is_outgoing: true,
    status: 'pending', amount: '20.00', has_xml: false, has_file: true, has_pdf: true, items: [] }, true);
  assert.ok(outgoing.indexOf('Rechnungsdetails und Positionen') < outgoing.indexOf('Original und technische Prüfung'));
  assert.match(outgoing, /Keine gespeicherten Positionen vorhanden/);
  assert.match(outgoing, /<dt>Netto<\/dt><dd>Nicht hinterlegt<\/dd>/);
  assert.match(outgoing, /aria-expanded="false"[^>]*>PDF-Vorschau öffnen/);
  assert.doesNotMatch(outgoing, /Keine eRechnung|data-pdf-preview/);
});

function loadedComponent(file, resolve, globals = {}) {
  const { descriptor } = parse(readFileSync(new URL(file, import.meta.url), 'utf8'));
  const source = compileScript(descriptor, { id:file, inlineTemplate:true }).content;
  const exports = {};
  new Function('require','exports',...Object.keys(globals),ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText)(resolve,exports,...Object.values(globals));
  return exports.default;
}
test('the invoice renders the PDF on a canvas under frame-ancestors none and keeps its original download', async () => {
  const pageViewer = loadedComponent('../components/rechnungen/PdfPageViewer.vue', require, {
    ref, watch, onBeforeUnmount, onMounted: vue.onMounted,
  });
  const viewer = loadedComponent('../components/rechnungen/UploadedPDFViewer.vue', name => {
    if (name === 'vue') return { ...vue, watch(...args) { onServerPrefetch(() => new Promise(setImmediate)); return watch(...args); } };
    if (name === '~/services/invoiceService') return { useInvoiceService:() => ({ getInvoiceFile:async () => new Blob(['%PDF synthetic'],{type:'application/pdf'}) }) };
    return require(name);
  });
  for (const plainPdf of [true,false]) {
    const app = createSSRApp(viewer,{invoiceId:'7',invoiceNumber:'PDF-7',plainPdf});
    app.component('RechnungenPdfPageViewer', pageViewer);
    app.component('AppIcon',{props:['name'],setup:props => () => h('svg',{'data-icon':props.name})});
    const html = await renderToString(app);
    assert.equal((html.match(/PDF herunterladen/g) || []).length,1);
    assert.match(html,/data-icon="download"/);
    assert.doesNotMatch(html,/<iframe|<object/);
    assert.match(html,/class="pdf-area pdf-area-inline"/);
    assert.match(html,/<canvas/);
    assert.match(html,/download="Rechnung_PDF-7.pdf"/);
    assert.match(html,/aria-label="Nächste PDF-Seite"/);
    assert.match(html,/Vergrößern/);
    assert.doesNotMatch(html,/Falls Ihr Browser|PDF-Vorschau schließen/);
    assert.equal(html.includes('Keine eRechnung'),plainPdf);
  }
});
test('related originals are hidden for a single document, retained for multiple files and reveal loading errors', async () => {
  const item = {id:'pdf-1',kind:'pdf',role:'invoice',filename:'Rechnung.pdf',evidence:[]};
  for (const scenario of ['single','multiple','error']) {
    const originals = loadedComponent('../components/rechnungen/InvoiceOriginals.vue',name => {
      if (name === '~/types/inboxBundle') return bundle;
      if (name.endsWith('.vue')) return {__esModule:true,default:{render:() => h('div')}};
      return require(name);
    },{ref,computed,onMounted:onServerPrefetch,$fetch:async () => {
      if (scenario === 'error') throw new Error('Synthetic network failure');
      return {active_id:'pdf-1',can_switch:false,locked_reason:null,items:scenario==='single'?[item]:[item,{...item,id:'xml-1',kind:'xml',filename:'Rechnung.xml'}]};
    }});
    const html = await renderToString(createSSRApp(originals,{invoiceId:7,version:1}));
    if (scenario === 'single') assert.doesNotMatch(html,/Zusammengehörige Dateien|Rechnung.pdf/);
    else if (scenario === 'multiple') { assert.match(html,/Rechnung.pdf/);assert.match(html,/Rechnung.xml/); }
    else assert.match(html,/Originale konnten nicht geladen werden/);
  }
});

test('automatic dates are provisional until delivery is recorded', async () => {
  const invoice = {id:invoiceId, version:3, invoice_number:'DEMO', is_outgoing:true, amount:'1200', items:[],
    invoice_date:'2026-12-13', due_date:'2026-12-27', status:'pending',
    dispatch_data:{payment_days:14, date_mode:'dispatch', finalized_on:'2026-12-13'}};
  const preview = await renderDetail(invoice,true);
  assert.match(preview,/Am Versandtag/);
  assert.match(preview,/14 Tage ab Versand/);
  assert.doesNotMatch(preview,/27\.12\.2026/);
  const queued = await renderDetail({...invoice,status:'OUT_APPROVED_READY_TO_SEND'},true);
  assert.match(queued,/Bestätigung des Mailservers steht noch aus/);
  const sent = await renderDetail({...invoice,status:'OUT_SENT_AWAITING_PAYMENT',
    dispatch_data:{...invoice.dispatch_data, deliveries:{SENT2CUSTOMER:{method:'email'}}}},true);
  assert.match(sent,/13\.12\.2026/);
  assert.match(sent,/27\.12\.2026/);
  assert.doesNotMatch(sent,/Am Versandtag|Noch nicht versandt/);
});
