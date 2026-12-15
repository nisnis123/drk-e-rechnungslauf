import assert from 'node:assert/strict';
import test from 'node:test';
import { asEdit, indicator, planCents, restore, toRequest, transfer } from '../utils/budgetPlanning.ts';

const earlier = { id: 42, previous_budget_id: null, name: 'Kurs', org_unit_id: 2, total_amount: '320.25',
  outgoing_target: '1000.00', paid_income_total: '875.00', paid_expense_total: '215.00', is_archived: false };
const carried = { ...earlier, id: 55, previous_budget_id: 42, total_amount: '0.00', outgoing_target: '0.00',
  action: 'keep', can_delete: false, plan_status: 'carried' };
const plan = { year: 2027, current_year: 2027, units: [{ id: 1, name: 'Verein' }, { id: 2, name: 'Schulung' }],
  rows: [carried], previous: [earlier], fingerprint: 'after', revision: 1, draft: null };

test('German amounts stay exact in the payload, with zero and no income target distinct', () => {
  for (const [input, expected] of [['1.234.567,89 €', 123456789], ['1.020', 102000], ['0,01', 1], ['0.1', 10],
    ['12.34.56', null], ['1,047', null], ['-1', null], ['1e4', null], ['', null], ['0', 0]]) {
    assert.equal(planCents(input), expected, input);
  }
  const row = asEdit({ ...earlier, action: 'keep', outgoing_target: null });
  assert.equal(row.total_amount, '320,25');
  assert.equal(toRequest(row).total_amount, '320.25');
  assert.equal(toRequest(row).outgoing_target, null);
  row.outgoing_target = '0';
  assert.equal(toRequest(row).outgoing_target, '0.00');
  row.total_amount = '1,234';
  assert.throws(() => toRequest(row));
});

test('one transfer fills an empty carry, preserves edits and skips archives and released plans', () => {
  const rows = [asEdit(carried)];
  const source = { ...plan, previous: [earlier, { ...earlier, id: 43, name: 'Archiv', is_archived: true },
    { ...earlier, id: 44, name: 'Leitung', org_unit_id: 1 }] };
  assert.equal(transfer(source, rows), 2);
  assert.deepEqual(rows.map(r => [r.name,r.id,r.total_amount]), [['Leitung',null,'320,25'],['Kurs',55,'320,25']]);
  rows[1].name = 'Umbenannt';
  rows[1].total_amount = '350';
  assert.equal(transfer(source, rows), 0);
  assert.equal(rows[1].total_amount, '350');
  assert.equal(transfer(plan, [asEdit({ ...carried, plan_status:'released' })]), 0);
});

test('a late payment reuses the predecessor of a local or shared draft even after a rename', () => {
  const pending = { ...earlier, id:null, previous_budget_id:42, name:'Ausbildung', action:'keep' };
  const draft = { rows:[pending], base:[], fingerprint:'before' };
  for (const result of [restore({ ...plan,draft }),restore(plan,{ ...draft,revision:1,rows:[asEdit(pending)] })]) {
    assert.equal(result.conflict,false);
    assert.deepEqual(result.rows.map(r => [r.id,r.name,r.total_amount,r.can_delete]),[[55,'Ausbildung','320,25',false]]);
  }
});

test('conflicting edits need review and a new ledger entry cancels a pending delete', () => {
  const base = [{ ...carried, can_delete:true }];
  const local = { base, revision:1, rows:[asEdit({ ...base[0], action:'delete' })] };
  const result = restore(plan,local);
  assert.equal(result.conflict,true);
  assert.equal(result.rows[0].action,'keep');
  const current = { ...plan, rows:[{...carried,name:'Live'}] };
  assert.equal(restore(current,{ ...local,rows:[asEdit({...base[0],name:'Entwurf'})] }).conflict,true);
  assert.equal(restore(current,{ ...local,rows:[asEdit(base[0])] }).rows[0].name,'Live');
  assert.equal(restore(plan,{ ...local,revision:0,rows:[] }).conflict,true);
});

test('previous actuals reflect the two directions of the traffic light and avoid division by zero', () => {
  const limits = { enabled:true, yellow_enabled:true, orange_enabled:true, red_enabled:true, yellow:80, orange:100, red:110 };
  assert.deepEqual([70,92,102,113].map(x => indicator(x,100,false,limits).color),['green','yellow','orange','red']);
  assert.deepEqual([100,90,82,65].map(x => indicator(x,100,true,limits).color),['green','yellow','orange','red']);
  assert.equal(indicator(5,0,true,limits),null);
  assert.equal(indicator(120,100,false,{...limits,enabled:false}).color,'neutral');
});
