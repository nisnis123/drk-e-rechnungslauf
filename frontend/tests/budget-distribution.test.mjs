import { test } from 'node:test';
import assert from 'node:assert/strict';
import { documentBudgetAllocation, shareAmounts, distributionError, distributionPayload, distributionDraft, distributionRemainder, distributionTotals, documentGrossAmounts, readDistributionSource, sourceDistributionLines } from '../utils/budgetDistribution.ts';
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
test('returned deposits reduce the gross distribution, independently of payable rounding', () => {
  const metadata = { gesamtbetrag_brutto: '101.33', zahlbetrag: '101.36', posten: [
    { menge: '1', positions_gesamtpreis_netto: '100.00', umsatzsteuersatz: '19' },
    { menge: '2', positions_gesamtpreis_netto: '57.98', umsatzsteuersatz: '19' },
    { menge: '-2', positions_gesamtpreis_netto: '-72.83', umsatzsteuersatz: '19' },
  ] };
  const lines = sourceDistributionLines(metadata);
  assert.deepEqual(lines.map(l => l.amount), ['119.00', '69.00', '-86.67']);
  assert.equal(distributionRemainder(lines, metadata.gesamtbetrag_brutto), 0n);
  lines[0].shares = [{ budgetId: 1, value: '1' }];
  lines[1].shares = [{ budgetId: 2, value: '2' }];
  lines[2].shares = [{ budgetId: 1, value: '-1' }, { budgetId: 2, value: '-1' }];
  assert.deepEqual(shareAmounts(lines[2]), ['-43.34', '-43.33']);
  assert.equal(distributionError(lines, '101,33', 1), '');
  assert.deepEqual([...distributionTotals(lines, '101.33', 1)], [[1, 7566n], [2, 2567n]]);
  const payload = distributionPayload(lines);
  assert.deepEqual(payload[2].shares[0], { budget_id: 1, amount: '-43.34', quantity: '-1' });
  assert.deepEqual(distributionPayload(distributionDraft(payload)), payload);
  lines[2].shares = [{ budgetId: 2, value: '-2' }];
  assert.match(distributionError(lines, '101.33', 1), /Budget B2/);
  assert.equal(distributionError([lines[2]], '101.33', 2), '');
  assert.equal(distributionTotals([lines[2]], '101.33', 2).get(2), 10133n);
});
test('padded tax rate and net amount keep the return, genuine precision errors identify the position', () => {
  const metadata = { gesamtbetrag_brutto: '101.3300', posten: [
    { menge: '1', positions_gesamtpreis_netto: '100.00', umsatzsteuersatz: '19' },
    { menge: '2', positions_gesamtpreis_netto: '57.98', umsatzsteuersatz: '19.0' },
    { positionsnummer: 'PF', menge: '-1.0000000', positions_gesamtpreis_netto: '-72.8300', umsatzsteuersatz: '19.0000' },
  ] };
  const { lines, invalid } = readDistributionSource(metadata);
  assert.deepEqual(invalid, []);
  assert.deepEqual(lines.map(l => l.amount), ['119.00', '69.00', '-86.67']);
  assert.equal(distributionRemainder(lines, metadata.gesamtbetrag_brutto), 0n);
  for (const item of lines) item.shares = [{ budgetId: 1, value: item.quantity }];
  assert.equal(distributionError(lines, '101,3300', 1), '');
  assert.deepEqual(distributionPayload(lines)[2].shares, [{ budget_id: 1, amount: '-86.67', quantity: '-1' }]);
  metadata.posten[2].umsatzsteuersatz = '19.0001';
  assert.deepEqual(readDistributionSource(metadata).invalid, ['PF']);
});
test('four complete equal shares never overdraw a two-cent line in either direction', () => {
  for (const sign of ['', '-']) for (const mode of ['quantity', 'percent']) {
    const split = { ...line, mode, amount: sign + '0.0200', quantity: sign + '4.0000000',
      shares: [1, 2, 3, 4].map(budgetId => ({ budgetId, value: mode === 'percent' ? '25.0000000' : sign + '1' })) };
    assert.deepEqual(shareAmounts(split), [sign + '0.01', sign + '0.01', '0.00', '0.00']);
    assert.equal(distributionError([split]), '');
    split.shares.pop();
    assert.throws(() => distributionPayload([split]));
  }
});
test('signed tax rounding matches the server when a return comes first or last', () => {
  const lines = sourceDistributionLines({ gesamtbetrag_brutto: '1.78', posten: ['-0.50', '3', '-1'].map(net =>
    ({ positions_gesamtpreis_netto: net, umsatzsteuersatz: '19' })) });
  assert.deepEqual(lines.map(l => l.amount), ['-0.60', '3.58', '-1.20']);
});
test('credits split by amount or positive percentages, with no offsetting shares', () => {
  const credit = { ...line, amount: '-0.03', mode: 'percent' };
  assert.deepEqual(shareAmounts(credit), ['-0.02', '-0.01']);
  assert.equal(distributionError([credit]), '');
  const split = (mode, first, second) => ({ ...credit, mode, quantity: '-2',
    shares: [{ budgetId: 1, value: first }, { budgetId: 2, value: second }] });
  assert.equal(distributionError([split('amount', '-0,01', '-0,02')]), '');
  for (const invalid of [split('amount', '-0.04', '0.01'), split('quantity', '1', '-3'),
    split('percent', '-50', '150'), { ...credit, position: 'manual:1' }]) {
    assert.throws(() => distributionPayload([invalid]));
  }
});
test('a section inherits the standard budget only until the user edits its selection', () => {
  const item = { abschnitt_id: 'a', menge: '1', einzelpreis_netto: '10', rabatt_prozent: '0', steuerkategorie: 'S', umsatzsteuersatz: '19' };
  const allocate = sections => documentBudgetAllocation([item], sections, 12)[0].shares[0].budget_id;
  assert.equal(allocate({}), 12);
  assert.throws(() => allocate({ a: null }), /Budget zuordnen/);
  assert.equal(allocate({ a: 27 }), 27);
});
