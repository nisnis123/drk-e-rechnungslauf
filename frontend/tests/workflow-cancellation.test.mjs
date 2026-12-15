import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync(new URL('../services/workflowService.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const exports = {};
new Function('require', 'exports', compiled)(name => {
  assert.equal(name, '#app');
  return { useNuxtApp: () => ({}) };
}, exports);
const { describeNextStep } = exports;
const steps = [{ step_id: 'SENT2CUSTOMER', completed: true }, { step_id: 'REMINDER_1_SENT', completed: false, action: 'Erinnerung versenden' }];

test('a creator can stop a workflow at a treasury-only reminder step without receiving payment or reminder rights', () => {
  const info = describeNextStep(steps, { action: false, decline: true, paid: false, cancel: true, is_outgoing: true });
  assert.equal(info.canCancel, true);
  assert.equal(info.canDecline, true);
  assert.equal(info.declineLabel, 'Workflow abbrechen');
  assert.equal(info.canExecute, false);
  assert.equal(info.canComplete, false);
});

test('a fully completed outgoing workflow still exposes an independently authorized cancellation', () => {
  const info = describeNextStep(steps.map(step => ({ ...step, completed: true })), { action: false, decline: true, paid: false, cancel: true });
  assert.equal(info.canDecline, true);
  assert.equal(info.canCancel, true);
  assert.equal(info.canComplete, false);
});

test('a cancellation shows the stored number and delivery state and cannot be repeated', () => {
  const info = describeNextStep(steps, { action: false, decline: false, paid: false, cancel: false,
    cancelled: true, cancellation_mode: 'storno', cancellation_number: 'STORNO-42', cancellation_delivery_state: 'queued' });
  assert.equal(info.cancelled, true);
  assert.equal(info.cancellationNumber, 'STORNO-42');
  assert.equal(info.cancellationDeliveryState, 'queued');
  assert.equal(info.canCancel, false);
  assert.equal(info.canDecline, false);
});

test('incoming payment rejection retains its existing label and permission behavior', () => {
  const info = describeNextStep([{ step_id: 'MARK_AS_PAID', completed: false }], { action: true, decline: true, paid: false });
  assert.equal(info.declineLabel, 'Zahlung ablehnen');
  assert.equal(info.canDecline, true);
  assert.equal(info.canCancel, false);
});
