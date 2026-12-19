import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { parse, compileScript } from '@vue/compiler-sfc';
import * as vue from 'vue';
import { renderToString } from '@vue/server-renderer';
import ts from 'typescript';
import * as bank from '../services/bankImport.ts';
import * as session from '../services/bankSession.ts';
import * as display from '../utils/invoiceDisplay.ts';
import * as outgoing from '../services/outgoingDocument.ts';
import {bankSessionKey,bankSessionLifetime,storeBankSession,loadBankSession} from '../services/bankSession.ts';
import { newRow, newReturn, returnTotals, returnOrder, returnError, allowedBudgets, choice, matchesFilter, remaining, setBudget, status, validate } from '../services/bankImport.ts';

const bills = {
  a: { id:'a', version:2, outstanding:'119.00', outgoing:true,
    discounts:[{ index:0, deadline:'2026-12-10', amount:'116.62' }] },
  b: { id:'b', version:3, outstanding:'80.50', outgoing:true, discounts:[] },
};
function row(amount, props={}) {
  return newRow({ amount, position:0, day:'2026-12-10', party:'Verein', purpose:'Spende', account:'•••• 1234',
    suggested:[], auto:false, ...props }, bills);
}

test('review survives reload in the same session without persisting submission consent',()=>{
  const keys=new Map();
  const storage={getItem:k=>keys.get(k),setItem:(k,v)=>keys.set(k,v),removeItem:k=>keys.delete(k)};
  const r=row('50.02',{token:'opaque',account_key:'x'});
  setBudget(r,9);
  const statement={format:'CSV',require_allocation:true,budgets:[],invoices:bills,rows:[],headers:['private']};
  const data={owner:'t1',created:1,statement,rows:[r],account:'x',filter:'all',search:'verein',
    dialog:{position:0,draft:r.draft},approved:true};
  storeBankSession(storage,data);
  const saved=loadBankSession(storage,'t1',900);
  assert.equal(saved.dialog.draft.manual.budget_id,9);
  assert.equal(saved.rows[0].token,'opaque');
  assert.equal(saved.approved,undefined);
  assert.equal(saved.statement.headers,undefined);
  assert.equal(saved.statement.require_allocation,true);
  assert.equal(loadBankSession(storage,'t2',901),undefined);
  assert.equal(keys.has(bankSessionKey),false);
  storeBankSession(storage,data);
  assert.equal(loadBankSession(storage,'t1',1+bankSessionLifetime),undefined);
});

test('server allocations select split payments and valid discounts immediately',()=>{
  const plan=[{id:'a',mode:'discount',amount:'116.62',discount_index:0},
    {id:'b',mode:'payment',amount:'80.50',discount_index:null}];
  const r=row('197.12',{suggested:['a','b'],exact:true,auto:true,plan});
  assert.equal(r.draft.selected,true);
  assert.equal(validate(r,[r],bills),'');
  assert.deepEqual(choice(r,[r],bills).parts.map(p=>p.mode),['discount','payment']);
});

test('a donation suggestion remains editable, is optional and is the only provisional budget offered',()=>{
  const move=row('42.00',{donation_budget_id:7,method:'transfer'});
  const budgets=[7,8,9].map(id=>({id,start:'2026-01-01',end:'2026-12-31',provisional:id!==8}));
  assert.equal(status(move),'ready');
  assert.equal(choice(move,[move],bills).manual.budget_id,7);
  assert.deepEqual(allowedBudgets(move,budgets).map(b=>b.id),[7,8]);
  assert.deepEqual(allowedBudgets(row('-42.00'),budgets).map(b=>b.id),[8]);
  setBudget(move,8);
  assert.equal(choice(move,[move],bills).manual.budget_id,8);
  setBudget(move,0);
  assert.equal(status(move),'open');
  assert.equal(row('42.00',{donation_budget_id:7,party:''}).draft.selected,false);
});

