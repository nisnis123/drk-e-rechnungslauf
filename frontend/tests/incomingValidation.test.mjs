import test from 'node:test';
import assert from 'node:assert/strict';
import { ibanError, validateIncoming } from '../utils/incomingValidation.ts';

test('checksum accepts only original ASCII data with layout whitespace', () => {
  assert.equal(ibanError('de89 3704\n0044\u00a00532\u202f0130 00'), '');
  assert.match(ibanError('DE89370400440532013001'), /Prüfsumme/);
  assert.match(ibanError('DE123'), /Format/);
  assert.match(ibanError('GB82WEſT12345698765432'), /Format/);
  assert.equal(ibanError(' \n'), '');
});
test('required is configurable, invalid optional bank data still fails', () => {
  assert.deepEqual(validateIncoming({ iban: '' }, []), {});
  assert.match(validateIncoming({ iban: '' }, ['iban']).iban, /Pflichtfeld/);
  assert.match(validateIncoming({ iban: '\u200b' }, ['iban']).iban, /Pflichtfeld/);
  assert.match(validateIncoming({ iban: 'DE89370400440532013001' }, []).iban, /Prüfsumme/);
  assert.deepEqual(validateIncoming({ amount: '0', payment_amount: '0,00' }, ['amount', 'payment_amount']), {});
});
test('amount and dates have actionable errors without silently repairing data', () => {
  const result = validateIncoming({ amount: '-1', currency: 'eur', invoice_date: '2026-02-30', due_date: 'bad' }, ['supplier_name']);
  assert.deepEqual(Object.keys(result).sort(), ['amount', 'currency', 'due_date', 'invoice_date', 'supplier_name']);
});
