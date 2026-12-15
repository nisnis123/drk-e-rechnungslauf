import assert from 'node:assert/strict';
import test from 'node:test';
import { berlinDay, paymentDateError } from '../utils/paymentDates.ts';

test('today changes at midnight in Berlin, including during daylight saving time', () => {
  assert.equal(berlinDay(new Date('2026-12-31T22:59:59Z')), '2026-12-31');
  assert.equal(berlinDay(new Date('2026-12-31T23:00:00Z')), '2027-01-01');
  assert.equal(berlinDay(new Date('2027-06-30T22:00:00Z')), '2027-07-01');
});

test('the payment date explains rejected values and permits both valid boundary dates', () => {
  const current = { documentDate:'2027-01-03T00:00:00', budgetStartDate:'2027-01-01' };
  const check = value => paymentDateError(value, '2027-01-18', current);
  assert.match(check(''), /gültiges Datum/);
  assert.match(check('2027-01-19'), /Zukunft/);
  assert.match(check('2027-01-02'), /Belegdatum \(03\.01\.2027\)/);
  assert.equal(check('2027-01-03'), '');
  assert.equal(check('2027-01-18'), '');
});

test('only final payments for prior-year budgets can close in the previous year', () => {
  const prior = { documentDate:'2026-01-01', budgetStartDate:'2026-01-01' };
  const today = '2027-01-01';
  assert.equal(paymentDateError('2026-01-01', today, prior), '');
  assert.equal(paymentDateError('2026-12-31', today, prior), '');
  assert.equal(paymentDateError(today, today, prior, false), '');
  assert.match(paymentDateError('2026-12-31', today, prior, false), /abschließende Zahlung/);
  assert.match(paymentDateError('2025-12-31', today, prior), /2026 oder 2027/);
  assert.match(paymentDateError('2026-12-31', today, { ...prior, budgetStartDate:today }), /Vorjahresbudget/);
});
