import assert from 'node:assert/strict';
import test from 'node:test';
import { changes, clone, describe, lastSlot, prepare, newId, summary, reorder, reachable, assignment, setLimitEnabled } from '../utils/processEditor.ts';

function fixture() {
  const branch = { key: 'INCOMING_HIGH', name:'Eingang', steps: [
    {id:newId(),description:'Zusätzliche Prüfung',action:'Freigeben',role_ids:[2],relations:[]},
    {id:'MARK_AS_PAID',description:'Finanzen',action:'Erledigen',role_ids:[2],relations:[]},
  ] };
  return {policy_version:3, title:'Test', note:'', branches:[branch]};
}
const state = { roles:[{id:2,name:'Kasse'}],relations:{},units:[],budgets:[],incoming_fields:{iban:'IBAN'} };

test('absent, explicitly disabled and enabled bank controls survive unrelated edits',()=>{
  for (const flag of [undefined,false,true]) {
    const plan=fixture();
    if (flag!==undefined) plan.bank_statement_closure=flag;
    const before=clone(plan);
    plan.title='Nur der Name wurde geändert';
    const result=prepare(plan);
    assert.equal(result.policy_version,3);
    assert.equal(Object.hasOwn(result,'bank_statement_closure'),flag!==undefined);
    assert.equal(result.bank_statement_closure,flag);
    assert.deepEqual(changes(before,result,state),['Name · Test → Nur der Name wurde geändert']);
  }
  const plan=fixture();
  assert.match(changes(plan,{...plan,bank_statement_closure:false},state)[0],/Standardregel → Nein/);
});

test('extension requires new contract, handles decimal commas without modifying the source',()=>{
  const plan=fixture();
  const step=plan.branches[0].steps[0];
  step.review={minimum:'2500,5',mode:'two',checklist:['Beleg','Zweck']};
  const result=prepare(plan);
  assert.equal(result.policy_version,4);
  assert.equal(result.branches[0].steps[0].review.minimum,'2500.50');
  assert.match(summary(step,state),/zwei Personen · Beleg · Zweck/);
  assert.equal(step.review.minimum,'2500,5');
  for(const s of ['1.234,50','-2','0.001','NaN']) {
    step.review.minimum=s;
    assert.throws(()=>prepare(plan));
  }
});
test('review insert positions exclude optional follow-up and termination',()=>{
  const outgoing=['SENT2CUSTOMER','REMINDER_1_SENT','REMINDER_2_SENT','DUNNING','PROCESS_CLOSED'].map(id=>({id}));
  assert.equal(lastSlot(outgoing),1);
  assert.equal(lastSlot(fixture().branches[0].steps),1);
  assert.match(newId(),/^REVIEW_[a-f0-9]{16}$/);
});
test('separate limits are shown in the proper direction and diff names affected steps',()=>{
  const before=fixture();
  const plan=clone(before);
  plan.outgoing_thresholds={leadership_information_eur_from:'200',leadership_approval_eur_above:'400'};
  plan.thresholds={leadership_information_eur_from:'800',leadership_approval_eur_above:'1500'};
  assert.equal(describe(plan,{key:'OUTGOING_HIGH'})[0],'Über 400 €');
  assert.equal(describe(plan,plan.branches[0])[0],'Über 1.500 €');
  const diff=changes(before,prepare(plan),state);
  assert.ok(diff.some(line=>line.includes('Betroffene Zusatzprüfungen · Zusätzliche Prüfung')));
  plan.thresholds.leadership_approval_eur_above='800';
  assert.throws(()=>prepare(plan));
});
test('no roles, no unchecked review or silent alteration of existing decimal format',()=>{
  const plan=fixture();
  plan.thresholds={leadership_information_eur_from:'500',leadership_approval_eur_above:'1000.0'};
  assert.deepEqual(prepare(plan),plan);
  plan.branches[0].steps[0].role_ids=[];
  assert.throws(()=>prepare(plan));
});
test('drag and keyboard moves preserve fixed steps and stop before payment or optional reminders',()=>{
  const steps=[newId(),'BUDGET_APPROVAL',newId(),'MARK_AS_PAID'].map(id=>({id}));
  const moved=reorder(steps,steps[0].id,4);
  assert.deepEqual(moved,[steps[1],steps[2],steps[0],steps[3]]);
  assert.deepEqual(reorder(moved,steps[0].id,0),steps);
  assert.equal(reorder(steps,'MARK_AS_PAID',0),steps);
  const out=[newId(),'SENT2CUSTOMER','REMINDER_1_SENT','PROCESS_CLOSED'].map(id=>({id}));
  assert.deepEqual(reorder(out,out[0].id,4),[out[1],out[0],out[2],out[3]]);
});
test('removing a cleared threshold permits saving and preserves other valid limits',()=>{
  const plan=fixture();
  plan.thresholds={leadership_information_eur_from:'',leadership_approval_eur_above:'750'};
  assert.throws(()=>prepare(plan));
  setLimitEnabled(plan,false,'info',false);
  assert.deepEqual(prepare(plan).disabled_limits,['incoming_info','outgoing_info']);
  plan.outgoing_thresholds={...plan.thresholds,leadership_approval_eur_above:'0'};
  setLimitEnabled(plan,true,'approval',false);
  assert.equal(prepare(plan).thresholds.leadership_approval_eur_above,'750');
  assert.equal(reachable(plan,'OUTGOING_HIGH'),false);
  setLimitEnabled(plan,true,'approval',true);
  assert.equal(reachable(prepare(plan),'OUTGOING_HIGH'),true);
  setLimitEnabled(plan,false,'approval',false);
  setLimitEnabled(plan,false,'approval',true);
  assert.equal(prepare(plan).thresholds.leadership_approval_eur_above,'750');
});
test('directional limits and unit changes survive comparison and draft preparation',()=>{
  const plan=fixture(), before=clone(plan);
  const context={...state,units:[{id:7,name:'Controlling'}],board:{id:1,name:'Ausschuss'}};
  const review=plan.branches[0].steps[0];
  review.role_ids=[]; review.review={approvers:[7],board:true,mode:'all'};
  plan.disabled_limits=['outgoing_info','outgoing_approval'];
  plan.amount_rules=[{id:newId(),outgoing:false,unit:7,amount:'1000,01',inclusive:false,inform:true}];
  const result=prepare(plan);
  assert.equal(result.amount_rules[0].amount,'1000.01');
  assert.equal(result.policy_version,4);
  assert.equal(reachable(result,'OUTGOING_HIGH'),false);
  assert.equal(reachable(result,'INCOMING_HIGH'),true);
  assert.equal(describe(result,{key:'OUTGOING_DIRECT'})[0],'Alle EUR-Beträge');
  assert.equal(assignment(review,context),'Ausschuss und Controlling');
  assert.ok(changes(before,result,context).some(s=>s.includes('E-Mail · Controlling')));
  plan.amount_rules[0].unit=0;
  assert.throws(()=>prepare(plan));
});