test('inline donations need no popup and can be unassigned without side effects', () => {
  const r = row('50.02', { suggested:['a'] });
  assert.equal(status(r),'review');
  setBudget(r,9);
  assert.equal(validate(r,[r],bills),'');
  assert.equal(status(r),'ready');
  assert.equal(r.draft.manual.counterparty, 'Verein');
  assert.equal(r.draft.manual.description, 'Spende');
  assert.equal(r.draft.manual.budget_id,9);
  assert.deepEqual(choice(r,[r],bills).parts,[]);
  setBudget(r,0);
  assert.equal(status(r),'review');
  assert.equal(r.draft.manual,undefined);
  const donation=row('12.00');
  setBudget(donation,9);
  setBudget(donation,0);
  assert.equal(status(donation),'open');
  assert.equal(allowedBudgets(r,[{start:'2025-01-01',end:'2025-12-31'}]).length,0);
});

test('expenses require a party, authorization and separate duplicate check', () => {
  const r = row('-3.45',{possible:true,party:''});
  setBudget(r,3);
  assert.match(validate(r,[r],bills),/Doppelbuchung/);
  r.draft.distinct=true;
  assert.match(validate(r,[r],bills),/Gegenpartei/);
  r.draft.manual.counterparty='Bank';
  assert.match(validate(r,[r],bills),/Buchungsgrundlage/);
  r.draft.manual.authorization_reference='Vertrag';
  assert.equal(validate(r,[r],bills),'');
});

test('possible duplicates stay visible even after skipping, while exact re-imports stay locked', () => {
  const r = row('119.00',{possible:true,exact:true,suggested:['a']});
  assert.equal(status(r),'duplicate');
  assert.equal(r.draft.selected,false);
  r.draft = {selected:false,reviewed:true,distinct:false,parts:[]};
  assert.equal(status(r),'duplicate');
  assert.equal(matchesFilter(r,'duplicate'),true);
  assert.equal(matchesFilter(r,'open'),false);
  const known = row('119.00',{possible:true,blocked:'Bereits importiert'});
  assert.equal(status(known),'locked');
  assert.equal(matchesFilter(known,'duplicate'),false);
});

test('choosing a budget keeps the duplicate warning until a distinct payment is confirmed', () => {
  const r = row('30.00',{possible:true});
  setBudget(r,9);
  assert.equal(status(r),'duplicate');
  assert.equal(matchesFilter(r,'ready'),true);
  assert.match(validate(r,[r],bills),/Doppelbuchung/);
  r.draft.distinct = true;
  assert.equal(status(r),'ready');
  assert.equal(matchesFilter(r,'duplicate'),true);
  assert.equal(validate(r,[r],bills),'');
  assert.equal(choice(r,[r],bills).distinct,true);
  r.draft.distinct = false;
  assert.equal(status(r),'duplicate');
});

test('row indicators distinguish incomplete work, approved payments, missing approvals and excluded rows', () => {
  const expense = row('-12.00', {method:'transfer'});
  setBudget(expense, 9);
  const indicator = () => bank.rowIndicator(expense,bills,validate(expense,[expense],bills));
  assert.equal(indicator(), 'pending');
  expense.draft.manual.authorization_reference = 'Vertrag';
  assert.equal(indicator(), 'ready');
  expense.draft.selected = false;
  assert.equal(indicator(), 'pending');
  const bill = row('-119.00', {auto:true, exact:true, suggested:['a']});
  assert.equal(bank.rowIndicator(bill, bills), 'ready');
  assert.equal(bank.rowIndicator(bill, {a:{early:true}}), 'unapproved');
  assert.equal(bank.rowIndicator(bill, {a:{approved:'2026-12-11'}}), 'unapproved');
  bill.method = 'direct_debit';
  assert.equal(bank.rowIndicator(bill, {a:{early:true}}), 'unapproved');
  assert.equal(bank.needsAllocation(bill),false);
  assert.equal(bank.rowIndicator(row('119.00', {blocked:'Bereits importiert'}), bills), 'excluded');
  const possible = row('119.00', {possible:true});
  assert.equal(bank.rowIndicator(possible,bills), 'pending');
  possible.draft.confirmedDuplicate = true;
  assert.equal(bank.rowIndicator(possible,bills), 'excluded');
  assert.equal(bank.needsAllocation(possible),false);
  assert.equal(matchesFilter(possible,'duplicate'),true);
  possible.draft.confirmedDuplicate = false;
  assert.equal(bank.needsAllocation(possible),true);
  setBudget(possible,9);
  possible.draft.distinct = true;
  assert.equal(bank.rowIndicator(possible,bills,validate(possible,[possible],bills)), 'ready');
});

