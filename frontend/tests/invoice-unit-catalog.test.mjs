import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { findInvoiceUnits, indexInvoiceUnits, invoicePdfUnit, invoiceUnitCategories } from '../utils/invoiceUnits.ts';

const units = JSON.parse(readFileSync(new URL('../../backend/core/invoice_units_de.json', import.meta.url), 'utf8'));
const index = indexInvoiceUnits(units);

test('unit search finds German words, codes and PDF abbreviations', () => {
  for (const [query, expected] of [['quadratm', 'MTK'], ['e48', 'E48'], ['m2', 'MTK'], ['Ktn.', 'XCT'], ['km', 'KMT'], ['Paeckchen', 'XPA']]) {
    assert.equal(findInvoiceUnits(index, query, 'all')[0]?.code, expected, query);
  }
  assert.deepEqual(findInvoiceUnits(index, 'unbekannte Einheit 4711', 'all'), []);
});

test('each unit belongs to a selectable category and searches respect the category', () => {
  const grouped = invoiceUnitCategories.slice(1).flatMap(([category]) => findInvoiceUnits(index, '', category));
  assert.equal(grouped.length, 2162);
  assert.equal(new Set(grouped.map(unit => unit.code)).size, 2162);
  assert.deepEqual(findInvoiceUnits(index, 'KMT', 'mass'), []);
  assert.equal(findInvoiceUnits(index, 'KMT', 'length')[0]?.code, 'KMT');
});

test('PDF preview uses the same singular and plural data as the renderer', () => {
  const day = units.find(unit => unit.code === 'DAY');
  assert.equal(invoicePdfUnit(day, '1,0000'), 'Tag');
  assert.equal(invoicePdfUnit(day, '1,5'), 'Tage');
});
