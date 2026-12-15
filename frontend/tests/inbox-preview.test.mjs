import assert from 'node:assert/strict';
import test from 'node:test';
import { sourceNumber, sourceMoney } from '../utils/inboxPreview.ts';

test('preview preserves original quantity and unit price precision without numeric coercion', () => {
  assert.equal(sourceNumber('1234567890123456789.001250'), '1.234.567.890.123.456.789,001250');
  assert.equal(sourceNumber('-0.000125'), '-0,000125');
  assert.equal(sourceMoney('0.001250', 'CHF'), '0,001250 CHF');
  assert.equal(sourceMoney('9999999999999999.99', 'USD'), '9.999.999.999.999.999,99 USD');
});

test('preview distinguishes missing values from zero and does not assume a currency', () => {
  assert.equal(sourceNumber(0), '0');
  assert.equal(sourceNumber('0.00'), '0,00');
  for (const value of [null, undefined, '']) assert.equal(sourceNumber(value), 'Nicht hinterlegt');
  assert.equal(sourceNumber('NaN'), 'Nicht lesbar');
  assert.equal(sourceMoney(null), 'Nicht hinterlegt');
  assert.equal(sourceMoney('0.00'), '0,00 Währung nicht angegeben');
});
