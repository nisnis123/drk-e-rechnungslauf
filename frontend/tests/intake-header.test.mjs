import assert from 'node:assert/strict';
import test from 'node:test';
import { intakeMessages } from '../utils/intakeMessages.ts';
import { cases, intakeCase } from '../local/intakeCases.ts';

test('normal PDF, valid XML and a restored draft need no separate message', () => {
  for (const key of ['pdf', 'xml', 'entwurf']) {
    assert.deepEqual(intakeMessages(intakeCase(key)), { messages: [], locked: false });
  }
  const state = intakeCase('bezahlt');
  state.duplicate.pending = true;
  assert.equal(intakeMessages(state).messages.length, 0);
});

test('mail intake has no local draft, combines outstanding attachments and clarification with the live duplicate result', () => {
  const { validation, duplicate } = intakeCase('bezahlt');
  const inbox = { hasOriginal: true, hasForm: true, canIgnore: true, canRequest: false };
  const state = { validation, fields: {}, inbox };
  assert.deepEqual(intakeMessages(state), { messages: [], locked: false });
  inbox.needsReview = true;
  assert.equal(intakeMessages(state).locked, true);
  inbox.request = { actor: 'Kasse', can_resolve: false };
  const { messages } = intakeMessages({ ...state, duplicate });
  assert.deepEqual(messages.map(item => item.action), ['compare', 'clarification', 'attachments']);
  assert.match(messages[1].detail, /Kasse/);
  inbox.needsReview = false;
  assert.equal(intakeMessages(state).locked, true);
  inbox.request.can_resolve = true;
  assert.equal(intakeMessages(state).locked, false);
});

test('the combined scenario lists all eight issues once, with actionable targets', () => {
  const { messages, locked } = intakeMessages(intakeCase('alle'));
  assert.ok(locked);
  assert.deepEqual(messages.map(m => m.action), ['compare', 'login', 'validation', 'fields', 'rules', 'draft', 'bank', 'budget']);
  assert.match(messages[0].detail, /Bereits bezahlt.*RE-2026-184/);
  assert.match(messages[3].detail, /Fällig am.*Beschreibung/);
  assert.equal(messages.filter(m => m.severity === 'warning').length, 2);
});

test('local cases use the actual intake statuses and stay independent', () => {
  const actions = {
    fehler: 'validation', teilprofil: 'validation', pdfa: 'validation', bezahlt: 'compare',
    offen: 'compare', abgelehnt: 'compare', geschuetzt: 'compare', ausfall: 'retry', sitzung: 'login',
    felder: 'fields', regeln: 'rules', speicher: 'draft', original: 'file', iban: 'bank', budget: 'budget', upload: 'error',
  };
  assert.equal(Object.keys(actions).length + 4, Object.keys(cases).length);
  for (const [key, action] of Object.entries(actions)) {
    assert.deepEqual(intakeMessages(intakeCase(key)).messages.map(m => m.action), [action], key);
  }
  const first = intakeCase('alle');
  first.fields = {};
  first.duplicate.report.matches.length = 0;
  assert.equal(intakeMessages(intakeCase('alle')).messages.length, 8);
});

test('saving restrictions distinguish failed checks, unresolved hits, and nonblocking warnings', () => {
  for (const key of ['ausfall', 'bezahlt', 'geschuetzt', 'regeln', 'original', 'felder', 'budget', 'sitzung']) {
    assert.equal(intakeMessages(intakeCase(key)).locked, true, key);
  }
  for (const key of ['speicher', 'iban', 'teilprofil', 'pdfa']) {
    assert.equal(intakeMessages(intakeCase(key)).locked, false, key);
  }
  assert.equal(intakeMessages(intakeCase('pdfa')).messages[0].severity, 'info');
  const reviewed = intakeCase('abgelehnt');
  reviewed.duplicate.blocked = false;
  const result = intakeMessages(reviewed);
  assert.equal(result.locked, false);
  assert.equal(result.messages[0].severity, 'info');
  assert.match(result.messages[0].detail, /Abgelehnt/);
  assert.doesNotMatch(intakeMessages(intakeCase('geschuetzt')).messages[0].detail, /RE-2026/);
});

test('only outstanding save blockers appear at the submit button, in header order', () => {
  const state = intakeCase('alle');
  const top = intakeMessages(state);
  const bottom = intakeMessages(state, true);
  assert.deepEqual(bottom.messages.map(item => item.action), ['compare', 'login', 'fields', 'rules', 'budget']);
  assert.deepEqual(bottom.messages, top.messages.filter(item => item.blocking));
  for (const key of ['pdf', 'xml', 'speicher', 'iban', 'teilprofil', 'pdfa', 'fehler', 'upload']) {
    assert.deepEqual(intakeMessages(intakeCase(key), true), { messages: [], locked: false }, key);
  }
  const rejected = intakeCase('abgelehnt');
  assert.deepEqual(intakeMessages(rejected, true).messages, intakeMessages(rejected).messages);
  rejected.duplicate.pending = true;
  assert.equal(intakeMessages(rejected, true).messages.length, 0);
  rejected.duplicate.pending = rejected.duplicate.blocked = false;
  assert.equal(intakeMessages(rejected, true).messages.length, 0);
  assert.equal(intakeMessages(rejected).messages[0].title, 'Treffer geprüft');
  assert.equal(intakeMessages(intakeCase('ausfall'), true).messages[0].action, 'retry');
});

test('server and field errors are grouped without losing their direct actions', () => {
  const state = intakeCase('felder');
  state.fields.budget_id = 'Pflichtfeld';
  state.budgetConflict = true;
  state.error = 'Bitte die markierten Rechnungsangaben korrigieren.';
  assert.deepEqual(intakeMessages(state).messages.map(m => m.action), ['fields']);
  state.fields = {};
  state.error = 'Original ist unlesbar.';
  assert.deepEqual(intakeMessages(state).messages.map(m => m.action), ['error', 'budget']);
});
