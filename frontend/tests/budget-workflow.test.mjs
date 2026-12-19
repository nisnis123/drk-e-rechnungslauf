import assert from 'node:assert/strict';
import test from 'node:test';
import { projectBudgetWorkflow } from '../utils/budgetWorkflow.ts';

const native = [
  { step_id:'BUDGET_APPROVAL',step_position:1,invoice_id:7,invoice_version:2,completed:true },
  { step_id:'MARK_AS_PAID',step_position:2,invoice_id:7,invoice_version:2,completed:false },
];
const control = { rows:[{required:true}],history:[],rejection:null };
test('the visible board step precedes payment and preserves signed command positions',()=>{
  const result=projectBudgetWorkflow(native,control,'Ausschuss');
  assert.deepEqual(result.map(s=>s.step_id),['BUDGET_APPROVAL','BUDGET_LIMIT_APPROVAL','MARK_AS_PAID']);
  assert.equal(result.find(s=>!s.completed).responsible,'Ausschuss');
  assert.equal(result[2],native[1]);
  assert.equal(native[1].step_position,2);
  assert.equal(native.length,2);
  const withComments=projectBudgetWorkflow(native.map(s=>({...s,comments:[{comment:'Nur an der Budgetprüfung'}]})),control);
  assert.deepEqual(withComments[1].comments,[]);
});
test('the recorded board decision stays visible after payment and on rejection',()=>{
  const evidence={approved_by:3,approved_by_name:'Vorstand',approved_at:'2026-11-20',reason:'Beschluss'};
  const paid=projectBudgetWorkflow(native.map(s=>({...s,completed:true})),{rows:[],history:[evidence],rejection:null});
  assert.ok(paid.every(s=>s.completed));
  assert.equal(paid[1].completed_by_name,'Vorstand');
  const rejected=projectBudgetWorkflow([...native,{step_id:'DECLINED',step_position:3,completed:true}],
    {rows:[],history:[],rejection:evidence});
  assert.equal(rejected.filter(s=>s.rejected).length,1);
  assert.equal(rejected.some(s=>s.step_id==='DECLINED'),false);
});

test('historical reviews use the executable order and preserve their signed position',()=>{
  const reminder={step_id:'REMINDER_1_SENT',step_position:2,execution_order:3,completed:false};
  const review={step_id:'REVIEW_0123456789abcdef',step_position:3,execution_order:2,completed:false};
  const projected=projectBudgetWorkflow([reminder,review]);
  assert.equal(projected[0],review);
  assert.equal(projected[0].step_position,3);
  assert.equal(projected[1],reminder);
});
