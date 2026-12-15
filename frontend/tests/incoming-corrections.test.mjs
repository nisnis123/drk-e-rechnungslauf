import assert from 'node:assert/strict';
import test from 'node:test';
import { incomingCorrections } from '../utils/incomingCorrections.ts';

test('source corrections preserve original and corrected values including cleared invalid bank data', () => {
  assert.deepEqual(incomingCorrections({ iban: 'DE00ZZZ00000000000', amount: '119.00', supplier_name: 'Synthetic Supplier' },
    { iban: '', amount: '118,99', supplier_name: 'Corrected Supplier' }), {
    iban: { original: 'DE00ZZZ00000000000', value: '' }, amount: { original: '119.00', value: '118,99' },
    supplier_name: { original: 'Synthetic Supplier', value: 'Corrected Supplier' },
  });
});

test('cosmetic decimal, IBAN, and date formatting does not count as a correction', () => {
  assert.deepEqual(incomingCorrections({ amount: '119.00', iban: 'DE89370400440532013000', invoice_date: '2026-11-17', due_date: null },
    { amount: '119,0', iban: 'de89 3704 0044 0532 0130 00', invoice_date: '2026-11-17T00:00:00Z', due_date: '' }), {});
});
