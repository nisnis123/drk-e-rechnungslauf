import { test } from 'node:test';
import assert from 'node:assert/strict';
import { explainInvoiceIssue, validationOverview, issueLevel } from '../utils/eInvoiceGuidance.ts';

const report = { status: 'gueltig', profile: 'urn:cen.eu:en16931:2017', issues: [] };
const deliveryLocation = "/*:CrossIndustryInvoice[namespace-uri()='urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100'][1]/*:SupplyChainTradeTransaction[namespace-uri()='urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100'][1]/*:ApplicableHeaderTradeDelivery[namespace-uri()='urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100'][1]";
const emptyField = { severity: 'warning', code: 'PEPPOL-EN16931-R008', message: 'Document MUST not contain empty elements.' };
const identifier = { severity: 'information', code: 'BR-DE-21', message: 'Specification identifier' };

test('empty required CII delivery container is explained without hiding the warning or inventing dates', () => {
  const issue = { ...emptyField, location: deliveryLocation };
  const before = JSON.stringify(issue);
  const result = explainInvoiceIssue(issue, report, 'outgoing');
  assert.equal(result.level, 'warning');
  assert.equal(result.title, 'Keine gesonderten Lieferangaben');
  assert.match(result.action, /nur zum Entfernen dieser Warnung ist nicht erforderlich/);
  assert.equal(JSON.stringify(issue), before);
  for (const location of [undefined, deliveryLocation + '/*:ShipToTradeParty[1]', '/rsm:ExchangedDocument[1]', deliveryLocation + '/text()']) {
    assert.equal(explainInvoiceIssue({ ...issue, location }, report).title, 'Leeres Datenfeld in der Rechnungsdatei');
  }
  assert.notEqual(explainInvoiceIssue({ ...issue, severity: 'error' }, report).title, result.title);
});

test('XRechnung identifier hint is optional only for a valid full EN16931 report and informational severity', () => {
  assert.match(explainInvoiceIssue(identifier, report).action, /keine Änderung nötig/);
  for (const variation of [{ profile: 'urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0' }, { profile: undefined }, { partial_profile: true }, { status: 'ungueltig' }]) {
    assert.doesNotMatch(explainInvoiceIssue(identifier, { ...report, ...variation }).action, /keine Änderung nötig/);
  }
  for (const severity of ['error', 'fatal', 'exception', 'warning', 'unknown']) {
    const result = explainInvoiceIssue({ ...identifier, severity }, report);
    assert.doesNotMatch(result.action, /keine Änderung nötig/);
    assert.equal(result.level, severity === 'warning' ? 'warning' : 'error');
  }
});

test('instructions distinguish editing own invoice from requesting a corrected incoming file', () => {
  const failure = { severity: 'error', code: 'UNMAPPED', message: 'Technical error' };
  const outgoing = explainInvoiceIssue(failure, report, 'outgoing');
  const incoming = explainInvoiceIssue(failure, report, 'incoming');
  assert.match(outgoing.action, /erneutem Erzeugen/);
  assert.match(incoming.action, /korrigierte Datei/);
  assert.match(incoming.action, /Erfassungsmaske ändern die Originaldatei nicht/);
  assert.match(explainInvoiceIssue({ ...identifier, code: 'BR-DE-TMP-32' }, report, 'outgoing').action, /tatsächlichen Leistungszeitraum/);
});

test('errors and unknown severities cannot render a successful report', () => {
  for (const severity of ['error', 'fatal', 'exception', 'unexpected', '']) {
    const result = validationOverview({ ...report, issues: [{ ...identifier, severity }] });
    assert.equal(result.passed, false);
    assert.equal(result.tone, 'error');
    assert.equal(result.counts.error, 1);
  }
  const valid = validationOverview({ ...report, issues: [emptyField, identifier] });
  assert.equal(valid.passed, true);
  assert.deepEqual(valid.counts, { error: 0, warning: 1, information: 1 });
  assert.equal(validationOverview({ ...report, partial_profile: true }).tone, 'warning');
  assert.equal(validationOverview({ ...report, status: 'fehler' }).passed, false);
  assert.equal(issueLevel('notice'), 'information');
});

test('service failures explain retrying instead of blaming invoice fields', () => {
  const failure = { severity: 'error', code: 'VALIDATOR_UNAVAILABLE', message: 'Unavailable' };
  const result = explainInvoiceIssue(failure, { ...report, status: 'fehler' }, 'outgoing');
  assert.equal(result.level, 'error');
  assert.match(result.explanation, /noch kein Fehler in Ihren Rechnungsangaben/);
  assert.match(result.action, /erneut/);
  assert.equal(validationOverview({ ...report, status: 'fehler', issues: [failure] }).title, 'Prüfung nicht abgeschlossen');
});