function bankApp(file, props, overrides = {}) {
  const descriptor = parse(readFileSync(new URL(file,import.meta.url),'utf8')).descriptor;
  const source = compileScript(descriptor,{id:file,inlineTemplate:true}).content;
  const compiled = ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
  const services = { '~/services/bankImport':bank, '~/services/bankSession':session,
    '~/utils/invoiceDisplay':display, '~/services/outgoingDocument':outgoing };
  const globals = {
    ref:vue.ref, shallowRef:vue.shallowRef, reactive:vue.reactive, computed:vue.computed, watch:vue.watch,
    onBeforeUnmount:vue.onBeforeUnmount, onMounted:vue.onServerPrefetch,
    setTimeout:()=>0,
    window:{addEventListener(){}}, document:{addEventListener(){}}, navigator:{onLine:false},
    useBoardName:()=>vue.ref('Ausschuss'), useAuth:()=>({user:vue.ref({id:'test'})}), useApi:()=>({get:async()=>undefined}),
    ...overrides,
  };
  const module = {};
  new Function('require','exports',...Object.keys(globals),compiled)(
    name=>name==='vue'?vue:services[name],module,...Object.values(globals));
  const app = vue.createSSRApp(module.default, props);
  for (const name of ['AppIcon','AutocompleteChoice','WorkspacePageHeader','BankManualFields','BankCompare','BankReturnFields','NuxtLink']) {
    app.component(name,{render:()=>vue.h('span')});
  }
  return app;
}

// Mount the real review page with a restored tab and no live bank data.
async function reviewPage(rows, required, filter='all') {
  const saved = {owner:'test',created:Date.now(),rows,account:'A',filter,search:'',
    statement:{format:'CSV',budgets:[],invoices:{...bills,a:{...bills.a,early:true}},require_allocation:required}};
  return renderToString(bankApp('../pages/budget/bankimport.vue', {}, {
    sessionStorage:{getItem:()=>JSON.stringify(saved),setItem(){}},
  }));
}

async function comparison(r, props = {}) {
  const context = {};
  const budgets = [{id:8, start:'2025-01-01', end:'2025-12-31'}, {id:9, start:'2026-01-01', end:'2026-12-31'}];
  await renderToString(bankApp('../components/bank/Compare.vue', {row:r,rows:[r],bills,budgets,...props}),context);
  return context.teleports.body;
}

test('duplicate decision defaults to exclusion and requires both confirmation and a valid budget for a new booking', async () => {
  for (const [budget, checked] of [[0,false],[9,false],[0,true],[8,true],[9,true]]) {
    const r = row('76.34',{possible:true,reason:'Mögliche Doppelbuchung'});
    setBudget(r,budget);
    r.draft.distinct = checked;
    const html = await comparison(r,{requireAllocation:true});
    assert.doesNotMatch(html,/Auslassen|Zuordnung übernehmen/);
    assert.equal(html.match(/Dopplung bestätigen/g)?.length,1);
    const footer = html.match(/<footer[^>]*>(.*?)<\/footer>/s)[1];
    const buttons = [...footer.matchAll(/<button([^>]*)>(.*?)<\/button>/gs)];
    assert.equal(buttons.length,2);
    assert.match(buttons[0][1],/secondary-button/);
    assert.match(buttons[0][2],/Eigenständige Buchung/);
    assert.equal(buttons[0][1].includes('disabled'),!checked || budget !== 9);
    assert.match(buttons[1][1],/primary-button/);
    assert.match(buttons[1][2],/Dopplung bestätigen/);
    assert.equal(buttons[1][1].includes('disabled'),checked);
    assert.equal(buttons[1][1].includes('autofocus'),!checked);
  }
});

