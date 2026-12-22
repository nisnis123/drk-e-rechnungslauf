import assert from 'node:assert/strict';
import test from 'node:test';
import { moneyCents, scaledDecimal } from '../utils/decimalInput.ts';
import { invoiceMoney, invoiceTotals } from '../utils/invoiceDisplay.ts';
import { validateIncoming } from '../utils/incomingValidation.ts';
import { incomingCorrections } from '../utils/incomingCorrections.ts';
import { suggestedDuplicateReason } from '../utils/invoiceDuplicates.ts';
import { lineNet, returnFeeNet } from '../utils/outgoingAmounts.ts';
import { manualDiscount } from '../utils/manualDiscount.ts';
import { cents } from '../services/bankImport.ts';
import { parseThreshold } from '../utils/processThresholds.ts';
import { normalizedPolicy } from '../utils/budgetMonitoring.ts';
import { planCents } from '../utils/budgetPlanning.ts';

test('only insignificant fractional zeros may exceed the field scale', () => {
  for (const value of ['19', '19.0', '19.0000', '19,0000']) {
    assert.equal(moneyCents(value), 1900);
    assert.equal(scaledDecimal(value, 2), 1900n);
  }
  assert.equal(scaledDecimal('-0,000001000', 6, true), -1n);
  assert.equal(moneyCents('999999999999.9900'), 99999999999999);
  assert.ok(Number.isNaN(moneyCents('1000000000000.00')));
  for (const value of ['-1.00', '19.0010', '19.00.0', '1.000,00', '1e2', '19.', '', 'NaN']) {
    assert.ok(Number.isNaN(moneyCents(value)), value);
    assert.throws(() => scaledDecimal(value, 2), value);
  }
});

test('incoming totals and comparisons are exact while the preview retains source precision', () => {
  assert.equal(invoiceMoney('19.0000'), '19,0000 EUR');
  assert.equal(invoiceTotals([{ amount: '0.1000' }, { amount: '0.20' }]), '0,30 EUR');
  assert.equal(invoiceTotals([{ amount: '0.1001' }]), 'Summe nicht verfügbar');
  assert.deepEqual(validateIncoming({ amount: '19.0000', payment_amount: '18,5000' }, ['amount']), {});
  assert.ok(validateIncoming({ amount: '19.0001' }, []).amount);
  assert.deepEqual(incomingCorrections({ amount: '0019.0000' }, { amount: '19,0' }), {});
  assert.ok(incomingCorrections({ amount: '9999999999999999.99' }, { amount: '9999999999999999.98' }).amount);
  const current = { amount: '19.0000', currency: 'EUR', invoice_date: '2026-01-05' };
  const reason = amount => suggestedDuplicateReason({ current, matches: [
    { ...current, amount, evidence: 'supplier', status: 'paid' }] }, [], {});
  assert.match(reason('19.00'), /Bruttobetrag/);
  assert.equal(reason('19.0001'), '');
});

test('discounts, outgoing lines and bank payments handle padded decimal inputs consistently', () => {
  const terms = { mode: 'days', term: '5', percent: '2,0000' };
  const form = { invoice_date: '2026-01-05', amount: '119.000', payment_amount: '100.0000' };
  assert.equal(manualDiscount(terms, form).payable, '98.00');
  assert.ok(manualDiscount({ ...terms, percent: '2.001' }, form).error);
  assert.equal(cents('-123,4500'), -12345);
  assert.ok(Number.isNaN(cents('1.0001')));
  assert.equal(returnFeeNet('119.000', '19.0000'), '100.00');
  const line = { menge: '2.0000000', einzelpreis_netto: '2.12345600', rabatt_prozent: '0.0000' };
  assert.equal(lineNet(line), '4,25');
  assert.equal(lineNet({ ...line, menge: '2.0000001' }), '—');
});

test('planning retains German thousands separators, limits normalize before saving', () => {
  assert.equal(planCents('1.020'), 102000);
  assert.equal(planCents('1.020,3000 €'), 102030);
  assert.equal(planCents('1020.3001'), null);
  assert.equal(parseThreshold('500,0000'), '500.00');
  assert.equal(parseThreshold('500.0001'), null);
  assert.equal(normalizedPolicy({ yellow: '1', orange: '2', red: '3',
    zero_limit: '9999999999999999.9900' }).zero_limit, '9999999999999999.99');
});
