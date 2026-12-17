import assert from 'node:assert/strict';
import test from 'node:test';
import { defaultWaiverLimit, parseThreshold, validThresholds, thresholdLabel } from '../utils/processThresholds.ts';

test('threshold inputs accept decimal commas without losing cents', () => {
  assert.equal(parseThreshold('750,50'), '750.50');
  assert.equal(parseThreshold(' 1500.75 '), '1500.75');
  assert.equal(parseThreshold('750'), '750.00');
  assert.equal(thresholdLabel('1500,75'), '1.500,75');
  assert.deepEqual(validThresholds({ leadership_information_eur_from: '750,50', leadership_approval_eur_above: '1500,75' }),
    { leadership_information_eur_from: '750.50', leadership_approval_eur_above: '1500.75' });
});

test('ambiguous, nonfinite, negative and overprecise threshold inputs are rejected', () => {
  for (const value of ['', '0', '-1', '750.501', '1.500,00', 'NaN', 'Infinity', '1e3', '1000000000000', '01']) {
    assert.equal(parseThreshold(value), null, value);
  }
  for (const upper of ['500', '499.99']) {
    assert.equal(validThresholds({ leadership_information_eur_from: '500', leadership_approval_eur_above: upper }), null);
  }
  assert.equal(parseThreshold('999999999999.99'), '999999999999.99');
});

test('waiver limits allow zero to send all waivers to leadership', () => {
  assert.equal(defaultWaiverLimit, '50.00');
  assert.equal(parseThreshold('50,01', true), '50.01');
  assert.equal(parseThreshold('0', true), '0.00');
  for (const value of ['-1', '1.001', '5e3', '']) assert.equal(parseThreshold(value, true), null);
});