test('confirmed duplicates can be undone and other assignments keep their own actions', async () => {
  const r = row('76.34',{possible:true,reason:''});
  r.draft.confirmedDuplicate = true;
  const confirmed = await comparison(r);
  assert.match(confirmed,/Dopplung aufheben/);
  assert.doesNotMatch(confirmed,/Dopplung bestätigen|Eigenständige Buchung/);
  const normal = await comparison(row('76.34',{reason:''}));
  assert.match(normal,/Zuordnung übernehmen/);
  assert.doesNotMatch(normal,/Dopplung bestätigen|Eigenständige Buchung/);
  const invoice = row('119.00',{possible:true,reason:'',exact:true,suggested:['a']});
  assert.match(await comparison(invoice),/<button[^>]*disabled[^>]*>\s*Rechnung zuordnen/);
  invoice.draft.distinct = true;
  assert.match(await comparison(invoice),/<button(?![^>]*disabled)[^>]*>\s*Rechnung zuordnen/);
});

test('complete allocation gates review across filters but only for the chosen account', async () => {
  const rows = [
    row('42.00',{donation_budget_id:1}), row('15.00',{possible:true}),
    row('72.00',{blocked:'Nur vorgemerkt'}), row('-119.00',{auto:true,exact:true,suggested:['a']}),
    row('123.00',{account_key:'B'}),
  ].map((item, position)=>({...item,position,account_key:item.account_key || 'A'}));
  const disabled = /<button[^>]*disabled[^>]*>Auswahl prüfen/;
  const html = await reviewPage(rows,true);
  assert.match(html,disabled);
  assert.match(html,/1 offenen Umsatz anzeigen/);
  assert.deepEqual([...html.matchAll(/data-indicator="(\w+)"/g)].map(m=>m[1]),['ready','pending','excluded','unapproved']);
  assert.match(await reviewPage(rows,true,'ready'),disabled);
  assert.doesNotMatch(await reviewPage(rows,false),disabled);
  rows[1].draft.confirmedDuplicate = true;
  const done = await reviewPage(rows,true);
  assert.match(done,/Dopplung bestätigt/);
  assert.match(done,/Keine offenen Umsätze/);
  assert.doesNotMatch(done,disabled);
  rows[0].draft.selected = false;
  assert.match(await reviewPage(rows,true),disabled);
});

test('a split needs an exact sum and no blocked invoices', () => {
  const r = row('199.50',{exact:true,suggested:['a','b']});
  assert.equal(r.draft.selected,false);
  assert.equal(validate(r,[r],bills),'');
  assert.deepEqual(choice(r,[r],bills).parts.map(p=>[p.amount,p.version]),[['119.00',2],['80.50',3]]);
  r.draft.parts[1].amount='80,49';
  assert.match(validate(r,[r],bills),/Aufteilung/);
  assert.equal(newRow(r,{...bills,b:{...bills.b,blocked:'Gesperrt'}}).draft.parts.length,0);
});

test('installments consume the open balance in bank date and row order', () => {
  const a=row('10.01',{position:1,suggested:['a']});
  const b=row('108.99',{position:2,suggested:['a']});
  const rows=[b,a];
  a.draft.selected=b.draft.selected=true;
  assert.equal(remaining(bills.a,rows,b),10899);
  assert.equal(choice(b,rows,bills).parts[0].mode,'payment');
  a.draft.selected=false;
  assert.equal(choice(b,rows,bills).parts[0].mode,'partial');
});

test('discounts and overpayments are opt-in, invalid dates and pending rows stay blocked', () => {
  const r=row('116.62',{suggested:['a']});
  assert.equal(choice(r,[r],bills).parts[0].mode,'partial');
  r.draft.parts[0].discount_index=0;
  assert.equal(validate(r,[r],bills),'');
  assert.equal(choice(r,[r],bills).parts[0].mode,'discount');
  r.day='2026-12-11';
  assert.match(validate(r,[r],bills),/Skonto/);
  const x=row('119.01',{suggested:['a']});
  assert.match(validate(x,[x],bills),/Überzahlung/);
  x.draft.parts[0].overpayment=true;
  assert.equal(validate(x,[x],bills),'');
  assert.equal(status(row('12.00',{blocked:'Nur vorgemerkt'})),'locked');
});

