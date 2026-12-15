import { test } from 'node:test';
import assert from 'node:assert/strict';
import { lineNet, dueDate, paymentDaysError, paymentDeadlineError } from '../utils/outgoingAmounts.ts';
import { documentError } from '../services/outgoingDocument.ts';
const base = { menge: '2.5', einzelpreis_netto: '40.00', rabatt_prozent: '0' };
test('line estimates use exact cent rounding for amount and percentage discounts', () => {
  assert.equal(lineNet({ ...base, rabatt_betrag: '12,34' }), '87,66');
  assert.equal(lineNet({ ...base, rabatt_prozent: '10' }), '90,00');
  assert.equal(lineNet({ menge: '3', einzelpreis_netto: '0.005', rabatt_prozent: '0' }), '0,02');
  assert.equal(lineNet({ ...base, rabatt_betrag: '100' }), '0,00');
  for (const changes of [{ rabatt_betrag: '100.01' }, { rabatt_betrag: '1', rabatt_prozent: '1' }, { rabatt_prozent: '101' }, { einzelpreis_netto: 'NaN' }]) assert.equal(lineNet({ ...base, ...changes }), '—');
});
test('30 day payment date crosses months and leap years without timezone drift', () => {
  assert.equal(dueDate('2026-10-22', 30), '2026-11-21');
  assert.equal(dueDate('2028-02-01', 30), '2028-03-02');
  assert.equal(dueDate('', 30), '');
});

test('payment terms accept fourteen days and reject short, fractional or missing values', () => {
  for (const days of [-1, 0, 1, 13, '13']) assert.match(paymentDaysError(days), /mindestens 14 Tage/);
  for (const days of ['', null, undefined, NaN, 14.5, 366]) assert.notEqual(paymentDaysError(days), '');
  for (const days of [14, '14', 30, 365]) assert.equal(paymentDaysError(days), '');
});

test('minimum deadline is fourteen calendar days, including leap years and year boundaries', () => {
  for (const [issued, before, earliest] of [
    ['2026-10-20', '2026-11-02', '2026-11-03'],
    ['2028-02-20', '2028-03-04', '2028-03-05'],
    ['2026-12-28', '2027-01-10', '2027-01-11'],
    ['2026-03-22', '2026-04-04', '2026-04-05'],
  ]) {
    assert.equal(dueDate(issued, 14), earliest);
    for (const deadline of ['', issued, before]) {
      assert.match(paymentDeadlineError(issued, deadline), /mindestens 14 Tage/);
      assert.ok(paymentDeadlineError(issued, deadline).includes(earliest.split('-').reverse().join('.')));
    }
    assert.equal(paymentDeadlineError(issued, earliest), '');
    assert.equal(paymentDeadlineError(issued, dueDate(issued, 30)), '');
  }
  assert.equal(paymentDeadlineError('', ''), '');
});

test('payment errors from the backend use readable labels without technical prefixes', () => {
  const msg = 'Das Zahlungsziel muss mindestens 14 Tage betragen.';
  assert.equal(documentError({ data: { detail: [{ loc: ['body', 'settings', 'payment_days'], msg: 'Value error, ' + msg }] } }), 'Zahlungsfrist: ' + msg);
  assert.equal(documentError({ data: { detail: [{ loc: ['body', 'document'], msg: 'Value error, ' + msg }] } }), msg);
});
