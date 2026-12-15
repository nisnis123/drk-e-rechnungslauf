import assert from 'node:assert/strict';
import test from 'node:test';
import { invoiceMoney, invoiceDate, invoiceClosed, invoiceTotals, invoiceTimestamp, invoiceQuantity, invoiceUnit } from '../utils/invoiceDisplay.ts';

test('quantities hide empty decimal places while preserving every significant digit', () => {
  for (const [value, expected] of [
    ['1.0000', '1'], ['3.0000', '3'], ['10.0000', '10'], ['0.0000', '0'], [1, '1'],
    ['2.500000', '2,5'], ['1.010000', '1,01'], ['-2.5000', '-2,5'], ['1,2500', '1,25'],
    ['1234567890123456789.001250', '1.234.567.890.123.456.789,00125'],
    ['0.00000000000000000100', '0,000000000000000001'],
  ]) assert.equal(invoiceQuantity(value), expected);
  for (const value of [null, undefined, '']) assert.equal(invoiceQuantity(value), 'Nicht hinterlegt');
  for (const value of ['NaN', '1.2.3', Infinity]) assert.equal(invoiceQuantity(value), 'Nicht lesbar');
});

test('invoice unit codes become readable labels with unknown codes retained as fallback', () => {
  assert.equal(invoiceUnit('E48', '1.0000'), 'Dienstleistungseinheit');
  assert.equal(invoiceUnit('E48', '3.0000'), 'Dienstleistungseinheiten');
  assert.equal(invoiceUnit('H87', '1'), 'Stück');
  assert.equal(invoiceUnit('C62', 1), 'Einheit');
  assert.equal(invoiceUnit('HUR', '1.0000'), 'Stunde');
  assert.equal(invoiceUnit('DAY', '2'), 'Tage');
  assert.equal(invoiceUnit('KGM'), 'kg');
  assert.equal(invoiceUnit('MTK'), 'm²');
  assert.equal(invoiceUnit('XPK', '2'), 'Packungen');
  assert.equal(invoiceUnit(' e48 ', '1,0000'), 'Dienstleistungseinheit');
  for (const value of ['ZZZ', 'Fremde Einheit', '__proto__', 'constructor']) assert.equal(invoiceUnit(value), value);
  for (const value of [null, undefined, '', '  ']) assert.equal(invoiceUnit(value), '');
});

test('financial display retains cents beyond safe integers and the invoice currency', () => {
  assert.equal(invoiceMoney('9999999999999999.99', 'USD'), '9.999.999.999.999.999,99 USD');
  assert.equal(invoiceMoney('0.00', 'CHF'), '0,00 CHF');
  assert.equal(invoiceMoney('-119.50'), '-119,50 EUR');
  assert.equal(invoiceMoney(null), 'Nicht hinterlegt');
  assert.equal(invoiceMoney('NaN'), 'Ungültiger Betrag');
});

test('calendar dates cannot move to the previous day in another browser timezone', () => {
  assert.equal(invoiceDate('2026-10-20T00:00:00'), '20.10.2026');
  assert.equal(invoiceDate('2026-10-20T00:00:00+02:00'), '20.10.2026');
  assert.equal(invoiceDate(null), 'Nicht hinterlegt');
});

test('page totals preserve cents and never add different currencies together', () => {
  assert.equal(invoiceTotals([{amount:'0.10'}, {amount:'0.20'}, {amount:'10.15', currency:'USD'}]),
    '0,30 EUR · 10,15 USD');
  assert.equal(invoiceTotals([{amount:'9999999999999999.99'}, {amount:'0.01'}]), '10.000.000.000.000.000,00 EUR');
});

test('workflow and audit timestamps use the same UTC interpretation', () => {
  const value = invoiceTimestamp('2026-10-21T01:21:00', 'America/Los_Angeles');
  assert.match(value, /20\.10\.2026/);
  assert.match(value, /18:21/);
  assert.equal(value, invoiceTimestamp('2026-10-21T01:21:00Z', 'America/Los_Angeles'));
});

test('archived, rejected and paid invoices never offer draft editing', () => {
  for (const status of ['PAID', 'rejected', 'OUT_PROCESS_CLOSED', 'OUT_PAYMENT_RECEIVED_BOOKED']) {
    assert.equal(invoiceClosed({status, is_archived:false}), true);
  }
  assert.equal(invoiceClosed({status:'pending', is_archived:true}), true);
  assert.equal(invoiceClosed({status:'pending', is_archived:false}), false);
});
