import { test } from 'node:test';
import assert from 'node:assert/strict';
import { documentBudgetAllocation, shareAmounts, distributionError, distributionPayload, distributionDraft, documentGrossAmounts, sourceDistributionLines } from '../utils/budgetDistribution.ts';
const line = { position: '1', description: 'Pflaster', amount: '60', quantity: '100', mode: 'quantity', shares: [{ budgetId: 1, value: '50' }, { budgetId: 2, value: '50' }] };
test('exact quantity allocations and saved values round-trip', () => {
  assert.deepEqual(shareAmounts(line), ['30.00', '30.00']);
  assert.equal(distributionError([line], '100'), '');
  assert.deepEqual(distributionPayload(distributionDraft(distributionPayload([line]))), distributionPayload([line]));
  assert.equal(distributionError([line], '50'), 'Die erfassten Positionen überschreiten den Rechnungsbetrag.');
  assert.notEqual(distributionError([{ ...line, shares: [{ budgetId: 1, value: '60' }, { budgetId: 2, value: '50' }] }]), '');
});
test('rounding remainder stays on the last allocation and no cent is lost', () => {
  const split = { ...line, quantity: '3', amount: '0.01', shares: [{ budgetId: 1, value: '1' }, { budgetId: 2, value: '2' }] };
  assert.deepEqual(shareAmounts(split), ['0.00', '0.01']);
  assert.deepEqual(shareAmounts({ ...line, amount: '1', mode: 'percent', shares: [{ budgetId: 1, value: '33.33' }, { budgetId: 2, value: '66.67' }] }), ['0.33', '0.67']);
});
test('missing budgets, duplicate budgets and inconsistent amount allocations fail', () => {
  for (const shares of [[{ budgetId: null, value: '100' }], [{ budgetId: 1, value: '50' }, { budgetId: 1, value: '50' }]]) assert.notEqual(distributionError([{ ...line, shares }]), '');
  assert.notEqual(distributionError([{ ...line, mode: 'amount', shares: [{ budgetId: 1, value: '30' }, { budgetId: 2, value: '31' }] }]), '');
});
test('gross position values preserve tax group rounding', () => {
  const item = { menge: '1', einzelpreis_netto: '0.03', rabatt_prozent: '0', steuerkategorie: 'S', umsatzsteuersatz: '19' };
  assert.deepEqual(documentGrossAmounts([item, item, item]), ['0.04', '0.03', '0.04']);
  assert.deepEqual(documentGrossAmounts([item, { ...item, umsatzsteuersatz: '19,00' }]), ['0.04', '0.03']);
  const many = documentGrossAmounts(Array(50).fill(item));
  assert.ok(many.every(value => Number(value) >= 0.03));
  assert.equal(many.reduce((sum, value) => sum + Math.round(Number(value) * 100), 0), 179);
  const sources = sourceDistributionLines({ gesamtbetrag_brutto: '0.11', posten: [1, 2, 3].map(i => ({ positionsnummer: String(i), beschreibung: 'Artikel', menge: '1', positions_gesamtpreis_netto: '0.03', umsatzsteuersatz: '19' })) });
  assert.deepEqual(sources.map(s => s.amount), ['0.04', '0.03', '0.04']);
});
test('a section inherits the standard budget only until the user edits its selection', () => {
  const item = { abschnitt_id: 'a', menge: '1', einzelpreis_netto: '10', rabatt_prozent: '0', steuerkategorie: 'S', umsatzsteuersatz: '19' };
  const allocate = sections => documentBudgetAllocation([item], sections, 12)[0].shares[0].budget_id;
  assert.equal(allocate({}), 12);
  assert.throws(() => allocate({ a: null }), /Budget zuordnen/);
  assert.equal(allocate({ a: 27 }), 27);
});