const receipt={id:'a',version:2,number:'A-42',outgoing:true,day:'2026-12-10',party:'Verein',
  payment_id:'row:0',amount:'116.62',original:'119.00',outstanding:'0.00',discount:'2.38'};

test('a return requires explicit selection and a matching payment, with fees outside the balance',()=>{
  const paid=row('116.62',{auto:true,plan:[{id:'a',mode:'discount',amount:'116.62',discount_index:0}]});
  const back=row('-119.12',{position:1,return_token:'return',reversal:true,return_fee:'2.50',
    original_amount:'116.62',return_options:[receipt]});
  const both=[paid,back];
  assert.equal(back.draft.selected,false);
  assert.equal(matchesFilter(back,'returns'),true);
  assert.equal(status(back),'review');
  assert.match(validate(back,both,bills),/Direktvergleich/);
  const draft=newReturn(back.return_options,back);
  back.draft.reversal=draft;
  assert.equal('passFee' in draft,false);
  assert.equal(draft.bookFee,true);
  assert.match(validate(back,both,bills),/Budget/);
  draft.budgetId=10;
  assert.match(validate(back,both,bills),/Buchungsgrundlage/);
  draft.authorization='Preisliste';
  assert.equal(validate(back,both,bills),'');
  assert.equal(returnTotals(draft).outstanding,11900);
  draft.undoDiscount=false;
  assert.equal(returnTotals(draft).outstanding,11662);
  draft.reopen=false;
  assert.match(validate(back,both,bills),/Wiedereröffnung/);
  draft.reopen=true;
  const command=choice(back,both,bills);
  assert.equal(command.token,'return');
  assert.equal(command.return_order.parts[0].payment_id,'row:0');
  assert.equal(command.return_order.fee,'2.50');
  assert.equal(command.return_order.fee_budget_id,10);
  paid.draft.selected=false;
  assert.match(validate(back,both,bills),/ursprüngliche Zahlung/);
});

test('ambiguous installments need a decision, net transfer credits include the retained bank fee',()=>{
  const payments=[receipt,{...receipt,payment_id:'second'}];
  assert.equal(newReturn(payments,{amount:'-116.62'}).payments.length,0);
  const one={...receipt,outgoing:false,payment_id:'third'};
  const credit={amount:'114.12',original_amount:'116.62'};
  const draft=newReturn([one],credit);
  assert.equal(draft.fee,'2.50');
  draft.bookFee=false;
  assert.equal(returnOrder(draft).fee_budget_id,null);
  assert.equal(returnError(draft,'2026-12-11',credit),'');
  assert.match(returnError(draft,'2026-12-09',credit),/Buchungstag/);
  draft.fee='0';
  assert.match(returnError(draft,'2026-12-11',credit),/Bankbetrag/);
});

test('return preview includes every selected installment in this statement only once',()=>{
  const first=row('30.00',{position:0,suggested:['a'],auto:true});
  const second=row('89.00',{position:1,suggested:['a'],auto:true});
  const data=newReturn([{...receipt,amount:'30.00',discount:'0.00',outstanding:'119.00'}],{amount:'-30.00'});
  assert.equal(returnTotals(data,[first,second],'2026-12-10').outstanding,3000);
  second.draft.selected=false;
  assert.equal(returnTotals(data,[first,second],'2026-12-10').outstanding,11900);
});

test('several returned installments show the running balance in file order',()=>{
  const first=row('-30.00',{position:1,reversal:true});
  const second=row('-89.00',{position:2,reversal:true});
  first.draft.selected=second.draft.selected=true;
  first.draft.reversal=newReturn([{...receipt,payment_id:'x',amount:'30.00',discount:'0.00'}],first);
  second.draft.reversal=newReturn([{...receipt,payment_id:'y',amount:'89.00',discount:'0.00'}],second);
  const rows=[second,first];
  assert.equal(returnTotals(first.draft.reversal,rows,first.day,first.position).outstanding,3000);
  assert.equal(returnTotals(second.draft.reversal,rows,second.day,second.position).outstanding,11900);
});
