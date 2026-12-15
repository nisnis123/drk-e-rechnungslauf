import assert from 'node:assert/strict';
import test from 'node:test';
import { sortBudgetRows, incomeAchievement } from '../utils/budgetTable.ts';
const row = (id, state, organisationseinheit, beschreibung, extra = {}) => ({ id, monitoring: {state}, organisationseinheit, beschreibung, ...extra });
test('default budget order prioritizes locks, then orange, yellow, unit and description', () => {
  const rows = [row(1,'green','A','A'),row(2,'orange','Z','B'),row(3,'red','B','Z'),row(4,'yellow','A','A'),row(5,'red','A','B'),row(6,'red','A','A'),row(7,'purple','A','B')];
  assert.deepEqual(sortBudgetRows(rows).map(r=>r.id), [6,5,3,2,4,1,7]);
  assert.equal(rows[0].id,1);
});
test('financial columns sort numerically in both directions and preserve missing targets', () => {
  const rows=[row(1,'green','A','A',{total_amount:1000,outgoing_target:0}),row(2,'green','B','B',{betrag:'80,00 €',outgoing_target:240}),row(3,'green','C','C',{total_amount:9})];
  assert.deepEqual(sortBudgetRows(rows,'planned','asc').map(r=>r.id),[3,2,1]);
  assert.deepEqual(sortBudgetRows(rows,'planned','desc').map(r=>r.id),[1,2,3]);
  assert.deepEqual(sortBudgetRows(rows,'incomeTarget','asc').map(r=>r.id),[1,2,3]);
});
test('income progress uses paid amounts at exact currency boundaries and needs a positive target', () => {
  assert.equal(incomeAchievement(79.99,100),'none');
  assert.equal(incomeAchievement(80,100),'progress');
  assert.equal(incomeAchievement(99.99,100),'progress');
  assert.equal(incomeAchievement(100,100),'met');
  assert.equal(incomeAchievement(240,100),'met');
  assert.equal(incomeAchievement(240,0),'none');
  assert.equal(incomeAchievement(240,undefined),'none');
});