test('buyer reference is optional only for the matching informational ZUGFeRD hint', () => {
  const issue = { ...identifier, code: 'BR-DE-15' };
  assert.match(explainInvoiceIssue(issue, report).explanation, /nicht verpflichtend/);
  const failure = explainInvoiceIssue({ ...issue, severity: 'error' }, { ...report, status: 'ungueltig', profile: 'xrechnung' }, 'outgoing');
  assert.equal(failure.level, 'error');
  assert.doesNotMatch(failure.explanation, /nicht verpflichtend/);
  assert.match(failure.action, /Für XRechnung ist das Feld erforderlich/);
});

test('compact traffic light distinguishes conformance, missing checks and a manually checked PDF', () => {
  assert.equal(validationOverview(report).tone, 'success');
  assert.equal(validationOverview({ ...report, issues: [emptyField] }).tone, 'warning');
  const plainPdf = validationOverview({ status: 'nicht_unterstuetzt', issues: [{ severity: 'information', code: 'PDF_WITHOUT_INVOICE_XML' }] });
  assert.equal(plainPdf.tone, 'warning');
  assert.equal(plainPdf.shortTitle, 'PDF · Manuell prüfen');
  const technicalFailure = validationOverview({ status: 'fehler', issues: [{ severity: 'error', code: 'VALIDATOR_UNAVAILABLE' }] });
  assert.equal(technicalFailure.tone, 'warning');
  assert.equal(technicalFailure.shortHint, 'Bitte erneut versuchen');
});

test('a valid embedded XML never disguises a failed PDF/A check', () => {
  const pdfReport = { ...report, status: 'ungueltig', scope: 'hybrid_pdf', xml_valid: true, pdfa_valid: false,
    issues: [{ severity: 'error', code: 'PDF_A_FONT_NOT_EMBEDDED' }] };
  const overview = validationOverview(pdfReport);
  assert.equal(overview.passed, false);
  assert.equal(overview.tone, 'info');
  assert.equal(overview.shortTitle, 'XML geprüft · PDF/A-Hinweis');
  assert.deepEqual(overview.counts, { error: 0, warning: 0, information: 1 });
  assert.equal(explainInvoiceIssue(pdfReport.issues[0], pdfReport).level, 'information');
  for (const change of [{ xml_valid: false }, { partial_profile: true }, { issues_truncated: true },
    { status: 'fehler' }, { issues: [] }, { issues: [{ code: 'PDF_A_NOT_CONFIRMED', severity: 'error' }] },
    { issues: [...pdfReport.issues, { code: 'XML_ERROR', severity: 'error' }] },
    { issues: [...pdfReport.issues, { code: 'OTHER', severity: 'warning' }] }]) {
    assert.notEqual(validationOverview({ ...pdfReport, ...change }).tone, 'info');
  }
  assert.equal(validationOverview(pdfReport, 'outgoing').tone, 'error');
  assert.match(explainInvoiceIssue(pdfReport.issues[0], pdfReport).explanation, /Schrift ist nicht eingebettet/);
  assert.match(explainInvoiceIssue({ code: 'PDF_A_NONCOMPLIANT', severity: 'error' }, pdfReport).explanation, /XML hat ihre technische Prüfung bestanden/);
  assert.match(explainInvoiceIssue({ code: 'BR-DE-15', severity: 'error' }, { ...report, profile: 'xrechnung' }).action, /korrigierte XRechnung/);
});

test('a PDF packaging defect guides manual intake only after a completed XML check', () => {
  const packaging = { severity: 'error', code: 'PDF_XML_EMBEDDING_INVALID', message: 'XML could not be extracted' };
  const pdfReport = { ...report, status: 'ungueltig', scope: 'hybrid_pdf', xml_valid: true, pdfa_valid: false,
    embedded_xml_report: { ...report, scope: 'xml', xml_valid: true }, issues: [packaging] };
  const guidance = explainInvoiceIssue(packaging, pdfReport);
  assert.equal(guidance.level, 'warning');
  assert.match(guidance.action, /Grundlage der manuellen Prüfung/);
  assert.match(validationOverview(pdfReport).shortHint, /Prüfung am Original dokumentieren/);
  assert.equal(explainInvoiceIssue(packaging, pdfReport, 'outgoing').level, 'error');
  for (const variation of [{ xml_valid: false }, { status: 'fehler' }]) {
    assert.equal(explainInvoiceIssue(packaging, { ...pdfReport, ...variation }).level, 'error');
    assert.equal(validationOverview({ ...pdfReport, ...variation }).passed, false);
  }
  assert.equal(validationOverview({ ...pdfReport, status: 'fehler' }).shortHint, 'Bitte erneut versuchen');
});
