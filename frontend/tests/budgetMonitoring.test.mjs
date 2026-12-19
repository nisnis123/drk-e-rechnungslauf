import assert from 'node:assert/strict';
import test from 'node:test';
import {
  invalidStage, monitoringActive, monitoringStages, normalizedPolicy, policyChanges, policyFields,
  scaleMaximum, sliderBounds, thresholdError,
} from '../utils/budgetMonitoring.ts';

const saved = {
  revision: 3, enabled: true, yellow_enabled: true, orange_enabled: true, red_enabled: true,
  yellow: '80', orange: '100', red: '110', zero_limit: '100',
};

test('a change in decimal notation alone is not a new policy', () => {
  const values = { ...saved, yellow: '080,00', red: '110.0', zero_limit: '100,00' };
  assert.deepEqual(normalizedPolicy(values), saved);
  assert.deepEqual(policyChanges(saved, normalizedPolicy(values)), []);
  assert.deepEqual(policyFields(values), saved);
});

test('the preview compares switches, decimal thresholds and the euro rule without rounding', () => {
  const proposed = normalizedPolicy({ ...saved, orange_enabled: false, red: '110,01', zero_limit: '9999999999999999,99' });
  assert.deepEqual(policyChanges(saved, proposed), [
    { label: 'Orange', from: 'Ein', to: 'Aus' },
    { label: 'Budgetsperre', from: '110 %', to: '110,01 %' },
    { label: '0-€-Budgets', from: '100 €', to: '9999999999999999,99 €' },
  ]);
  assert.equal(policyFields(proposed).zero_limit, '9999999999999999,99');
  assert.equal(normalizedPolicy(policyFields(proposed)).zero_limit, '9999999999999999.99');
});

test('blank, negative, malformed and excessively precise values block review', () => {
  for (const raw of ['', ' ', '-3', '0', '00,00', '1,', '0,001', '5,0.1', '1e2', 'Infinity', '1 000', '10000000000000000']) {
    const policy = normalizedPolicy({ ...saved, yellow: raw, zero_limit: raw });
    assert.ok(thresholdError(policy), raw);
    assert.equal(policy.zero_limit, '', raw);
  }
  assert.equal(normalizedPolicy({ ...saved, red: '10000000000' }).red, '');
  assert.equal(thresholdError(normalizedPolicy({ ...saved, yellow: '0,01', red: '9999999999,99' })), '');
});

test('effective active state needs the global switch and at least one enabled stage', () => {
  for (let mask = 0; mask < 8; mask++) {
    const policy = { ...saved };
    monitoringStages.forEach((s, i) => { policy[s.flag] = !!(mask & (1 << i)); });
    assert.equal(monitoringActive(policy), mask > 0);
    assert.equal(monitoringActive({ ...policy, enabled: false }), false);
  }
});

test('disabled stages retain their place and cannot be crossed', () => {
  const policy = { ...saved, orange: '100.01', orange_enabled: false };
  assert.deepEqual(sliderBounds(policy, 'yellow', 125), { min: 0.01, max: 100 });
  assert.deepEqual(sliderBounds(policy, 'red', 125), { min: 100.02, max: 125 });
  assert.ok(thresholdError({ ...policy, red: '100.01' }));
  assert.ok(thresholdError({ ...policy, yellow: '101' }));
});

test('validation only highlights empty or conflicting thresholds', () => {
  const invalid = policy => monitoringStages.filter(s => invalidStage(policy, s.key)).map(s => s.key);
  assert.deepEqual(invalid(saved), []);
  assert.deepEqual(invalid({ ...saved, orange: '' }), ['orange']);
  assert.deepEqual(invalid({ ...saved, yellow: '100' }), ['yellow', 'orange']);
  assert.deepEqual(invalid({ ...saved, red: '100' }), ['orange', 'red']);
});

test('adjacent decimal thresholds and very high values stay within the slider limits', () => {
  const narrow = { ...saved, yellow: '99.99', red: '100.01' };
  assert.deepEqual(sliderBounds(narrow, 'orange', 125), { min: 100, max: 100 });
  assert.equal(scaleMaximum(110), 125);
  assert.ok(scaleMaximum(400) > 400);
  const max = scaleMaximum(9999999999.99);
  assert.equal(sliderBounds(saved, 'red', max).max, 9999999999.99);
});
